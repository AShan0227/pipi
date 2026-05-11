from cli import _configure_run_timeouts


def test_formal_run_uses_long_llm_timeout(monkeypatch):
    for key in [
        "PIPI_OPENAI_TIMEOUT_SECONDS",
        "PIPI_AUDIENCE_TIMEOUT_SECONDS",
        "PIPI_OPENAI_MAX_ATTEMPTS",
    ]:
        monkeypatch.delenv(key, raising=False)

    profile = _configure_run_timeouts(quick=False, llm_timeout=None)

    assert profile["profile"] == "formal"
    assert profile["llm_timeout"] == "60"
    assert profile["audience_timeout"] == "45"


def test_quick_run_uses_short_llm_timeout(monkeypatch):
    monkeypatch.delenv("PIPI_OPENAI_TIMEOUT_SECONDS", raising=False)
    monkeypatch.delenv("PIPI_AUDIENCE_TIMEOUT_SECONDS", raising=False)

    profile = _configure_run_timeouts(quick=True, llm_timeout=None)

    assert profile["profile"] == "quick"
    assert profile["llm_timeout"] == "8"
    assert profile["audience_timeout"] == "20"


def test_custom_llm_timeout_overrides_profile(monkeypatch):
    monkeypatch.delenv("PIPI_OPENAI_TIMEOUT_SECONDS", raising=False)

    profile = _configure_run_timeouts(quick=False, llm_timeout=47)

    assert profile["profile"] == "custom"
    assert profile["llm_timeout"] == "47"
