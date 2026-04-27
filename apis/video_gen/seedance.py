"""Seedance 2.0 (ByteDance Volcengine) - 兜底用，付费

新用户送 500 万 tokens (≈ 16 条 15s)
之后 ¥1/秒
"""
from __future__ import annotations

import os


def generate(prompt: str, kwargs: dict) -> str:
    api_key = os.getenv("SEEDANCE_API_KEY") or os.getenv("VOLCENGINE_AK")
    if not api_key:
        raise RuntimeError("SEEDANCE_API_KEY/VOLCENGINE_AK 未配置")
    raise NotImplementedError(
        "Seedance 接入占位 - 文档: https://www.volcengine.com/docs/82379"
    )
