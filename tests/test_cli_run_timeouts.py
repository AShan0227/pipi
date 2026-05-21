from cli import _configure_run_timeouts


def test_formal_run_uses_long_llm_timeout(monkeypatch):
    for key in [
        "PIPI_OPENAI_TIMEOUT_SECONDS",
        "PIPI_AUDIENCE_TIMEOUT_SECONDS",
        "PIPI_OPENAI_MAX_ATTEMPTS",
        "PIPI_FORMAL_CODEX_CLI_TIMEOUT_SECONDS",
        "PIPI_MIN_CODEX_CLI_TIMEOUT_SECONDS",
        "PIPI_CODEX_REASONING_EFFORT",
        "PIPI_FORMAL_CODEX_REASONING_EFFORT",
        "PIPI_CUSTOM_CODEX_REASONING_EFFORT",
    ]:
        monkeypatch.delenv(key, raising=False)

    profile = _configure_run_timeouts(quick=False, llm_timeout=None)

    assert profile["profile"] == "formal"
    assert profile["llm_timeout"] == "60"
    assert profile["codex_cli_timeout"] == "300"
    assert profile["codex_reasoning"] == "medium"
    assert profile["audience_timeout"] == "45"


def test_quick_run_uses_short_llm_timeout(monkeypatch):
    monkeypatch.delenv("PIPI_OPENAI_TIMEOUT_SECONDS", raising=False)
    monkeypatch.delenv("PIPI_AUDIENCE_TIMEOUT_SECONDS", raising=False)
    monkeypatch.delenv("PIPI_QUICK_CODEX_CLI_TIMEOUT_SECONDS", raising=False)
    monkeypatch.delenv("PIPI_CODEX_REASONING_EFFORT", raising=False)
    monkeypatch.delenv("PIPI_QUICK_CODEX_REASONING_EFFORT", raising=False)

    profile = _configure_run_timeouts(quick=True, llm_timeout=None)

    assert profile["profile"] == "quick"
    assert profile["llm_timeout"] == "8"
    assert profile["codex_cli_timeout"] == "8"
    assert profile["codex_reasoning"] == "none"
    assert profile["audience_timeout"] == "20"


def test_custom_llm_timeout_overrides_profile(monkeypatch):
    monkeypatch.delenv("PIPI_OPENAI_TIMEOUT_SECONDS", raising=False)
    monkeypatch.delenv("PIPI_MIN_CODEX_CLI_TIMEOUT_SECONDS", raising=False)
    monkeypatch.delenv("PIPI_CODEX_REASONING_EFFORT", raising=False)
    monkeypatch.delenv("PIPI_CUSTOM_CODEX_REASONING_EFFORT", raising=False)

    profile = _configure_run_timeouts(quick=False, llm_timeout=47)

    assert profile["profile"] == "custom"
    assert profile["llm_timeout"] == "47"
    assert profile["codex_cli_timeout"] == "180"
    assert profile["codex_reasoning"] == "medium"


def test_custom_codex_timeout_floor_can_be_overridden(monkeypatch):
    monkeypatch.setenv("PIPI_MIN_CODEX_CLI_TIMEOUT_SECONDS", "30")
    monkeypatch.delenv("PIPI_CODEX_REASONING_EFFORT", raising=False)

    profile = _configure_run_timeouts(quick=False, llm_timeout=47)

    assert profile["profile"] == "custom"
    assert profile["llm_timeout"] == "47"
    assert profile["codex_cli_timeout"] == "47"


def test_codex_reasoning_env_wins(monkeypatch):
    monkeypatch.setenv("PIPI_CODEX_REASONING_EFFORT", "high")

    profile = _configure_run_timeouts(quick=False, llm_timeout=None)

    assert profile["codex_reasoning"] == "high"
