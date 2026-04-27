"""Critic - 质检"""
from __future__ import annotations

import json

from agents._helpers import call_llm_json, load_prompt, render_brand_block
from core.state import PipiState


def run(state: PipiState) -> PipiState:
    if not state.render_output or not state.final_script:
        return state

    script = state.final_script
    sb = state.storyboard

    sys_prompt = render_brand_block(state.brand) + "\n\n" + load_prompt("critic/quality_check.md")
    user_msg = f"""## 视频元数据
- 时长: {state.render_output.duration}s
- 分辨率: {state.render_output.resolution}
- 横竖屏: {state.render_output.aspect}
- 字幕: {state.render_output.has_subtitles}

## 脚本概要
- 标题: {script.title}
- 钩子: {script.hook}
- 段数: {len(script.segments)}
- 模式: {state.dialogue_mode}

## 段落自评分
{json.dumps([{
    'seg_id': s.seg_id, 'purpose': s.purpose,
    'info': s.info_score, 'fun': s.fun_score, 'opinion': s.opinion_score,
} for s in script.segments], ensure_ascii=False)}

## 分镜数
{len(sb.shots) if sb else 0}

按 prompt 输出质检 JSON。
"""

    verdict, _ = call_llm_json(
        prompt=user_msg, system=sys_prompt,
        state=state, agent="critic", tier="primary",
        max_tokens=2048, temperature=0.3,
    )

    state.add_decision(
        agent="critic",
        decision_type="quality_verdict",
        chosen=verdict,
        confidence=sum(verdict.get("scores", {}).values()) / max(len(verdict.get("scores", {}) or {1: 1}), 1),
    )
    return state
