from rendering import subtitle_aligners
from rendering.subtitle_aligners import align_word_timestamps


def test_alignment_backend_falls_back_to_faster_whisper(monkeypatch):
    def fail_stable(*args, **kwargs):
        raise ImportError("stable-ts missing")

    def ok_faster(*args, **kwargs):
        return [{"word": "OpenAI", "start": 0.1, "end": 0.4}]

    monkeypatch.setattr(subtitle_aligners, "stable_ts_words", fail_stable)
    monkeypatch.setattr(subtitle_aligners, "faster_whisper_words", ok_faster)

    result = align_word_timestamps(
        "/tmp/a.wav",
        backend="stable_ts",
        fallback_backend="faster_whisper",
        language="zh",
        timeout_seconds=2,
        model_name="small",
        device="cpu",
        compute_type="int8",
    )

    assert result.backend == "faster_whisper"
    assert result.words == [{"word": "OpenAI", "start": 0.1, "end": 0.4}]
    assert result.attempts[0]["backend"] == "stable_ts"
    assert result.attempts[0]["ok"] is False


def test_alignment_auto_prefers_refine_backend(monkeypatch):
    calls = []

    def ok_stable(*args, **kwargs):
        calls.append("stable")
        return [{"word": "Claude", "start": 0.0, "end": 0.3}]

    def fail_if_called(*args, **kwargs):
        raise AssertionError("fallback should not run after stable-ts succeeds")

    monkeypatch.setattr(subtitle_aligners, "stable_ts_words", ok_stable)
    monkeypatch.setattr(subtitle_aligners, "whisperx_words", fail_if_called)
    monkeypatch.setattr(subtitle_aligners, "faster_whisper_words", fail_if_called)

    result = align_word_timestamps(
        "/tmp/a.wav",
        backend="auto",
        fallback_backend="faster_whisper",
        language="zh",
        timeout_seconds=2,
        model_name="small",
        device="cpu",
        compute_type="int8",
    )

    assert calls == ["stable"]
    assert result.backend == "stable_ts"
    assert result.words[0]["word"] == "Claude"


def test_alignment_funasr_backend_is_available_through_common_contract(monkeypatch):
    calls = []

    def ok_funasr(*args, **kwargs):
        calls.append(kwargs.get("options"))
        return [{"word": "字幕断句", "start": 0.1, "end": 0.8}]

    monkeypatch.setattr(subtitle_aligners, "funasr_words", ok_funasr)

    result = align_word_timestamps(
        "/tmp/a.wav",
        backend="funasr",
        fallback_backend="none",
        language="zh",
        timeout_seconds=2,
        funasr_options={"model": "paraformer-zh"},
    )

    assert result.backend == "funasr"
    assert result.words == [{"word": "字幕断句", "start": 0.1, "end": 0.8}]
    assert calls == [{"model": "paraformer-zh"}]


def test_alignment_unknown_backend_returns_empty_attempt():
    result = align_word_timestamps(
        "/tmp/a.wav",
        backend="not_real",
        fallback_backend="none",
        timeout_seconds=1,
    )

    assert result.words == []
    assert result.backend == ""
    assert result.attempts == [{"backend": "not_real", "ok": False, "error": "unknown backend"}]


def test_local_whisper_resolution_falls_back_to_cached_tiny(monkeypatch, tmp_path):
    tiny_snapshot = (
        tmp_path
        / "hub"
        / "models--Systran--faster-whisper-tiny"
        / "snapshots"
        / "abc"
    )
    tiny_snapshot.mkdir(parents=True)
    (tiny_snapshot / "model.bin").write_text("ok", encoding="utf-8")
    monkeypatch.setenv("HF_HOME", str(tmp_path))
    monkeypatch.setenv("PIPI_WHISPER_LOCAL_ONLY", "1")
    monkeypatch.setenv("PIPI_WHISPER_MODEL_FALLBACKS", "base,tiny")

    resolved = subtitle_aligners._resolve_local_faster_model("small")

    assert resolved == str(tiny_snapshot)
