import subprocess

from audio import mixer
from core.state import PipiState, Shot
from rendering import timeline
from rendering.montage import montage_video_filter, should_polish_shot


def test_montage_polishes_real_material_but_not_cards():
    state = PipiState(config={"output": {"montage": {"enabled": True}, "motion_effects": {"enabled": True}}})
    real = Shot(segment_id="seg", order=1, duration=2.0, visual_engine="broll")
    card = Shot(segment_id="seg", order=2, duration=2.0, visual_engine="html_anim")

    assert should_polish_shot(real, state)
    assert not should_polish_shot(card, state)


def test_montage_filter_adds_non_text_cut_markers():
    state = PipiState(
        config={
            "output": {
                "montage": {
                    "enabled": True,
                    "accent_color": "0x6EE7D8",
                    "warm_color": "0xFFD60A",
                },
                "motion_effects": {"enabled": True},
            }
        }
    )
    shot = Shot(segment_id="seg", order=1, duration=3.0, visual_engine="clip_search")

    vf = montage_video_filter("fps=30,setsar=1", shot=shot, state=state, duration=3.0)

    assert "drawbox" in vf
    assert "eq=contrast" not in vf
    assert "scale=w='trunc(1080" not in vf
    assert "crop=1080:1920" not in vf
    assert "rotate=" not in vf
    assert "sin(2*PI*t" not in vf
    assert "drawtext" not in vf
    assert "between(t,0,0.140)" not in vf


def test_adjust_clip_applies_montage_without_changing_duration(tmp_path, monkeypatch):
    in_path = tmp_path / "in.mp4"
    out_path = tmp_path / "out.mp4"
    in_path.write_bytes(b"video")
    seen = {}

    def fake_run(cmd, *args, **kwargs):
        seen["cmd"] = cmd
        out_path.write_bytes(b"mp4")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(timeline.subprocess, "run", fake_run)
    state = PipiState(config={"output": {"montage": {"enabled": True}, "motion_effects": {"enabled": True}}})
    shot = Shot(segment_id="seg", order=1, duration=2.0, visual_engine="screenshot")

    timeline._adjust_clip(
        str(in_path),
        2.0,
        str(out_path),
        fps=30,
        width=1080,
        height=1920,
        shot=shot,
        state=state,
    )

    cmd = seen["cmd"]
    assert cmd[cmd.index("-t") + 1] == "2.000"
    vf = cmd[cmd.index("-vf") + 1]
    assert "drawbox" in vf
    assert out_path.exists()


def test_adjust_clip_keeps_filters_plain_when_montage_disabled(tmp_path, monkeypatch):
    in_path = tmp_path / "in.mp4"
    out_path = tmp_path / "out.mp4"
    in_path.write_bytes(b"video")
    seen = {}

    def fake_run(cmd, *args, **kwargs):
        seen["cmd"] = cmd
        out_path.write_bytes(b"mp4")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(timeline.subprocess, "run", fake_run)
    state = PipiState(config={"output": {"montage": {"enabled": False}, "motion_effects": {"enabled": False}}})
    shot = Shot(segment_id="seg", order=1, duration=2.0, visual_engine="screenshot")

    timeline._adjust_clip(
        str(in_path),
        2.0,
        str(out_path),
        fps=30,
        width=1080,
        height=1920,
        shot=shot,
        state=state,
    )

    vf = seen["cmd"][seen["cmd"].index("-vf") + 1]
    assert "drawbox" not in vf
    assert "rotate=" not in vf
    assert "fade=" not in vf


def test_adjust_clip_consumes_transition_metadata_with_fade_handles(tmp_path, monkeypatch):
    in_path = tmp_path / "in.mp4"
    out_path = tmp_path / "out.mp4"
    in_path.write_bytes(b"video")
    seen = {}

    def fake_run(cmd, *args, **kwargs):
        seen["cmd"] = cmd
        out_path.write_bytes(b"mp4")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(timeline.subprocess, "run", fake_run)
    state = PipiState(
        config={
            "output": {
                "montage": {"enabled": False},
                "timeline_transitions": {"enabled": True, "duration_seconds": 0.12},
            }
        }
    )
    shot = Shot(
        segment_id="seg",
        order=1,
        duration=2.0,
        visual_engine="screenshot",
        transition_in="fade",
        transition_out="fade",
    )

    timeline._adjust_clip(
        str(in_path),
        2.0,
        str(out_path),
        fps=30,
        width=1080,
        height=1920,
        shot=shot,
        state=state,
    )

    vf = seen["cmd"][seen["cmd"].index("-vf") + 1]
    assert "fade=t=in" in vf
    assert "fade=t=out" in vf


def test_source_audio_adjust_applies_per_shot_ducking(tmp_path, monkeypatch):
    src = tmp_path / "source.m4a"
    out_path = tmp_path / "leveled.m4a"
    src.write_bytes(b"audio")
    seen = {}

    def fake_run(cmd, *args, **kwargs):
        seen["cmd"] = cmd
        out_path.write_bytes(b"leveled")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(timeline.subprocess, "run", fake_run)

    timeline._adjust_audio_clip(str(src), 2.5, str(out_path), db_below_voice=18)

    af = seen["cmd"][seen["cmd"].index("-af") + 1]
    assert "volume=-18.00dB" in af
    assert "afade=t=in" in af
    assert "afade=t=out" in af
    assert out_path.exists()


def test_source_audio_adjust_uses_policy_specific_fades(tmp_path, monkeypatch):
    src = tmp_path / "source.m4a"
    out_path = tmp_path / "leveled.m4a"
    src.write_bytes(b"audio")
    seen = {}

    def fake_run(cmd, *args, **kwargs):
        seen["cmd"] = cmd
        out_path.write_bytes(b"leveled")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(timeline.subprocess, "run", fake_run)

    timeline._adjust_audio_clip(str(src), 2.0, str(out_path), db_below_voice=12, policy="nat_pop")

    af = seen["cmd"][seen["cmd"].index("-af") + 1]
    assert "afade=t=in:d=0.060" in af
    assert "volume=-12.00dB" in af


def test_mix_voice_and_bgm_uses_sidechain_ducking(tmp_path, monkeypatch):
    voice = tmp_path / "voice.wav"
    bgm = tmp_path / "bgm.mp3"
    out_path = tmp_path / "mix.m4a"
    voice.write_bytes(b"voice")
    bgm.write_bytes(b"bgm")
    seen = {}

    def fake_run(cmd, *args, **kwargs):
        seen["cmd"] = cmd
        out_path.write_bytes(b"mix")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(mixer.subprocess, "run", fake_run)

    mixer.mix_voice_and_bgm(str(voice), str(bgm), str(out_path), 3.0, dynamic_ducking=True)

    filter_complex = seen["cmd"][seen["cmd"].index("-filter_complex") + 1]
    assert "sidechaincompress" in filter_complex
    assert "asplit=2" in filter_complex
    assert out_path.exists()
