"""Multi-provider LLM router.

The project can keep Codex CLI/GPT, Claude, OpenAI/GPT, DeepSeek, and other
OpenAI-compatible providers configured at the same time. The router tries them
in priority order and returns the first successful response.
"""
from __future__ import annotations

import os
import shutil
import time
from dataclasses import dataclass
from typing import Any, Callable, Literal


Tier = Literal["primary", "fast", "fallback"]


class LLMRouteError(RuntimeError):
    pass


_ROUTE_COOLDOWNS: dict[tuple[str, str], tuple[float, str]] = {}


def _route_circuit_enabled() -> bool:
    return os.getenv("PIPI_LLM_ROUTE_CIRCUIT_BREAKER", "1") != "0"


def _route_cooldown_seconds() -> float:
    try:
        return max(0.0, float(os.getenv("PIPI_LLM_ROUTE_COOLDOWN_SECONDS", "600")))
    except Exception:
        return 600.0


def _looks_like_unavailable_route(error: Exception) -> bool:
    text = str(error).lower()
    return any(
        marker in text
        for marker in [
            "timeout",
            "timed out",
            "read timed out",
            "connect timeout",
            "deadline",
            "temporarily unavailable",
            "401",
            "403",
            "unauthorized",
            "forbidden",
            "failed to authent",
            "authentication",
            "invalid api key",
            "api key",
        ]
    )


def _cooldown_key(tier: str, route_name: str) -> tuple[str, str]:
    return (tier, route_name)


def _cooldown_reason(tier: str, route_name: str) -> str | None:
    if not _route_circuit_enabled():
        return None
    key = _cooldown_key(tier, route_name)
    until, reason = _ROUTE_COOLDOWNS.get(key, (0.0, ""))
    now = time.time()
    if until <= now:
        _ROUTE_COOLDOWNS.pop(key, None)
        return None
    return f"cooldown {int(until - now)}s after recent failure: {reason[:160]}"


def _mark_route_failure(tier: str, route_name: str, error: Exception) -> None:
    if not _route_circuit_enabled() or not _looks_like_unavailable_route(error):
        return
    cooldown = _route_cooldown_seconds()
    if cooldown <= 0:
        return
    _ROUTE_COOLDOWNS[_cooldown_key(tier, route_name)] = (
        time.time() + cooldown,
        str(error),
    )


def clear_route_cooldowns() -> None:
    """Testing/diagnostic helper."""
    _ROUTE_COOLDOWNS.clear()


@dataclass(frozen=True)
class RouteSpec:
    name: str
    configured: bool
    reason: str
    factory: Callable[[], object]


class RouterLLMClient:
    def __init__(self, tier: Tier, routes: list[RouteSpec]):
        self.tier = tier
        self.routes = routes

    def _attempt(self, method: str, *args, **kwargs) -> tuple[Any, dict]:
        errors: list[str] = []
        skipped: list[str] = []
        for route in self.routes:
            if not route.configured and os.getenv("PIPI_LLM_SKIP_UNCONFIGURED", "1") != "0":
                skipped.append(f"{route.name}: {route.reason}")
                continue
            cooldown_reason = _cooldown_reason(self.tier, route.name)
            if cooldown_reason:
                skipped.append(f"{route.name}: {cooldown_reason}")
                continue
            try:
                client = route.factory()
                result, meta = getattr(client, method)(*args, **kwargs)
                meta = dict(meta or {})
                meta.setdefault("provider", route.name)
                meta.setdefault("via", route.name)
                meta["route"] = route.name
                if errors:
                    meta["route_errors"] = errors[-3:]
                if skipped:
                    meta["route_skipped"] = skipped[-5:]
                _ROUTE_COOLDOWNS.pop(_cooldown_key(self.tier, route.name), None)
                return result, meta
            except Exception as e:
                errors.append(f"{route.name}: {str(e)[:240]}")
                _mark_route_failure(self.tier, route.name, e)
                continue

        details = "; ".join(errors + skipped)
        raise LLMRouteError(f"All LLM routes failed for tier={self.tier}: {details}")

    def chat(self, *args, **kwargs) -> tuple[str, dict]:
        return self._attempt("chat", *args, **kwargs)

    def chat_json(self, *args, **kwargs) -> tuple[Any, dict]:
        return self._attempt("chat_json", *args, **kwargs)


def _env_first(*names: str) -> str | None:
    for name in names:
        value = os.getenv(name)
        if value:
            return value
    return None


def _model_for(prefix: str, tier: Tier, default: str) -> str:
    return (
        os.getenv(f"{prefix}_MODEL_{tier.upper()}")
        or os.getenv(f"{prefix}_MODEL")
        or os.getenv(f"PIPI_MODEL_{tier.upper()}")
        or default
    )


