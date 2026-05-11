"""Producer (总编) - 定方向

升级：读 KB 最新 briefing 作为今日 north star
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

from agents._helpers import call_llm_json, load_prompt, render_brand_block
from core.state import PipiState


def _load_today_briefing() -> str:
    p = Path("./data/knowledge/briefings") / f"{date.today().isoformat()}.md"
    if p.exists():
        return p.read_text(encoding="utf-8")[:4000]  # 最多 4k chars
    return ""


def run(state: PipiState) -> PipiState:
    brand_block = render_brand_block(state.brand)
    prompt_md = load_prompt("producer/main.md")
    user_brief = state.user_brief or "（无特殊指引，按今日热点常规出片）"

    briefing = _load_today_briefing()
    briefing_block = f"\n\n## KB 今日故事线（来自后台 daemon）\n{briefing}\n" if briefing else ""

    user_msg = f"""## 用户今日 brief
{user_brief}

## 当前目标
- 平台: {state.target_platforms}
- 横竖屏: {state.target_aspect}
- 时长: {state.target_length_seconds}s
- 对话模式: {state.dialogue_mode}
{briefing_block}

请按 prompt 给出 JSON 决策。
"""

    system = brand_block + "\n\n" + prompt_md
    decision, _ = call_llm_json(
        prompt=user_msg, system=system,
        state=state, agent="producer", tier="primary",
        temperature=0.5,
    )

    fmt = decision.get("format", {})
    if fmt.get("aspect"):
        state.target_aspect = fmt["aspect"]
    if fmt.get("length_seconds"):
        state.target_length_seconds = int(fmt["length_seconds"])
    if fmt.get("dialogue_mode") and not state.dialogue_mode_locked:
        state.dialogue_mode = fmt["dialogue_mode"]

    state.add_decision(
        agent="producer",
        decision_type="north_star",
        chosen=decision,
        rationale=decision.get("rationale", ""),
        confidence=0.7,
    )
    if not state.user_brief:
        state.user_brief = decision.get("north_star", "")

    return state
