from agents._helpers import normalize_llm_json
from apis.llm import codex_cli
from apis.llm.codex_cli import DEFAULT_DISABLED_FEATURES, CodexCLIClient
from agents.trend import _coerce_scored_items
from apis.llm.router import RouteSpec, RouterLLMClient, build_routes, clear_route_cooldowns


class BrokenClient:
    def chat_json(self, *args, **kwargs):
        raise RuntimeError("boom")


class GoodClient:
    def chat_json(self, *args, **kwargs):
        return {"ok": True}, {"model": "test-model", "input_tokens": 1, "output_tokens": 1, "yuan": 0.0}


class TimeoutClient:
    def chat_json(self, *args, **kwargs):
        raise TimeoutError("timed out after 1 seconds")


class AuthBrokenClient:
    def chat_json(self, *args, **kwargs):
        raise RuntimeError("Claude CLI API error 401: Failed to authenticate")


def test_router_falls_through_to_next_route():
    clear_route_cooldowns()
    router = RouterLLMClient(
        "fast",
        [
            RouteSpec("broken", True, "", lambda: BrokenClient()),
            RouteSpec("good", True, "", lambda: GoodClient()),
        ],
    )

    data, meta = router.chat_json("ping")

    assert data == {"ok": True}
    assert meta["route"] == "good"
    assert "broken" in meta["route_errors"][0]


def test_router_skips_unconfigured_routes(monkeypatch):
    clear_route_cooldowns()
    monkeypatch.setenv("PIPI_LLM_BACKEND", "deepseek")
    monkeypatch.delenv("PIPI_LLM_PRIORITY", raising=False)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("PIPI_DEEPSEEK_API_KEY", raising=False)

    routes = build_routes("fast")

    assert [r.name for r in routes] == ["deepseek"]
    assert routes[0].configured is False


def test_router_can_prioritize_codex_cli(monkeypatch):
    clear_route_cooldowns()
    monkeypatch.setenv("PIPI_LLM_PRIORITY", "codex_cli,deepseek")
    monkeypatch.setenv("CODEX_CLI_PATH", "/bin/echo")
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("PIPI_DEEPSEEK_API_KEY", raising=False)

    routes = build_routes("primary")

    assert [route.name for route in routes] == ["codex_cli", "deepseek"]
    assert routes[0].configured is True


def test_router_circuit_breaker_skips_recent_timeout(monkeypatch):
    clear_route_cooldowns()
    monkeypatch.setenv("PIPI_LLM_ROUTE_COOLDOWN_SECONDS", "60")
    router = RouterLLMClient(
        "fast",
        [
            RouteSpec("slow", True, "", lambda: TimeoutClient()),
            RouteSpec("good", True, "", lambda: GoodClient()),
        ],
    )

    data, meta = router.chat_json("ping")
    data2, meta2 = router.chat_json("ping again")

    assert data == {"ok": True}
    assert data2 == {"ok": True}
    assert any("slow:" in item and "cooldown" in item for item in meta2.get("route_skipped", []))
    clear_route_cooldowns()


def test_router_circuit_breaker_skips_recent_auth_failure(monkeypatch):
    clear_route_cooldowns()
    monkeypatch.setenv("PIPI_LLM_ROUTE_COOLDOWN_SECONDS", "60")
    router = RouterLLMClient(
        "primary",
        [
            RouteSpec("claude_cli", True, "", lambda: AuthBrokenClient()),
            RouteSpec("good", True, "", lambda: GoodClient()),
        ],
    )

    router.chat_json("ping")
    _, meta = router.chat_json("ping again")

    assert any("claude_cli:" in item and "cooldown" in item for item in meta.get("route_skipped", []))
    clear_route_cooldowns()


def test_codex_cli_client_reads_output_last_message(monkeypatch):
    monkeypatch.delenv("PIPI_CODEX_REASONING_EFFORT", raising=False)
    monkeypatch.delenv("PIPI_CODEX_CLI_REASONING_EFFORT", raising=False)
    calls = {}

    def fake_run(cmd, input, capture_output, text, timeout):
        out_path = cmd[cmd.index("-o") + 1]
        calls["cmd"] = cmd
        calls["input"] = input
        calls["timeout"] = timeout
        from pathlib import Path
        from types import SimpleNamespace

        Path(out_path).write_text('{"ok": true}', encoding="utf-8")
        return SimpleNamespace(returncode=0, stdout="tokens used\n123\n", stderr="")

    monkeypatch.setattr(codex_cli.subprocess, "run", fake_run)
    client = CodexCLIClient(model="gpt-5.5", bin_path="/bin/echo", timeout=9)

    data, meta = client.chat_json("ping", system="只返回 JSON")

    assert data == {"ok": True}
    assert meta["provider"] == "codex_cli"
    assert meta["total_tokens"] == 123
    assert meta["reasoning_effort"] == "none"
    assert meta["ignore_user_config"] is True
    assert meta["disabled_features"] == DEFAULT_DISABLED_FEATURES
    assert meta["prompt_chars"] > 0
    assert "-m" in calls["cmd"] and "gpt-5.5" in calls["cmd"]
    assert "--ignore-user-config" in calls["cmd"]
    assert "--ignore-rules" in calls["cmd"]
    for feature in DEFAULT_DISABLED_FEATURES:
        index = calls["cmd"].index(feature)
        assert calls["cmd"][index - 1] == "--disable"
    assert "model_reasoning_effort=none" in calls["cmd"]
    assert "SYSTEM INSTRUCTIONS" in calls["input"]
    assert calls["timeout"] == 9


def test_codex_cli_can_keep_agent_features(monkeypatch):
    monkeypatch.setenv("PIPI_CODEX_DISABLE_AGENT_FEATURES", "0")
    monkeypatch.delenv("PIPI_CODEX_REASONING_EFFORT", raising=False)
    calls = {}

    def fake_run(cmd, input, capture_output, text, timeout):
        out_path = cmd[cmd.index("-o") + 1]
        calls["cmd"] = cmd
        from pathlib import Path
        from types import SimpleNamespace

        Path(out_path).write_text("OK", encoding="utf-8")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(codex_cli.subprocess, "run", fake_run)
    client = CodexCLIClient(model="gpt-5.5", bin_path="/bin/echo", timeout=9)

    _, meta = client.chat("ping")

    assert meta["disabled_features"] == []
    assert "--disable" not in calls["cmd"]


def test_normalize_llm_json_unwraps_json_encoded_string():
    data = normalize_llm_json('"[{\\"item_id\\": \\"itm_1\\", \\"score\\": {\\"total\\": 0.8}}]"')

    assert isinstance(data, list)
    assert data[0]["item_id"] == "itm_1"


def test_normalize_llm_json_unwraps_markdown_json_string():
    data = normalize_llm_json('```json\n{"ok": true}\n```')

    assert data == {"ok": True}


def test_trend_coerces_wrapped_scores():
    data = _coerce_scored_items({"scores": ['{"item_id": "itm_1", "score": {"total": 0.8}}']})

    assert data == [{"item_id": "itm_1", "score": {"total": 0.8}}]


def test_trend_coerces_item_id_keyed_scores():
    data = _coerce_scored_items({"itm_1": {"score": {"total": 0.8}, "angle": "角度"}})

    assert data == [{"score": {"total": 0.8}, "angle": "角度", "item_id": "itm_1"}]
