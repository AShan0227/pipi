"""Agent 共用工具"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from apis.llm import get_llm
from core.state import PipiState

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"


def load_prompt(relative_path: str) -> str:
    """从 prompts/ 加载 markdown prompt"""
    return (PROMPTS_DIR / relative_path).read_text(encoding="utf-8")


def normalize_llm_json(data: Any) -> Any:
    """Unwrap JSON that a provider returned as a JSON-encoded string."""
    for _ in range(3):
        if not isinstance(data, str):
            return data
        text = data.strip()
        if text.startswith("```"):
            text = text.split("```", 2)[1]
            if text.startswith("json"):
                text = text[4:].strip()
            text = text.rsplit("```", 1)[0].strip()
        if not text or text[0] not in "\"[{":
            return data
        try:
            data = json.loads(text, strict=False)
        except json.JSONDecodeError:
            return data
    return data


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
    try:
        data, meta = llm.chat_json(
            messages=prompt,
            system=system,
            max_tokens=max_tokens,
            temperature=temperature,
        )
        data = normalize_llm_json(data)
    except Exception as e:
        if state is not None and ((state.config or {}).get("pipeline", {}) or {}).get("no_fallback_mode", False):
            state.add_error(
                agent=agent or "llm",
                severity="error",
                message=f"LLM 调用失败，no_fallback_mode 阻止确定性 fallback: {e}",
            )
            raise
        from agents.fallbacks import fallback_json

        data = fallback_json(agent, state, e)
        if data is None:
            raise
        meta = {
            "model": f"fallback:{agent or 'unknown'}",
            "input_tokens": 0,
            "output_tokens": 0,
            "yuan": 0.0,
            "fallback": True,
            "error": str(e),
        }
        if state is not None:
            state.add_error(
                agent=agent or "llm",
                severity="warning",
                message=f"LLM 调用失败，使用确定性 fallback: {e}",
            )
            state.add_decision(
                agent=agent or "llm",
                decision_type="llm_fallback",
                chosen={"tier": tier, "model": meta["model"]},
                rationale=str(e)[:500],
                confidence=0.35,
            )
    if state is not None:
        if meta.get("route_errors"):
            state.add_decision(
                agent=agent or "llm",
                decision_type="llm_route_retry",
                chosen={"route": meta.get("route"), "tier": tier},
                alternatives=meta.get("route_errors", []),
                rationale="高优先级 LLM 渠道失败后自动切到可用渠道。",
                confidence=0.7,
            )
        state.add_cost(
            provider=str(meta.get("provider") or meta.get("via") or "llm"),
            operation=f"llm:{agent}",
            input_tokens=meta["input_tokens"],
            output_tokens=meta["output_tokens"],
            yuan=meta["yuan"],
            note=f"model={meta['model']} route={meta.get('route', meta.get('via', 'direct'))}",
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
