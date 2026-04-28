"""Visual Treatment - 视觉总策划

在 screenwriter 前面跑：定义全片视觉锚点（场景/motif/色调/主角），
让 director 之后给每个 shot 标 scene_anchor_id，同场景延续画面。
"""
from __future__ import annotations

import json

from agents._helpers import call_llm_json, load_prompt, render_brand_block
from core.state import PipiState


def run(state: PipiState) -> PipiState:
    if not state.selected_topic or not state.research_pack:
        return state

    sys_prompt = render_brand_block(state.brand) + "\n\n" + load_prompt("visual_treatment/main.md")
    topic = state.selected_topic
    pack = state.research_pack

    user_msg = f"""## 选题
{topic.title}
角度: {topic.angle}

## 信息包摘要
事实: {json.dumps(pack.facts[:5], ensure_ascii=False)}
关键人物 / 公司: {json.dumps([q.get('who') if isinstance(q, dict) else q for q in pack.quotes[:5]], ensure_ascii=False)}
数据: {json.dumps(pack.numbers[:5], ensure_ascii=False)}

## 目标时长
{state.target_length_seconds}s

按 prompt 输出视觉策划 JSON。
"""

    treatment, _ = call_llm_json(
        prompt=user_msg, system=sys_prompt,
        state=state, agent="visual_treatment", tier="primary",
        max_tokens=2048, temperature=0.5,
    )

    # 把 treatment 写到 brand（供 director 看）
    state.brand["_visual_treatment"] = treatment
    state.add_decision(
        agent="visual_treatment",
        decision_type="treatment",
        chosen={
            "tone": treatment.get("tone"),
            "scenes_count": len(treatment.get("scenes", [])),
            "protagonist": treatment.get("key_protagonist", {}).get("name"),
            "motif": treatment.get("motif", {}).get("name"),
        },
    )
    return state
