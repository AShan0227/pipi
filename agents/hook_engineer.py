"""Hook Engineer - 根据观众预测改脚本"""
from __future__ import annotations

import json

from agents._helpers import call_llm_json, load_prompt, render_brand_block
from core.state import HookEdit, PipiState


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
        after = e.get("after") or before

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

    state.hook_edits.extend(hook_edits)
    state.final_script = script

    state.add_decision(
        agent="hook_engineer",
        decision_type="hook_edits",
        chosen={"applied_count": len(hook_edits)},
    )
    return state
