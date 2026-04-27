"""Producer (总编) - 定方向

输入: brand.yaml + 用户 brief（可选）+ 最近发布历史
输出: 今日"北极星" + 格式 + 调性 + 优先级
"""
from __future__ import annotations

from agents._helpers import call_llm_json, load_prompt, render_brand_block
from core.state import PipiState


def run(state: PipiState) -> PipiState:
    brand_block = render_brand_block(state.brand)
    prompt_md = load_prompt("producer/main.md")
    user_brief = state.user_brief or "（无特殊指引，按今日热点常规出片）"

    user_msg = f"""## 用户今日 brief
{user_brief}

## 当前目标
- 平台: {state.target_platforms}
- 横竖屏: {state.target_aspect}
- 时长: {state.target_length_seconds}s
- 对话模式: {state.dialogue_mode}

请按 prompt 给出 JSON 决策。
"""

    system = brand_block + "\n\n" + prompt_md
    decision, _ = call_llm_json(
        prompt=user_msg, system=system,
        state=state, agent="producer", tier="primary",
        temperature=0.5,
    )

    # 应用决策
    fmt = decision.get("format", {})
    if fmt.get("aspect"):
        state.target_aspect = fmt["aspect"]
    if fmt.get("length_seconds"):
        state.target_length_seconds = int(fmt["length_seconds"])
    if fmt.get("dialogue_mode"):
        state.dialogue_mode = fmt["dialogue_mode"]

    state.add_decision(
        agent="producer",
        decision_type="north_star",
        chosen=decision,
        rationale=decision.get("rationale", ""),
        confidence=0.7,
    )
    # 把决策也存到 state.user_brief 给后续用
    if not state.user_brief:
        state.user_brief = decision.get("north_star", "")

    return state
