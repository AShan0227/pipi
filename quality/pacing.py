"""节奏分析"""
from __future__ import annotations

import statistics

from core.state import Script


def analyze_pacing(script: Script) -> dict:
    """评估脚本节奏"""
    durations = [s.estimated_duration for s in script.segments if s.estimated_duration > 0]
    if not durations:
        return {"variance": 0, "avg": 0, "max": 0, "score": 0}

    avg = statistics.mean(durations)
    var = statistics.pstdev(durations) / avg if avg else 0
    max_dur = max(durations)

    score = min(var / 0.6, 1.0)  # 目标方差 0.6
    if max_dur > 25:
        score *= 0.7

    return {
        "variance_ratio": round(var, 3),
        "avg_segment_seconds": round(avg, 2),
        "longest_segment_seconds": round(max_dur, 2),
        "score": round(score, 3),
        "issues": ["有段落 > 25 秒"] if max_dur > 25 else [],
    }
