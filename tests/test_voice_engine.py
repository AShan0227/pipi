from agents import script_editor
from core.state import PipiState, Script, Segment, Speaker
from expression.voice import engine


def test_voice_pipeline_can_force_single_voice_in_duo_mode(monkeypatch):
    calls = {"single": 0, "duo": 0}

    def fake_single(text, out_path, state=None, segment=None, **kwargs):
        calls["single"] += 1
        assert segment.speaker == Speaker.NARRATOR
        assert kwargs.get("preprocessed") is True
        return 1.25

    def fake_duo(*args, **kwargs):
        calls["duo"] += 1
        raise AssertionError("duo voice should not be used when force_single_voice is enabled")

    monkeypatch.setattr(engine, "synth_single", fake_single)
    monkeypatch.setattr(engine, "synth_duo", fake_duo)

    state = PipiState(
        dialogue_mode="duo",
        config={"data_dir": "/tmp/pipi-test", "expression": {"voices": {"force_single_voice": True}}},
        final_script=Script(
            topic_id="topic",
            title="测试",
            hook="测试",
            segments=[
                Segment(order=1, purpose="hook", text="第一句", speaker=Speaker.OLD_P),
                Segment(order=2, purpose="evidence", text="第二句", speaker=Speaker.XIAO_PI),
            ],
            outro="",
        ),
    )

    updated = engine.voice_pipeline(state)

    assert calls == {"single": 2, "duo": 0}
    assert {clip.speaker for clip in updated.voice_clips} == {Speaker.NARRATOR}
    assert updated.decisions[-1].chosen["engine"] == "single_forced"
    assert all(clip.tts_text for clip in updated.voice_clips)
    assert all(clip.display_text for clip in updated.voice_clips)


def test_voice_pipeline_records_tts_display_contract(monkeypatch, tmp_path):
    captured = {}

    def fake_single(text, out_path, state=None, segment=None, **kwargs):
        captured["text"] = text
        return 1.0

    monkeypatch.setattr(engine, "synth_single", fake_single)
    state = PipiState(
        config={"data_dir": str(tmp_path), "expression": {"voices": {"force_single_voice": True}}},
        final_script=Script(
            topic_id="topic",
            title="英文测试",
            hook="测试",
            segments=[Segment(order=1, purpose="evidence", text="OpenAI SDK 正在变成入口")],
            outro="",
        ),
    )

    updated = engine.voice_pipeline(state)
    clip = updated.voice_clips[0]

    assert clip.display_text == "OpenAI SDK 正在变成入口"
    assert clip.tts_text == captured["text"]
    assert clip.subtitle_text
    assert "SDK" in clip.subtitle_text
    assert "S D K" in clip.tts_text
    assert clip.tts_language in {"mixed", "zh"}


def test_voice_pipeline_marks_english_dominant_segments(monkeypatch, tmp_path):
    def fake_single(text, out_path, state=None, segment=None, **kwargs):
        return 1.0

    monkeypatch.setattr(engine, "synth_single", fake_single)
    state = PipiState(
        config={
            "data_dir": str(tmp_path),
            "expression": {
                "voices": {
                    "force_single_voice": True,
                    "en": {"voice": "en-US-GuyNeural"},
                }
            },
        },
        final_script=Script(
            topic_id="topic",
            title="English",
            hook="test",
            segments=[Segment(order=1, purpose="evidence", text="OpenAI launches a new developer SDK for enterprise teams")],
            outro="",
        ),
    )

    updated = engine.voice_pipeline(state)
    clip = updated.voice_clips[0]

    assert clip.tts_language == "en"
    assert clip.tts_voice == "en-US-GuyNeural"


def test_voice_pipeline_does_not_localize_google_for_english_voice(monkeypatch, tmp_path):
    captured = {}

    def fake_single(text, out_path, state=None, segment=None, **kwargs):
        captured["text"] = text
        return 1.0

    monkeypatch.setattr(engine, "synth_single", fake_single)
    state = PipiState(
        config={
            "data_dir": str(tmp_path),
            "expression": {
                "voices": {
                    "force_single_voice": True,
                    "en": {"voice": "en-US-GuyNeural"},
                }
            },
        },
        final_script=Script(
            topic_id="topic",
            title="English",
            hook="Google DeepMind asks a safety question",
            segments=[Segment(order=1, purpose="evidence", text="Google DeepMind asks a safety question")],
            outro="",
        ),
    )

    updated = engine.voice_pipeline(state)
    clip = updated.voice_clips[0]

    assert clip.tts_language == "en"
    assert "Google DeepMind" in clip.tts_text
    assert "谷歌" not in clip.tts_text
    assert captured["text"] == clip.tts_text


def test_voice_pipeline_english_run_forces_english_tts_preprocess(monkeypatch, tmp_path):
    captured = []

    def fake_single(text, out_path, state=None, segment=None, **kwargs):
        captured.append(text)
        return 1.0

    monkeypatch.setattr(engine, "synth_single", fake_single)
    state = PipiState(
        content_language="en",
        config={
            "data_dir": str(tmp_path),
            "expression": {
                "voices": {
                    "force_single_voice": True,
                    "en": {"voice": "en-US-GuyNeural"},
                }
            },
        },
        final_script=Script(
            topic_id="topic",
            title="English",
            hook="Google and Microsoft report 50B tokens and 80.9% accuracy",
            segments=[
                Segment(
                    order=1,
                    purpose="hook",
                    text="Google and Microsoft report 50B tokens and 80.9% accuracy",
                ),
                Segment(
                    order=2,
                    purpose="evidence",
                    text="Google and Microsoft report 50B tokens and 80.9% accuracy",
                )
            ],
            outro="",
        ),
    )

    updated = engine.voice_pipeline(state)
    clip = updated.voice_clips[-1]

    assert clip.tts_language == "en"
    assert clip.tts_voice == "en-US-GuyNeural"
    assert "Google" in clip.tts_text
    assert "Microsoft" in clip.tts_text
    assert "50 billion" in clip.tts_text
    assert "80.9 percent" in clip.tts_text
    assert "谷歌" not in clip.tts_text
    assert "微软" not in clip.tts_text
    assert "百分之" not in clip.tts_text
    assert captured[-1] == clip.tts_text


def test_script_editor_source_leadin_cleanup_is_import_safe():
    assert "先看真实来源" not in script_editor._clean_text("先看真实来源：Claude Code on your Phone")
