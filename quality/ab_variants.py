"""A/B 变体生成 - 关键段落生成多版本

Phase 1 实现：在 hook 和 outro 上生成 2 个变体，由 critic 选最优。
"""
from __future__ import annotations

import json

from agents._helpers import call_llm_json, render_brand_block
from core.state import PipiState


def generate_hook_variants(state: PipiState, n: int = 2) -> list[str]:
    """生成 N 个 hook 变体"""
    if not state.final_script:
        return []
    sys = render_brand_block(state.brand) + "\n\n你的任务是把现有 hook 改写成 N 个不同风格的版本。"

    msg = f"""## 当前 hook
{state.final_script.hook}

## 选题
{state.selected_topic.title if state.selected_topic else ''}
切入: {state.selected_topic.angle if state.selected_topic else ''}

请输出 JSON 数组，{n} 个新 hook（每个 1-2 句，节奏不同：数字爆点 / 反问 / 反共识 / 段子）。
"""
    data, _ = call_llm_json(
        prompt=msg, system=sys, state=state, agent="ab_hook",
        tier="primary", temperature=0.9, max_tokens=1024,
    )
    if isinstance(data, list):
        return [str(h) for h in data]
    return []


def pick_best_variant(variants: list[str], state: PipiState) -> str:
    """从变体里选最好的（用 quick LLM 评分）"""
    if not variants:
        return ""
    if len(variants) == 1:
        return variants[0]

    sys = "你是抖音 AI 内容运营。给每个 hook 打 0-10 分（钩子强度），输出 JSON {scores: [...]}"
    msg = "候选 hook:\n" + "\n".join(f"{i}. {h}" for i, h in enumerate(variants))

    data, _ = call_llm_json(
        prompt=msg, system=sys, state=state, agent="ab_pick",
        tier="fast", temperature=0.2, max_tokens=512,
    )
    scores = data.get("scores", [])
    if not scores:
        return variants[0]
    best_idx = max(range(len(variants)), key=lambda i: scores[i] if i < len(scores) else 0)
    return variants[best_idx]
