"""3 秒钩子强度评估"""
from __future__ import annotations

import re

from core.state import Script


_BANNED_OPENERS = ("今天我们来聊", "大家好", "欢迎来到", "本期视频", "今天看一个")
_VAGUE_HOOKS = {
    "信息补充",
    "最后记住",
    "表面看那天是",
    "表面看那天是：",
    "表面看那天是，",
    "先看真实来源",
    "三条AI新闻一个信号",
    "所以问题来了",
    "我的判断",
}
_TENSION_WORDS = (
    "不是",
    "而是",
    "但",
    "却",
    "反常",
    "崩",
    "塌",
    "翻车",
    "危机",
    "抢",
    "暴涨",
    "裁员",
    "信任",
    "可靠",
    "入口",
    "客户",
    "营收",
    "财报",
    "供应商",
    "开发者",
    "SDK",
)
_STAKE_WORDS = (
    "钱",
    "美元",
    "客户",
    "入口",
    "营收",
    "财报",
    "开发者",
    "供应商",
    "算力",
    "信任",
    "可靠",
)


def _compact(text: str) -> str:
    return re.sub(r"[\s，。！？!?;；:：、]+", "", str(text or "")).strip()


def hook_strength(script: Script) -> dict:
    """看前 3 秒的钩子段是否够强"""
    if not script.segments:
        return {"score": 0.0}
    first = script.segments[0]
    text = first.text or ""
    compact = _compact(text)

    score = 0.25  # 基础可懂分，后面按短视频钩子要素加分
    pattern_interrupt_words = ["啊", "等等", "卧槽", "？", "！", "震惊", "错", "翻车"]
    if any(w in text for w in pattern_interrupt_words):
        score += 0.14
    if any(c.isdigit() for c in text):
        score += 0.12
    if first.purpose == "hook":
        score += 0.15
    if first.intensity >= 0.8:
        score += 0.1
    if any(w in text for w in _TENSION_WORDS):
        score += 0.14
    if re.search(r"[A-Za-z][A-Za-z0-9-]{2,}|[\u4e00-\u9fff]{2,}(?:AI|模型|公司|榜|论文|视频|浏览器|医疗)", text):
        score += 0.12
    if 6 <= len(compact) <= 22:
        score += 0.1
    score = min(score, 1.0)

    issues = []
    if first.estimated_duration > 4:
        issues.append("钩子段太长 (> 4s)")
        score *= 0.85
    if any(opener in text for opener in _BANNED_OPENERS):
        issues.append("禁用开场语")
        score *= 0.5
    if compact in _VAGUE_HOOKS or len(compact) < 5:
        issues.append("钩子太空泛")
        score *= 0.45
    if not any(word in text for word in _STAKE_WORDS) and not re.search(r"\d|[$￥]", text):
        issues.append("缺少利害关系")
        score *= 0.86
    if not any(w in text for w in _TENSION_WORDS) and "？" not in text and "?" not in text:
        issues.append("缺少反差/冲突/提问")
        score *= 0.82
    if not re.search(r"\d|[A-Za-z][A-Za-z0-9-]{2,}|AI|模型|公司|论文|视频|产品|榜|入口|客户|营收", text):
        issues.append("缺少具体对象")
        score *= 0.84

    return {"score": round(score, 3), "issues": issues}