def _anthropic_model(tier: Tier) -> str:
    defaults = {
        "primary": "claude-opus-4-7",
        "fast": "claude-haiku-4-5-20251001",
        "fallback": "claude-haiku-4-5-20251001",
    }
    return (
        os.getenv(f"PIPI_ANTHROPIC_MODEL_{tier.upper()}")
        or os.getenv(f"PIPI_MODEL_{tier.upper()}")
        or defaults[tier]
    )


def _claude_cli_model(tier: Tier) -> str:
    defaults = {"primary": "opus", "fast": "haiku", "fallback": "haiku"}
    return os.getenv(f"PIPI_CLI_MODEL_{tier.upper()}") or defaults[tier]


def _codex_cli_model(tier: Tier) -> str:
    defaults = {"primary": "gpt-5.5", "fast": "gpt-5.5", "fallback": "gpt-5.5"}
    return _model_for("PIPI_CODEX", tier, defaults[tier])


def _openai_model(tier: Tier) -> str:
    defaults = {"primary": "gpt-5.2", "fast": "gpt-5.2-mini", "fallback": "gpt-5.2-mini"}
    return (
        os.getenv(f"PIPI_OPENAI_MODEL_{tier.upper()}")
        or os.getenv("PIPI_OPENAI_MODEL")
        or os.getenv(f"OPENAI_MODEL_{tier.upper()}")
        or os.getenv("OPENAI_MODEL")
        or defaults[tier]
    )


def _deepseek_model(tier: Tier) -> str:
    defaults = {"primary": "deepseek-chat", "fast": "deepseek-chat", "fallback": "deepseek-chat"}
    return _model_for("PIPI_DEEPSEEK", tier, os.getenv("DEEPSEEK_MODEL") or defaults[tier])


def _qwen_model(tier: Tier) -> str:
    defaults = {"primary": "qwen-plus", "fast": "qwen-turbo", "fallback": "qwen-turbo"}
    return _model_for("PIPI_QWEN", tier, os.getenv("QWEN_MODEL") or defaults[tier])


def _kimi_model(tier: Tier) -> str:
    defaults = {"primary": "moonshot-v1-32k", "fast": "moonshot-v1-8k", "fallback": "moonshot-v1-8k"}
    return _model_for("PIPI_KIMI", tier, os.getenv("KIMI_MODEL") or defaults[tier])


def _generic_compatible_model(tier: Tier) -> str:
    return os.getenv(f"PIPI_MODEL_{tier.upper()}") or os.getenv("OPENAI_MODEL") or "deepseek-chat"


def _route_names() -> list[str]:
    raw = (
        os.getenv("PIPI_LLM_PRIORITY")
        or os.getenv("PIPI_LLM_BACKENDS")
        or os.getenv("PIPI_LLM_BACKEND")
        or "codex_cli,anthropic,deepseek,openai,qwen,kimi,openai_compatible,claude_cli"
    )
    aliases = {
        "api": "anthropic",
        "claude": "anthropic",
        "claude_api": "anthropic",
        "anthropic_api": "anthropic",
        "cli": "claude_cli",
        "claude-code": "claude_cli",
        "claude_cli": "claude_cli",
        "codex": "codex_cli",
        "codex-cli": "codex_cli",
        "codex_cli": "codex_cli",
        "gpt": "codex_cli",
        "gpt55": "codex_cli",
        "gpt-5.5": "codex_cli",
        "compatible": "openai_compatible",
        "openai-compatible": "openai_compatible",
        "openai_compatible": "openai_compatible",
        "router": "codex_cli,anthropic,deepseek,openai,qwen,kimi,openai_compatible,claude_cli",
        "auto": "codex_cli,anthropic,deepseek,openai,qwen,kimi,openai_compatible,claude_cli",
        "multi": "codex_cli,anthropic,deepseek,openai,qwen,kimi,openai_compatible,claude_cli",
    }
    names: list[str] = []
    for item in raw.replace(";", ",").split(","):
        key = item.strip().lower()
        if not key:
            continue
        mapped = aliases.get(key, key)
        for name in mapped.split(","):
            name = name.strip()
            if name and name not in names:
                names.append(name)
    return names


