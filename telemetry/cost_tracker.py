"""成本统计"""
from __future__ import annotations

from collections import defaultdict

from core.state import PipiState


def summarize_costs(state: PipiState) -> dict:
    """按 provider/operation 汇总"""
    by_provider: dict[str, float] = defaultdict(float)
    by_op: dict[str, float] = defaultdict(float)
    total_in_tokens = 0
    total_out_tokens = 0
    total_video_seconds = 0.0
    total_yuan = 0.0

    for c in state.costs:
        by_provider[c.provider] += c.yuan
        by_op[c.operation] += c.yuan
        total_in_tokens += c.input_tokens
        total_out_tokens += c.output_tokens
        if c.operation == "video_gen":
            total_video_seconds += c.units
        total_yuan += c.yuan

    return {
        "total_yuan": round(total_yuan, 4),
        "by_provider": {k: round(v, 4) for k, v in by_provider.items()},
        "by_operation": {k: round(v, 4) for k, v in by_op.items()},
        "tokens": {"in": total_in_tokens, "out": total_out_tokens},
        "video_generated_seconds": round(total_video_seconds, 2),
    }
