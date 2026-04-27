"""LLM 路由 - 根据 task 难度选模型"""
import os
from typing import Literal

from apis.llm.claude import ClaudeClient

# 单例
_clients: dict[str, "ClaudeClient"] = {}


def get_llm(tier: Literal["primary", "fast", "fallback"] = "primary") -> ClaudeClient:
    if tier in _clients:
        return _clients[tier]

    model_map = {
        "primary": os.getenv("PIPI_MODEL_PRIMARY", "claude-opus-4-7"),
        "fast": os.getenv("PIPI_MODEL_FAST", "claude-haiku-4-5-20251001"),
        "fallback": os.getenv("PIPI_MODEL_FALLBACK", "claude-haiku-4-5-20251001"),
    }
    client = ClaudeClient(model=model_map[tier])
    _clients[tier] = client
    return client
