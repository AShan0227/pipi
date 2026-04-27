"""Agent 共用工具"""
from __future__ import annotations

from pathlib import Path

from apis.llm import get_llm
from core.state import PipiState

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"


def load_prompt(relative_path: str) -> str:
    """从 prompts/ 加载 markdown prompt"""
    return (PROMPTS_DIR / relative_path).read_text(encoding="utf-8")


def call_llm_json(
    prompt: str,
    system: str | None = None,
    *,
    tier: str = "primary",
    state: PipiState | None = None,
    agent: str = "",
    max_tokens: int = 4096,
    temperature: float = 0.4,
):
    """统一 LLM JSON 调用 + cost 记账"""
    llm = get_llm(tier)
    data, meta = llm.chat_json(
        messages=prompt,
        system=system,
        max_tokens=max_tokens,
        temperature=temperature,
    )
    if state is not None:
        state.add_cost(
            provider="claude",
            operation=f"llm:{agent}",
            input_tokens=meta["input_tokens"],
            output_tokens=meta["output_tokens"],
            yuan=meta["yuan"],
            note=f"model={meta['model']}",
        )
    return data, meta


def render_brand_block(brand: dict) -> str:
    """把 brand.yaml 关键信息变成 system prompt 的一段"""
    return f"""# Pipi 频道 DNA
- 名字: {brand.get('channel_name')}
- 标签: {brand.get('tagline')}
- 受众: 核心 {int(brand['audience']['core']*100)}% AI 从业者 / 中坚 {int(brand['audience']['middle']*100)}% PM 创业者 / 外围 {int(brand['audience']['outer']*100)}% 普通人
- 内容公式: 信息 {int(brand['content_formula']['info']*100)}% + 趣味 {int(brand['content_formula']['fun']*100)}% + 观点 {int(brand['content_formula']['opinion']*100)}% + 实用 {int(brand['content_formula']['utility']*100)}%
- 调性: {', '.join(brand.get('tone', []))}
"""
