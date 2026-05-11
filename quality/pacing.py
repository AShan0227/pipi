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

    # Good short-form pacing is not just "high variance". A clear news recap can
    # have steady segments and still feel quick if the average segment is tight
    # and no single segment drags.
    if 3.0 <= avg <= 8.5:
        cadence_score = 1.0
    elif avg < 3.0:
        cadence_score = max(0.55, avg / 3.0)
    else:
        cadence_score = max(0.35, 1.0 - (avg - 8.5) / 10.0)

    variation_score = min(1.0, 0.45 + min(var / 0.6, 1.0) * 0.55)
    score = cadence_score * 0.65 + variation_score * 0.35
    if max_dur > 18:
        score *= 0.75
    elif max_dur > 12:
        score *= 0.9

    return {
        "variance_ratio": round(var, 3),
        "avg_segment_seconds": round(avg, 2),
        "longest_segment_seconds": round(max_dur, 2),
        "score": round(score, 3),
        "issues": ["有段落 > 18 秒"] if max_dur > 18 else [],
    }
