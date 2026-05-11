"""LLM 路由 - 选 backend 或按优先级自动兜底。"""
import os
from typing import Literal

from core.env import load_env

_clients: dict[str, object] = {}


def get_llm(tier: Literal["primary", "fast", "fallback"] = "primary"):
    """
    返回与 ClaudeClient/ClaudeCLIClient 同接口的对象。
    推荐：
      PIPI_LLM_BACKEND=auto
      PIPI_LLM_PRIORITY=codex_cli,deepseek,openai,qwen,kimi,openai_compatible,claude_cli

    兼容旧配置：
      PIPI_LLM_BACKEND=codex_cli/cli/api/openai_compatible/deepseek/openai
    """
    load_env()
    backend = os.getenv("PIPI_LLM_BACKEND", "auto").lower()
    cache_key = f"{backend}:{tier}"
    if cache_key in _clients:
        return _clients[cache_key]

    if backend in {
        "auto", "router", "multi", "anthropic", "api", "claude", "claude_api",
        "openai", "deepseek", "qwen", "kimi", "ollama", "codex", "codex_cli",
    } or os.getenv("PIPI_LLM_PRIORITY") or os.getenv("PIPI_LLM_BACKENDS"):
        from apis.llm.router import RouterLLMClient, build_routes
        client = RouterLLMClient(tier, build_routes(tier))
        _clients[cache_key] = client
        return client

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
    elif backend in {"codex", "codex_cli"}:
        from apis.llm.codex_cli import CodexCLIClient
        model = (
            os.getenv(f"PIPI_CODEX_MODEL_{tier.upper()}")
            or os.getenv("PIPI_CODEX_MODEL")
            or "gpt-5.5"
        )
        client = CodexCLIClient(model=model)
    elif backend == "api":
        from apis.llm.claude import ClaudeClient
        client = ClaudeClient(model=api_model_map[tier])
    elif backend in {"openai", "openai_compatible", "compatible"}:
        from apis.llm.openai_compatible import OpenAICompatibleClient
        model = os.getenv(f"PIPI_MODEL_{tier.upper()}") or os.getenv("OPENAI_MODEL") or "deepseek-chat"
        client = OpenAICompatibleClient(model=model)
    else:
        raise RuntimeError(
            f"Unknown PIPI_LLM_BACKEND={backend}. Use auto, codex_cli, cli, api, openai, deepseek, qwen, kimi, or openai_compatible."
        )
    _clients[cache_key] = client
    return client


def describe_llm_routes(tier: Literal["primary", "fast", "fallback"] = "primary"):
    load_env()
    from apis.llm.router import describe_routes
    return describe_routes(tier)
