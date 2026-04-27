"""预测 vs 实际对比 - 占位"""
from __future__ import annotations

from core.state import PipiState


def compare(state: PipiState, actual_metrics: dict) -> dict:
    """对比并返回偏差分析"""
    if not actual_metrics:
        return {}
    return {
        "predicted_top_personas": [p.persona_id for p in state.audience_predictions[:5]],
        "actual_comments": actual_metrics.get("comments_sample", []),
        "deltas": {},
    }