def build_routes(tier: Tier) -> list[RouteSpec]:
    from apis.llm.claude import ClaudeClient
    from apis.llm.claude_cli import ClaudeCLIClient
    from apis.llm.codex_cli import CodexCLIClient
    from apis.llm.openai_compatible import OpenAICompatibleClient

    codex_bin = (
        os.getenv("CODEX_CLI_PATH")
        or shutil.which("codex")
        or "/Applications/Codex.app/Contents/Resources/codex"
    )

    specs: dict[str, RouteSpec] = {
        "codex_cli": RouteSpec(
            name="codex_cli",
            configured=bool(codex_bin and os.path.exists(codex_bin)),
            reason="codex CLI 未找到",
            factory=lambda: CodexCLIClient(model=_codex_cli_model(tier), bin_path=codex_bin),
        ),
        "anthropic": RouteSpec(
            name="anthropic",
            configured=bool(os.getenv("ANTHROPIC_API_KEY")),
            reason="ANTHROPIC_API_KEY 未设置",
            factory=lambda: ClaudeClient(model=_anthropic_model(tier)),
        ),
        "claude_cli": RouteSpec(
            name="claude_cli",
            configured=bool(shutil.which("claude")),
            reason="claude CLI 未找到",
            factory=lambda: ClaudeCLIClient(model=_claude_cli_model(tier)),
        ),
        "openai": RouteSpec(
            name="openai",
            configured=bool(_env_first("OPENAI_API_KEY", "PIPI_OPENAI_API_KEY")),
            reason="OPENAI_API_KEY/PIPI_OPENAI_API_KEY 未设置",
            factory=lambda: OpenAICompatibleClient(
                model=_openai_model(tier),
                base_url=os.getenv("PIPI_OPENAI_BASE_URL") or "https://api.openai.com/v1",
                api_key=_env_first("OPENAI_API_KEY", "PIPI_OPENAI_API_KEY"),
                provider="openai",
            ),
        ),
        "deepseek": RouteSpec(
            name="deepseek",
            configured=bool(_env_first("DEEPSEEK_API_KEY", "PIPI_DEEPSEEK_API_KEY")),
            reason="DEEPSEEK_API_KEY/PIPI_DEEPSEEK_API_KEY 未设置",
            factory=lambda: OpenAICompatibleClient(
                model=_deepseek_model(tier),
                base_url=os.getenv("DEEPSEEK_BASE_URL") or "https://api.deepseek.com/v1",
                api_key=_env_first("DEEPSEEK_API_KEY", "PIPI_DEEPSEEK_API_KEY"),
                provider="deepseek",
            ),
        ),
        "qwen": RouteSpec(
            name="qwen",
            configured=bool(_env_first("QWEN_API_KEY", "DASHSCOPE_API_KEY", "PIPI_QWEN_API_KEY")),
            reason="QWEN_API_KEY/DASHSCOPE_API_KEY/PIPI_QWEN_API_KEY 未设置",
            factory=lambda: OpenAICompatibleClient(
                model=_qwen_model(tier),
                base_url=os.getenv("QWEN_BASE_URL") or "https://dashscope.aliyuncs.com/compatible-mode/v1",
                api_key=_env_first("QWEN_API_KEY", "DASHSCOPE_API_KEY", "PIPI_QWEN_API_KEY"),
                provider="qwen",
            ),
        ),
        "kimi": RouteSpec(
            name="kimi",
            configured=bool(_env_first("KIMI_API_KEY", "MOONSHOT_API_KEY", "PIPI_KIMI_API_KEY")),
            reason="KIMI_API_KEY/MOONSHOT_API_KEY/PIPI_KIMI_API_KEY 未设置",
            factory=lambda: OpenAICompatibleClient(
                model=_kimi_model(tier),
                base_url=os.getenv("KIMI_BASE_URL") or "https://api.moonshot.cn/v1",
                api_key=_env_first("KIMI_API_KEY", "MOONSHOT_API_KEY", "PIPI_KIMI_API_KEY"),
                provider="kimi",
            ),
        ),
        "openai_compatible": RouteSpec(
            name="openai_compatible",
            configured=bool(os.getenv("OPENAI_BASE_URL") and _env_first("OPENAI_API_KEY", "PIPI_OPENAI_API_KEY")),
            reason="OPENAI_BASE_URL + OPENAI_API_KEY/PIPI_OPENAI_API_KEY 未设置",
            factory=lambda: OpenAICompatibleClient(
                model=_generic_compatible_model(tier),
                base_url=os.getenv("OPENAI_BASE_URL"),
                api_key=_env_first("OPENAI_API_KEY", "PIPI_OPENAI_API_KEY"),
                provider="openai_compatible",
            ),
        ),
        "ollama": RouteSpec(
            name="ollama",
            configured=True,
            reason="local ollama",
            factory=lambda: OpenAICompatibleClient(
                model=os.getenv(f"OLLAMA_MODEL_{tier.upper()}") or os.getenv("OLLAMA_MODEL") or "qwen2.5:7b",
                base_url=os.getenv("OLLAMA_BASE_URL") or "http://localhost:11434/v1",
                api_key=os.getenv("OLLAMA_API_KEY") or "ollama",
                provider="ollama",
            ),
        ),
    }

    routes: list[RouteSpec] = []
    for name in _route_names():
        spec = specs.get(name)
        if spec:
            routes.append(spec)
    return routes or [specs["claude_cli"]]


def describe_routes(tier: Tier = "primary") -> list[dict[str, str | bool]]:
    return [
        {
            "name": route.name,
            "configured": route.configured,
            "reason": "" if route.configured else route.reason,
        }
        for route in build_routes(tier)
    ]
