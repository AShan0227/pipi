"""Screenwriter - 写脚本（支持单人/双人）"""
from __future__ import annotations

import json
import re
from typing import Any

from agents._helpers import call_llm_json, load_prompt, render_brand_block
from agents.podcastfy_screenwriter import build_script_payload as build_podcastfy_script_payload
from core.language import language_instruction
from core.material_contract import bind_script_to_material, material_contract
from core.quality_guards import enforce_script_guards
from core.script_language import enforce_script_content_language
from core.state import PipiState, Script, Segment, Speaker


VALID_ENGINES = {
    "code_video", "ai_gen", "broll", "clip_search",
    "screen_capture", "reaction", "freeze_frame", "image_motion",
    "screenshot", "animation", "html_anim",
}

VAGUE_HOOKS = {"你猜怎么着", "你猜怎么着！", "AI圈炸了", "信息量炸了", "今天AI圈炸了"}
BAD_SCRIPT_MARKERS = ("哦不对", "反正差不多", "今天我们来聊聊", "据悉", "据了解", "，。")


def _candidate_payloads(data: Any) -> list[dict]:
    if not isinstance(data, dict):
        return []
    for key in ("candidates", "script_candidates", "variants"):
        rows = data.get(key)
        if isinstance(rows, list):
            return [row for row in rows if isinstance(row, dict)]
    return [data]


def _compact_material_contract(contract: dict, *, max_units: int = 10) -> dict:
    """Keep the writing contract small enough for stable formal LLM runs."""
    units = []
    for unit in contract.get("units", [])[:max_units]:
        if not isinstance(unit, dict):
            continue
        units.append(
            {
                "material_id": unit.get("material_id"),
                "kind": unit.get("kind"),
                "visual_style": unit.get("visual_style"),
                "title": _trim_for_prompt(unit.get("title"), 72),
                "summary": _trim_for_prompt(unit.get("summary"), 110),
                "source_url": _trim_for_prompt(unit.get("source_url"), 120),
                "query": _trim_for_prompt(unit.get("query"), 80),
                "support_text": _trim_for_prompt(unit.get("support_text"), 180),
            }
        )
    return {
        "mode": contract.get("mode"),
        "rule": contract.get("rule"),
        "unit_count": contract.get("unit_count"),
        "by_kind": contract.get("by_kind"),
        "units": units,
    }


def _trim_for_prompt(value: object, limit: int) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def _build_segments(rows: list, state: PipiState) -> list[Segment]:
    segments: list[Segment] = []
    for s in rows:
        if not isinstance(s, dict):
            continue
        speaker_str = s.get("speaker", "narrator")
        try:
            speaker = Speaker(speaker_str)
        except ValueError:
            speaker = Speaker.NARRATOR
        seg_data = {**s, "speaker": speaker}
        vs = seg_data.get("visual_style", "image_motion")
        if vs not in VALID_ENGINES:
            seg_data["visual_style"] = "image_motion"
        seg_data = {k: v for k, v in seg_data.items() if k in Segment.model_fields}
        try:
            segments.append(Segment(**seg_data))
        except Exception as e:
            state.add_error(
                agent="screenwriter",
                severity="warning",
                message=f"segment 解析失败 (skip): {e}",
            )
    return segments


def _script_from_payload(data: dict, state: PipiState) -> Script | None:
    topic = state.selected_topic
    if not topic:
        return None
    segments = _build_segments(data.get("segments", []), state)
    if not segments:
        return None
    script = Script(
        topic_id=topic.topic_id,
        title=data.get("title", topic.title),
        hook=data.get("hook", ""),
        segments=segments,
        outro=data.get("outro", ""),
        estimated_duration=float(data.get("estimated_duration", 0.0) or 0.0) or sum(
            s.estimated_duration for s in segments
        ),
        dialogue_mode=state.dialogue_mode,
        version=int(data.get("version") or 1),
        notes=data.get("notes", ""),
    )
    script = enforce_script_guards(script, state.dialogue_mode, state.target_length_seconds)
    return enforce_script_content_language(script, state)


def _score_script(script: Script, plan: dict | None, target_length: int) -> float:
    text = " ".join([script.title, script.hook, *(s.text for s in script.segments), script.outro])
    score = 0.0
    hook_clean = script.hook.strip("！!?？。 ")
    if hook_clean and hook_clean not in VAGUE_HOOKS:
        score += 1.0
    if 6 <= len(hook_clean) <= 18:
        score += 0.7
    if any(mark in script.hook for mark in ("不是", "塌", "变", "真", "？", "！", "反")):
        score += 0.45
    if plan:
        core_terms = [
            term
            for term in re.split(r"[\s，。！？、:：；;]+", str(plan.get("core_conflict") or ""))
            if len(term) >= 2
        ][:8]
        score += min(1.2, 0.18 * sum(1 for term in core_terms if term and term in text))
    purposes = {s.purpose for s in script.segments}
    score += 0.25 * len(purposes & {"setup", "main_info", "evidence", "opinion", "utility", "outro"})
    score += min(0.8, 0.08 * sum(1 for s in script.segments if s.expected_comments))
    duration_gap = abs(script.estimated_duration - target_length)
    score -= min(1.0, duration_gap / max(target_length, 1))
    score -= 0.45 * sum(text.count(marker) for marker in BAD_SCRIPT_MARKERS)
    english_tokens = re.findall(r"\b[a-zA-Z][a-zA-Z0-9_-]{2,}\b", text)
    score -= max(0, len(english_tokens) - 14) * 0.03
    return round(score, 4)


