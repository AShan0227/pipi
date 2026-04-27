"""Director - 把脚本变分镜"""
from __future__ import annotations

import json

from agents._helpers import call_llm_json, load_prompt, render_brand_block
from core.state import PipiState, Shot, Storyboard


def run(state: PipiState) -> PipiState:
    if not state.final_script:
        return state

    script = state.final_script
    sys_prompt = render_brand_block(state.brand) + "\n\n" + load_prompt("director/storyboard.md")

    seg_dump = [{
        "seg_id": s.seg_id,
        "order": s.order,
        "purpose": s.purpose,
        "text": s.text,
        "speaker": s.speaker.value,
        "duration": s.estimated_duration,
        "visual_style_hint": s.visual_style,
        "visual_hint": s.visual_hint,
    } for s in script.segments]

    res = state.config.get("output", {}).get("default_resolution", {})
    target_res = res.get(state.target_aspect, [1080, 1920])

    user_msg = f"""## 脚本
标题: {script.title}
模式: {state.dialogue_mode}
目标时长: {script.estimated_duration}s

## 段落
{json.dumps(seg_dump, ensure_ascii=False, indent=2)}

## 输出规格
分辨率: {target_res}
横竖屏: {state.target_aspect}

按 prompt 给出 storyboard JSON。
"""

    sb_data, _ = call_llm_json(
        prompt=user_msg, system=sys_prompt,
        state=state, agent="director", tier="primary",
        max_tokens=8192, temperature=0.5,
    )

    shots: list[Shot] = []
    for sh in sb_data.get("shots", []):
        # 过滤未知字段
        keep = {k: v for k, v in sh.items() if k in Shot.model_fields}
        shots.append(Shot(**keep))

    sb = Storyboard(
        script_id=script.script_id,
        aspect=sb_data.get("aspect", state.target_aspect),
        resolution=tuple(sb_data.get("resolution", target_res)),
        fps=int(sb_data.get("fps", 30)),
        shots=shots,
    )
    state.storyboard = sb
    state.add_decision(
        agent="director",
        decision_type="storyboard",
        chosen={"shots": len(shots), "duration": sum(sh.duration for sh in shots)},
    )
    return state
