"""Chinese boundary helpers for subtitle segmentation.

The subtitle renderer needs a small, dependable layer between raw characters
and full NLP systems.  When jieba is installed, this module merges consecutive
CJK characters into words before the caption splitter chooses line breaks.  If
jieba is unavailable, it falls back to the existing token stream unchanged.
"""
from __future__ import annotations

import logging
import os
from functools import lru_cache
from typing import Iterable


DEFAULT_DOMAIN_WORDS = {
    "断在",
    "放到",
    "切成",
    "反复调用",
    "词级时间戳",
    "字幕断句",
    "语音断句",
    "字幕对齐",
    "强制对齐",
    "二次识别",
    "真实素材",
    "完整镜头",
    "半截动作",
    "证据链",
    "素材库",
    "动画图层",
    "剪辑方案",
    "口播稿",
    "配音节奏",
    "混剪",
    "时间线",
    "大模型",
    "智能体",
    "开发者",
    "工作流",
    "基础设施",
}

_JIEBA = None
_JIEBA_CONFIGURED_WORDS: set[str] = set()


def _backend_enabled() -> bool:
    raw = os.getenv("PIPI_CHINESE_SEGMENTER", "jieba").strip().lower()
    return raw not in {"0", "false", "off", "none", "disabled"}


def _is_cjk_token(token: str) -> bool:
    return bool(token) and all("\u4e00" <= ch <= "\u9fff" for ch in token)


def _load_jieba():
    global _JIEBA
    if not _backend_enabled():
        return None
    if _JIEBA is not None:
        return _JIEBA
    try:
        import jieba  # type: ignore
    except Exception:
        return None
    try:
        jieba.setLogLevel(logging.WARNING)
    except Exception:
        pass
    _JIEBA = jieba
    return _JIEBA


def _configure_jieba(protected_phrases: Iterable[str]) -> object | None:
    jieba = _load_jieba()
    if jieba is None:
        return None
    words = {
        str(word).strip()
        for word in [*DEFAULT_DOMAIN_WORDS, *list(protected_phrases)]
        if str(word).strip() and any("\u4e00" <= ch <= "\u9fff" for ch in str(word))
    }
    new_words = words - _JIEBA_CONFIGURED_WORDS
    for word in sorted(new_words, key=len, reverse=True):
        try:
            jieba.add_word(word, freq=10_000_000)
        except Exception:
            continue
    _JIEBA_CONFIGURED_WORDS.update(new_words)
    return jieba


@lru_cache(maxsize=4096)
def _jieba_cut_cached(text: str, protected_key: tuple[str, ...]) -> tuple[str, ...]:
    jieba = _configure_jieba(protected_key)
    if jieba is None:
        return tuple(text)
    try:
        words = [word for word in jieba.lcut(text, HMM=True) if word.strip()]
    except Exception:
        return tuple(text)
    if not words:
        return tuple(text)
    return tuple(words)


def segment_cjk_text(text: str, protected_phrases: Iterable[str] = ()) -> list[str]:
    """Segment one CJK-only text span into subtitle-safe word tokens."""
    if not text:
        return []
    protected_key = tuple(sorted({str(item).strip() for item in protected_phrases if str(item).strip()}))
    words = list(_jieba_cut_cached(text, protected_key))
    if _load_jieba() is not None:
        return words

    domain_words = sorted(
        {
            word
            for word in [*DEFAULT_DOMAIN_WORDS, *protected_key]
            if word and all("\u4e00" <= ch <= "\u9fff" for ch in word)
        },
        key=len,
        reverse=True,
    )
    out: list[str] = []
    idx = 0
    while idx < len(text):
        matched = next((word for word in domain_words if text.startswith(word, idx)), "")
        if matched:
            out.append(matched)
            idx += len(matched)
        else:
            out.append(text[idx])
            idx += 1
    return out


def merge_caption_tokens(tokens: list[str], protected_phrases: Iterable[str] = ()) -> list[str]:
    """Merge adjacent single CJK characters into words using jieba when present."""
    if not tokens:
        return []
    out: list[str] = []
    cjk_run: list[str] = []

    def flush() -> None:
        nonlocal cjk_run
        if not cjk_run:
            return
        text = "".join(cjk_run)
        if len(text) <= 1:
            out.append(text)
        else:
            out.extend(segment_cjk_text(text, protected_phrases))
        cjk_run = []

    for token in tokens:
        if _is_cjk_token(token):
            cjk_run.append(token)
            continue
        flush()
        out.append(token)
    flush()
    return [token for token in out if token]


def available_backend() -> str:
    """Return the currently usable Chinese segmentation backend name."""
    if _load_jieba() is not None:
        return "jieba"
    return "rule_fallback"
