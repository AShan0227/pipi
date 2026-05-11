"""Script Editor - clean and tighten the selected script before audience tests."""
from __future__ import annotations

import json
import re
from copy import deepcopy

from agents._helpers import call_llm_json, load_prompt, render_brand_block
from core.material_contract import bind_script_to_material
from core.quality_guards import enforce_script_guards, shorten_hook_text
from core.state import PipiState, Script, Segment, Speaker


BAD_PHRASES = [
    "哦不对",
    "不对，",
    "反正差不多",
    "今天我们来聊聊",
    "据悉",
    "据了解",
    "值得关注的是",
    "由此可见",
    "随之而来的是",
    "反正某个版本",
    "——等等，我记得是GPT-5.1？",
    "等等，我记得是GPT-5.1？",
]

RUN_TOGETHER_ENGLISH_HINTS = [
    "Anthropic", "OpenAI", "DeepSeek", "Claude", "Gemini", "Google", "Meta",
    "Microsoft", "Amazon", "Nvidia", "GPT", "growing", "growth",
    "revenue", "while", "everyone", "else", "is", "laying", "off", "their",
    "workforce", "year", "month", "model", "models", "agent", "agents",
    "safety", "trust",
]


def _repair_run_together_english(text: str) -> str:
    def repair(match: re.Match[str]) -> str:
        token = match.group(0)
        spaced = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", token)
        spaced = re.sub(r"(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])", " ", spaced)
        for hint in sorted(RUN_TOGETHER_ENGLISH_HINTS, key=len, reverse=True):
            spaced = re.sub(f"(?i)({re.escape(hint)})", r" \1 ", spaced)
        spaced = re.sub(r"\s+", " ", spaced).strip()
        spaced = re.sub(r"\b(\d+)\s+x\b", r"\1x", spaced, flags=re.I)
        return spaced if " " in spaced else token

    return re.sub(r"[A-Za-z][A-Za-z0-9.+-]{17,}", repair, text)


def _normalize_speech_spaces(text: str) -> str:
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", text)
    text = re.sub(r"\s+([，。！？、：；,.!?;:])", r"\1", text)
    text = re.sub(r"([（(《【])\s+", r"\1", text)
    text = re.sub(r"\s+([）)》】])", r"\1", text)
    return text.strip()


def _ascii_ratio(text: str) -> float:
    chars = [ch for ch in str(text or "") if not ch.isspace()]
    if not chars:
        return 0.0
    return sum(1 for ch in chars if ch.isascii()) / len(chars)


def _source_title_takeaway(title: str) -> str:
    lowered = title.lower()
    if "anthropic" in lowered and "growing" in lowered and "laying off" in lowered:
        return "Anthropic在高增长，其他公司却在裁员"
    if "anthropic" in lowered and ("revenue" in lowered or "growth" in lowered or "growing" in lowered):
        return "Anthropic的收入增长很快"
    if "claude" in lowered and ("code" in lowered or "developer" in lowered):
        return "Claude开发者生态正在升温"
    if "deepseek" in lowered and ("drop" in lowered or "v4" in lowered):
        return "DeepSeek新模型也在搅动牌桌"
    if "agent" in lowered or "agents" in lowered:
        return "AI Agent开始进入真实业务"
    return "这条英文来源给了关键背景"


def _localize_source_title_caption(text: str) -> str:
    match = re.search(r"(先看这条真实来源|看这条真实来源|证据在这里)[：:]\s*(.+)$", text)
    if not match:
        return text
    title = match.group(2).strip()
    if len(title) < 18 or _ascii_ratio(title) < 0.55:
        return text
    return f"{match.group(1)}，{_source_title_takeaway(title)}"


def _clean_text(text: str) -> str:
    cleaned = str(text or "")
    replacements = {
        "，。": "。",
        "。。": "。",
        "！！": "！",
        "？？": "？",
        "所有排行榜都是误导": "全球排行榜可能会误导",
        "全是误导": "可能会误导",
        "排行榜造假论文": "排行榜质疑论文",
        "造假论文": "质疑论文",
        "GoogleDeepMind": "Google DeepMind",
        "OpenAI今天": "OpenAI 今天",
    }
    for bad in BAD_PHRASES:
        cleaned = cleaned.replace(bad, "")
    for old, new in replacements.items():
        cleaned = cleaned.replace(old, new)
    cleaned = cleaned.replace("[AINews]", "AI News ")
    cleaned = _repair_run_together_english(cleaned)
    cleaned = _normalize_speech_spaces(cleaned)
    cleaned = _localize_source_title_caption(cleaned)
    cleaned = re.sub(r"([。！？]){2,}", r"\1", cleaned)
    cleaned = cleaned.strip(" ，。；;")
    return cleaned


def _is_vague_hook(text: str) -> bool:
    cleaned = _clean_text(text).strip("！!?？。")
    return cleaned in {"你猜怎么着", "AI圈炸了", "信息量炸了", "今天AI圈炸了"} or len(cleaned) < 5


