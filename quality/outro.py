"""结尾 CTA + 下条预告生成"""
from __future__ import annotations

from agents._helpers import call_llm_json, render_brand_block
from core.state import PipiState


def generate_outro_with_teaser(state: PipiState) -> str:
    """生成结尾 - 关注 + 下条预告"""
    if not state.final_script:
        return ""
    sys = render_brand_block(state.brand) + "\n\n你写抖音视频结尾，要求：1) 一个金句总结 2) 下条预告留悬念 3) 不要'喜欢就点赞关注'这种俗套。"
    msg = f"""选题: {state.final_script.title}
当前 outro: {state.final_script.outro}

输出 JSON: {{"outro": "..."}}
"""
    data, _ = call_llm_json(
        prompt=msg, system=sys, state=state, agent="outro_gen",
        tier="fast", temperature=0.7, max_tokens=512,
    )
    return data.get("outro", state.final_script.outro)
