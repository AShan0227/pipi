import subprocess

from core.state import PipiState, Shot
from rendering import timeline
from rendering.montage import montage_video_filter, should_polish_shot


def test_montage_polishes_real_material_but_not_cards():
    state = PipiState(config={"output": {"montage": {"enabled": True}}})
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
                }
            }
        }
    )
    shot = Shot(segment_id="seg", order=1, duration=3.0, visual_engine="clip_search")

    vf = montage_video_filter("fps=30,setsar=1", shot=shot, state=state, duration=3.0)

    assert "drawbox" in vf
    assert "eq=contrast" in vf
    assert "drawtext" not in vf
    assert "between(t,0,0.160)" in vf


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
    state = PipiState(config={"output": {"montage": {"enabled": True}}})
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