def _script_payload(script: Script) -> dict:
    return {
        "title": script.title,
        "hook": script.hook,
        "outro": script.outro,
        "estimated_duration": script.estimated_duration,
        "segments": [
            {
                "seg_id": seg.seg_id,
                "order": seg.order,
                "purpose": seg.purpose,
                "text": seg.text,
                "speaker": seg.speaker.value,
                "estimated_duration": seg.estimated_duration,
                "visual_style": seg.visual_style,
                "visual_hint": seg.visual_hint,
                "expected_comments": seg.expected_comments,
            }
            for seg in script.segments
        ],
    }


def _segment_from_edit(existing: Segment, data: dict) -> Segment:
    update = {}
    for field in Segment.model_fields:
        if field not in data or field == "seg_id":
            continue
        update[field] = data[field]
    if "speaker" in update:
        try:
            update["speaker"] = Speaker(update["speaker"])
        except Exception:
            update["speaker"] = existing.speaker
    if "text" in update:
        update["text"] = _clean_text(update["text"])
    return existing.model_copy(update=update)


def _apply_editor_data(script: Script, data: dict) -> Script:
    if not isinstance(data, dict):
        return script
    edited = deepcopy(script)
    if data.get("title"):
        edited.title = _clean_text(data["title"])[:60]
    if data.get("hook"):
        edited.hook = _clean_text(data["hook"])
    if data.get("outro"):
        edited.outro = _clean_text(data["outro"])

    seg_updates = data.get("segments")
    if isinstance(seg_updates, list):
        by_id = {seg.seg_id: seg for seg in edited.segments}
        by_order = {seg.order: seg for seg in edited.segments}
        for row in seg_updates:
            if not isinstance(row, dict):
                continue
            existing = by_id.get(str(row.get("seg_id") or "")) or by_order.get(int(row.get("order") or -1))
            if not existing:
                continue
            updated = _segment_from_edit(existing, row)
            for idx, seg in enumerate(edited.segments):
                if seg.seg_id == existing.seg_id:
                    edited.segments[idx] = updated
                    break
        edited.segments = sorted(edited.segments, key=lambda seg: seg.order)
    return edited


def _deterministic_polish(script: Script, plan: dict | None) -> tuple[Script, list[str]]:
    issues: list[str] = []
    for seg in script.segments:
        before = seg.text
        seg.text = _clean_text(seg.text)
        if seg.text != before:
            issues.append(f"cleaned_segment_{seg.order}")
    script.title = _clean_text(script.title)[:60]
    script.outro = _clean_text(script.outro)

    hook_source = script.hook or (script.segments[0].text if script.segments else "")
    if _is_vague_hook(hook_source):
        candidates = []
        if plan:
            candidates.extend(plan.get("hook_candidates") or [])
            if plan.get("core_conflict"):
                candidates.append(str(plan["core_conflict"]).split("，", 1)[0])
        candidates.extend([seg.text for seg in script.segments[:3]])
        replacement = next((c for c in candidates if c and not _is_vague_hook(c)), hook_source)
        script.hook = shorten_hook_text(replacement)
        if script.segments:
            script.segments[0].text = script.hook
        issues.append("replaced_vague_hook")
    else:
        script.hook = shorten_hook_text(hook_source)

    return script, issues


def run(state: PipiState) -> PipiState:
    if not state.final_script:
        return state

    script = state.final_script
    sys_prompt = render_brand_block(state.brand) + "\n\n" + load_prompt("script_editor/main.md")
    user_msg = f"""## 写稿策划
{json.dumps(state.script_plan or {}, ensure_ascii=False, indent=2)}

## 当前脚本
{json.dumps(_script_payload(script), ensure_ascii=False, indent=2)}

## 研究包核心事实
{json.dumps((state.research_pack.facts if state.research_pack else [])[:8], ensure_ascii=False, indent=2)}

请输出严格 JSON。
"""

    data, _ = call_llm_json(
        prompt=user_msg,
        system=sys_prompt,
        state=state,
        agent="script_editor",
        tier="primary",
        max_tokens=8192,
        temperature=0.35,
    )
    edited = _apply_editor_data(script, data if isinstance(data, dict) else {})
    edited, deterministic_issues = _deterministic_polish(edited, state.script_plan)
    edited = enforce_script_guards(edited, state.dialogue_mode, state.target_length_seconds)
    edited, material_report = bind_script_to_material(edited, state)

    report = {
        "llm_summary": data.get("summary", "") if isinstance(data, dict) else "",
        "deterministic_issues": deterministic_issues,
        "segments": len(edited.segments),
        "hook": edited.hook,
        "material_contract": material_report,
    }
    state.script_editor_report = report
    state.final_script = edited
    state.draft_script = edited
    state.add_decision(
        agent="script_editor",
        decision_type="script_polish",
        chosen=report,
        rationale="清理口播坏句、空钩子和不专业即兴词，再进入 audience/hook_engineer。",
        confidence=0.76,
    )
    return state
