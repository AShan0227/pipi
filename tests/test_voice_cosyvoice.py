from pathlib import Path

import pytest

from core.state import Segment
from expression.voice import cosyvoice, single


class FakeState:
    def __init__(self, *, no_fallback: bool = False):
        self.config = {
            "pipeline": {"no_fallback_mode": no_fallback},
            "expression": {
                "voices": {"single": {"voice": "zh-CN-YunjianNeural", "rate": "+10%", "pitch": "+0Hz"}},
                "tts": {
                    "engine": "auto",
                    "fallback_to_edge": True,
                    "cosyvoice": {
                        "enabled": True,
                        "base_url": "http://127.0.0.1:50000",
                        "cooldown_seconds": 0,
                    },
                },
            },
        }
        self.errors = []

    def add_error(self, **kwargs):
        self.errors.append(kwargs)


def test_single_prefers_cosyvoice_when_enabled(monkeypatch, tmp_path: Path):
    state = FakeState()
    segment = Segment(order=1, purpose="hook", text="开头", intensity=0.9)
    calls = []

    def fake_cosy(text, out_path, state_arg, *, speaker, segment):
        calls.append((text, out_path, speaker.value, segment.purpose))
        return 1.25

    monkeypatch.setattr(cosyvoice, "synth_cosyvoice", fake_cosy)
    monkeypatch.setattr(single, "_edge_synth", lambda *args, **kwargs: pytest.fail("edge should not run"))

    duration = single.synth_single("先看ClaudeOpus4.7", str(tmp_path / "voice.wav"), state, segment=segment)

    assert duration == 1.25
    assert calls
    assert "Claude Opus 4.7" in calls[0][0]
    assert calls[0][3] == "hook"


def test_single_falls_back_to_edge_when_cosyvoice_unavailable(monkeypatch, tmp_path: Path):
    state = FakeState()
    segment = Segment(order=1, purpose="evidence", text="证据", intensity=0.5)

    def fake_cosy(*args, **kwargs):
        raise cosyvoice.CosyVoiceUnavailable("server down")

    monkeypatch.setattr(cosyvoice, "synth_cosyvoice", fake_cosy)
    monkeypatch.setattr(single, "_edge_synth", lambda *args, **kwargs: 2.5)

    duration = single.synth_single("证据来了", str(tmp_path / "voice.wav"), state, segment=segment)

    assert duration == 2.5
    assert state.errors
    assert "CosyVoice" in state.errors[0]["message"]


def test_single_falls_back_to_local_say_when_edge_unavailable(monkeypatch, tmp_path: Path):
    state = FakeState()
    state.config["expression"]["tts"]["engine"] = "edge"
    state.config["expression"]["tts"]["cosyvoice"]["enabled"] = False
    state.config["expression"]["tts"]["local_fallback"] = {"enabled": True, "command": "say"}
    segment = Segment(order=1, purpose="hook", text="开头", intensity=0.9)

    def fail_edge(*args, **kwargs):
        raise RuntimeError("edge offline")

    calls = []
    monkeypatch.setattr(single, "_edge_synth", fail_edge)
    monkeypatch.setattr(single.shutil, "which", lambda cmd: f"/usr/bin/{cmd}")
    monkeypatch.setattr(single, "_macos_say_synth", lambda *args, **kwargs: calls.append(args) or 1.8)

    duration = single.synth_single("开头", str(tmp_path / "voice.wav"), state, segment=segment)

    assert duration == 1.8
    assert calls
    assert state.errors
    assert "macOS say" in state.errors[-1]["message"]


def test_single_can_force_local_say_engine(monkeypatch, tmp_path: Path):
    state = FakeState()
    state.config["expression"]["tts"]["engine"] = "local_say"
    state.config["expression"]["tts"]["cosyvoice"]["enabled"] = False
    state.config["expression"]["tts"]["local_fallback"] = {"enabled": True, "command": "say"}
    segment = Segment(order=1, purpose="hook", text="开头", intensity=0.9)

    monkeypatch.setattr(single.shutil, "which", lambda cmd: f"/usr/bin/{cmd}")
    monkeypatch.setattr(single, "_edge_synth", lambda *args, **kwargs: pytest.fail("edge should not run"))
    monkeypatch.setattr(single, "_macos_say_synth", lambda *args, **kwargs: 1.6)

    duration = single.synth_single("开头", str(tmp_path / "voice.wav"), state, segment=segment)

    assert duration == 1.6


def test_no_fallback_mode_exposes_cosyvoice_failure(monkeypatch, tmp_path: Path):
    state = FakeState(no_fallback=True)
    segment = Segment(order=1, purpose="hook", text="开头", intensity=0.9)

    def fake_cosy(*args, **kwargs):
        raise cosyvoice.CosyVoiceUnavailable("server down")

    monkeypatch.setattr(cosyvoice, "synth_cosyvoice", fake_cosy)
    monkeypatch.setattr(single, "_edge_synth", lambda *args, **kwargs: pytest.fail("edge should not run"))

    with pytest.raises(cosyvoice.CosyVoiceUnavailable):
        single.synth_single("开头", str(tmp_path / "voice.wav"), state, segment=segment)


def test_cosyvoice_instruction_uses_segment_purpose():
    state = FakeState()
    cfg = cosyvoice.cosyvoice_config(state)
    segment = Segment(order=1, purpose="counter", text="反转", intensity=0.4)

    instruction = cosyvoice._instruction_for(cfg, segment)

    assert "放慢" in instruction or "提醒" in instruction
