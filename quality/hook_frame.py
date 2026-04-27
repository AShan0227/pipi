"""3 秒钩子强度评估"""
from __future__ import annotations

from core.state import Script


def hook_strength(script: Script) -> dict:
    """看前 3 秒的钩子段是否够强"""
    if not script.segments:
        return {"score": 0.0}
    first = script.segments[0]
    text = first.text or ""

    score = 0.4  # 基础
    pattern_interrupt_words = ["啊", "等等", "卧槽", "？", "！", "震惊", "错", "翻车"]
    if any(w in text for w in pattern_interrupt_words):
        score += 0.2
    if any(c.isdigit() for c in text):
        score += 0.15
    if first.purpose == "hook":
        score += 0.15
    if first.intensity >= 0.8:
        score += 0.1
    score = min(score, 1.0)

    issues = []
    if first.estimated_duration > 4:
        issues.append("钩子段太长 (> 4s)")
        score *= 0.85
    if "今天我们来聊" in text or "大家好" in text:
        issues.append("禁用语：今天我们来聊 / 大家好")
        score *= 0.5

    return {"score": round(score, 3), "issues": issues}