def _select_best_script(scripts: list[Script], state: PipiState) -> tuple[Script | None, list[dict]]:
    scored = [
        {
            "index": idx,
            "title": script.title,
            "hook": script.hook,
            "segments": len(script.segments),
            "duration": script.estimated_duration,
            "score": _score_script(script, state.script_plan, state.target_length_seconds),
        }
        for idx, script in enumerate(scripts)
    ]
    if not scored:
        return None, []
    best = max(scored, key=lambda row: row["score"])
    return scripts[int(best["index"])], scored


def _script_viability_issue(script: Script, state: PipiState) -> str:
    # If the LLM produced a parseable script, keep it. The editor/director can
    # tighten pacing, but replacing a usable draft with a deterministic fallback
    # hurts tone and topic specificity.
    return ""


def run(state: PipiState) -> PipiState:
    if not state.selected_topic or not state.research_pack:
        return state

    if state.dialogue_mode == "duo":
        prompt_file = "screenwriter/dialogue_duo.md"
    elif state.script_plan:
        prompt_file = "screenwriter/v2_planned.md"
    else:
        prompt_file = "screenwriter/v1_basic.md"

    sys_prompt = render_brand_block(state.brand) + "\n\n" + load_prompt(prompt_file)

    topic = state.selected_topic
    pack = state.research_pack
    contract = material_contract(state)
    compact_contract = _compact_material_contract(contract)
    user_msg = f"""## 选题
{topic.title}
切入角度: {topic.angle}
为什么是今天: {topic.why_now}

## 信息包
事实: {json.dumps(pack.facts, ensure_ascii=False)}
金句: {json.dumps(pack.quotes, ensure_ascii=False)}
数据: {json.dumps(pack.numbers, ensure_ascii=False)}
背景: {pack.backstory}
关联八卦: {json.dumps(pack.related_drama, ensure_ascii=False)}
反方: {json.dumps(pack.counter_views, ensure_ascii=False)}

## 写稿策划
{json.dumps(state.script_plan or {}, ensure_ascii=False, indent=2)}

## 可写素材单元（强约束）
{json.dumps(compact_contract, ensure_ascii=False, indent=2)}

## 输出格式
- 目标时长: {state.target_length_seconds}s
- 横竖屏: {state.target_aspect}
- 模式: {state.dialogue_mode}
- {language_instruction(state)}

按 prompt 输出严格 JSON。
强约束：每个 setup/evidence/reveal/main_info/data/counter 段都必须围绕“可写素材单元”写；没有对应素材的事实不要写进字幕。visual_hint 里写清楚素材标题或来源。
"""

    data, _ = call_llm_json(
        prompt=user_msg, system=sys_prompt,
        state=state, agent="screenwriter", tier="primary",
        max_tokens=4096, temperature=0.62,
    )

    scripts = [
        script
        for payload in _candidate_payloads(data)
        if (script := _script_from_payload(payload, state)) is not None
    ]
    script, scored_candidates = _select_best_script(scripts, state)
    if script is None:
        state.add_error(agent="screenwriter", severity="error", message="没有生成可用脚本候选")
        return state
    viability_issue = _script_viability_issue(script, state)
    if viability_issue:
        fallback_payload = build_podcastfy_script_payload(state, RuntimeError(viability_issue))
        fallback_script = _script_from_payload(fallback_payload, state)
        state.add_error(
            agent="screenwriter",
            severity="warning",
            message=f"LLM 脚本不达标，改用 podcastfy_screenwriter: {viability_issue}",
        )
        if fallback_script is not None:
            scripts.append(fallback_script)
            script = fallback_script
            _, scored_candidates = _select_best_script(scripts, state)
        else:
            state.add_error(agent="screenwriter", severity="error", message="rule_screenwriter 也未生成可用脚本")
    script, material_report = bind_script_to_material(script, state)
    state.script_candidates = scored_candidates
    state.draft_script = script
    state.final_script = script  # 之后 hook_engineer 会更新

    state.add_decision(
        agent="screenwriter",
        decision_type="draft_script",
        chosen={
            "title": script.title,
            "hook": script.hook,
            "duration": script.estimated_duration,
            "segments": len(script.segments),
            "mode": state.dialogue_mode,
            "speakers": sorted({s.speaker.value for s in script.segments}),
            "candidate_count": len(scored_candidates),
            "candidate_scores": scored_candidates,
            "material_contract": material_report,
        },
    )
    return state
