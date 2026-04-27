"""LLM 路由 - 选 backend (cli=订阅版 / api=API key) + tier (primary/fast/fallback)"""
import os
from typing import Literal, Union

_clients: dict[str, object] = {}


def get_llm(tier: Literal["primary", "fast", "fallback"] = "primary"):
    """
    返回与 ClaudeClient/ClaudeCLIClient 同接口的对象。
    PIPI_LLM_BACKEND=cli (默认) → 用本地 claude CLI（你的订阅版）
    PIPI_LLM_BACKEND=api          → 用 ANTHROPIC_API_KEY
    """
    backend = os.getenv("PIPI_LLM_BACKEND", "cli").lower()
    cache_key = f"{backend}:{tier}"
    if cache_key in _clients:
        return _clients[cache_key]

    cli_model_map = {
        "primary": os.getenv("PIPI_CLI_MODEL_PRIMARY", "opus"),
        "fast": os.getenv("PIPI_CLI_MODEL_FAST", "haiku"),
        "fallback": os.getenv("PIPI_CLI_MODEL_FALLBACK", "haiku"),
    }
    api_model_map = {
        "primary": os.getenv("PIPI_MODEL_PRIMARY", "claude-opus-4-7"),
        "fast": os.getenv("PIPI_MODEL_FAST", "claude-haiku-4-5-20251001"),
        "fallback": os.getenv("PIPI_MODEL_FALLBACK", "claude-haiku-4-5-20251001"),
    }

    if backend == "cli":
        from apis.llm.claude_cli import ClaudeCLIClient
        client = ClaudeCLIClient(model=cli_model_map[tier])
    else:
        from apis.llm.claude import ClaudeClient
        client = ClaudeClient(model=api_model_map[tier])
    _clients[cache_key] = client
    return client
