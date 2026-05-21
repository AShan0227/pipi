"""Hook Engineer - 根据观众预测改脚本"""
from __future__ import annotations

import json
import re

from agents._helpers import call_llm_json, load_prompt, render_brand_block
from core.language import language_instruction
from core.material_contract import bind_script_to_material
from core.quality_guards import ensure_hook_edits, enforce_script_guards, looks_truncated_script_text
from core.script_language import enforce_script_content_language
from core.state import HookEdit, PipiState, Segment


def _clean_hook_text(text: str) -> str:
    cleaned = str(text or "")
    for bad in ("哦不对", "反正差不多", "据悉", "据了解", "记住，。"):
        cleaned = cleaned.replace(bad, "")
    for old, new in {
        "，。": "。",
        "。。": "。",
        "！！": "！",
        "？？": "？",
    }.items():
        cleaned = cleaned.replace(old, new)
    return cleaned.strip(" ，。；;")


_CORRECTION_BAIT_RE = re.compile(r"(故意|小错|说错|错一位|纠错欲|骗纠错|版本号说错)")
_FACT_TOKEN_RE = re.compile(
    r"(?ix)"
    r"\b(?:GPT|Claude|Gemini|Llama|Qwen|DeepSeek|Sora|Veo|Kling|Vidu)"
    r"[-\s]?[A-Za-z]*\s*\d+(?:\.\d+)?\b"
    r"|"
    r"\b\d+(?:\.\d+)?\s*(?:%|％|倍|x|X|B|M|K|T|亿|万|百万|千万|十亿|万亿)?\b"
)


def _fact_tokens(text: str) -> set[str]:
    tokens: set[str] = set()
    for match in _FACT_TOKEN_RE.finditer(text or ""):
        token = re.sub(r"\s+", "", match.group(0)).lower()
        if token:
            tokens.add(token)
    return tokens


def _trusted_context_text(state: PipiState) -> str:
    chunks: list[str] = []
    topic = state.selected_topic
    if topic:
        chunks.extend([topic.title, topic.angle, topic.why_now, " ".join(topic.keywords or [])])
        for item in topic.source_items:
            chunks.extend([item.title, item.summary or "", item.full_text or "", item.url])
    pack = state.research_pack
    if pack:
        chunks.append(json.dumps({
            "facts": pack.facts,
            "quotes": pack.quotes,
            "numbers": pack.numbers,
            "backstory": pack.backstory,
            "related_drama": pack.related_drama,
            "counter_views": pack.counter_views,
        }, ensure_ascii=False))
    material_pack = state.material_pack
    if material_pack:
        for asset in material_pack.assets:
            chunks.extend([asset.title, asset.description, asset.purpose, asset.source_url])
    return "\n".join(str(c) for c in chunks if c)


def _hook_edit_is_safe(edit: dict, segment: Segment, state: PipiState) -> tuple[bool, str]:
    rationale = str(edit.get("rationale") or "")
    after = str(edit.get("after") or "")
    before = str(edit.get("before") or segment.text or "")
    action = str(edit.get("action") or "")
    combined = f"{rationale}\n{after}"
    if _CORRECTION_BAIT_RE.search(combined):
        return False, "correction_bait"
    if action == "plant" and any(word in rationale for word in ("错", "纠正", "纠错")):
        return False, "unsafe_plant"
    cleaned_after = _clean_hook_text(after)
    if not cleaned_after:
        return False, "empty_after"
    if looks_truncated_script_text(cleaned_after):
        return False, "truncated_after"
    allowed = _fact_tokens(before) | _fact_tokens(_trusted_context_text(state))
    introduced = _fact_tokens(cleaned_after) - allowed
    if introduced:
        return False, f"unsupported_fact_tokens:{','.join(sorted(introduced))}"
    return True, ""


def run(state: PipiState) -> PipiState:
    if not state.final_script:
        return state

    script = state.final_script
    predictions = state.audience_predictions

    # 整理：每段引发的预测评论
    by_seg: dict[str, list] = {}
    for p in predictions:
        if p.segment_id:
            by_seg.setdefault(p.segment_id, []).append({
                "persona": p.persona_id,
                "comment": p.comment_text,
                "potential": p.discussion_potential,
            })
    no_seg = [p for p in predictions if not p.segment_id]

    seg_dump = []
    for s in script.segments:
        seg_dump.append({
            "seg_id": s.seg_id,
            "order": s.order,
            "purpose": s.purpose,
            "text": s.text,
            "speaker": s.speaker.value,
            "predicted_comments": by_seg.get(s.seg_id, []),
        })

    sys_prompt = render_brand_block(state.brand) + "\n\n" + load_prompt("hook_engineer/main.md")
    user_msg = f"""## 当前脚本（按段落+预测评论）
{json.dumps(seg_dump, ensure_ascii=False, indent=2)}

## 整体感受类评论
{json.dumps([{'persona': p.persona_id, 'c': p.comment_text} for p in no_seg], ensure_ascii=False)}

## 语言要求
{language_instruction(state)}

请输出 JSON 数组（最多 7 条修改建议）。
"""

    edits, _ = call_llm_json(
        prompt=user_msg, system=sys_prompt,
        state=state, agent="hook_engineer", tier="primary",
        max_tokens=4096, temperature=0.6,
    )

    hook_edits: list[HookEdit] = []
    seg_map = {s.seg_id: s for s in script.segments}
    if not isinstance(edits, list):
        edits = edits.get("edits", []) if isinstance(edits, dict) else []
    for e in edits:
        if not isinstance(e, dict):
            continue
        seg_id = e.get("segment_id")
        if seg_id not in seg_map:
            continue
        action = e.get("action", "amplify")
        before = e.get("before") or seg_map[seg_id].text
        after = _clean_hook_text(e.get("after") or before)
        ok, reason = _hook_edit_is_safe({**e, "before": before, "after": after}, seg_map[seg_id], state)
        if not ok:
            state.add_decision(
                agent="hook_engineer",
                decision_type="rejected_hook_edit",
                chosen={"segment_id": seg_id, "reason": reason, "action": action},
                confidence=0.82,
            )
            continue

        edit = HookEdit(
            segment_id=seg_id,
            action=action,
            rationale=e.get("rationale", ""),
            before=before,
            after=after,
            target_personas=e.get("target_personas", []),
        )
        hook_edits.append(edit)

        if action != "suppress":  # apply
            seg_map[seg_id].text = after

    script.hook = _clean_hook_text(script.hook)
    script.outro = _clean_hook_text(script.outro)
    for seg in script.segments:
        seg.text = _clean_hook_text(seg.text)
    script = enforce_script_guards(script, state.dialogue_mode, state.target_length_seconds)
    script = enforce_script_content_language(script, state)
    script, material_report = bind_script_to_material(script, state)
    state.hook_edits.extend(hook_edits)
    state.final_script = script
    ensure_hook_edits(state)

    if hook_edits:
        state.add_decision(
            agent="hook_engineer",
            decision_type="hook_edits",
            chosen={"applied_count": len(hook_edits), "material_contract": material_report},
        )
    else:
        state.add_decision(
            agent="hook_engineer",
            decision_type="material_contract_rebind",
            chosen=material_report,
            rationale="hook 修改后重新绑定脚本段落与素材，避免字幕偏离可用画面。",
            confidence=0.74,
        )
    return state
