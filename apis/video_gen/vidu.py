"""Vidu - 7-day unlimited trial / 占位实现"""
from __future__ import annotations

import os


def generate(prompt: str, kwargs: dict) -> str:
    if not os.getenv("VIDU_API_KEY"):
        raise RuntimeError("VIDU_API_KEY 未配置")
    raise NotImplementedError("Vidu 接入占位 - 文档: https://www.vidu.com/api")
