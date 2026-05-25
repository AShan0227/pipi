import json
import subprocess

from core.state import PipiState, Shot, Storyboard
from expression.visual import broll


def test_broll_uses_local_video_prompt_before_stock_search(tmp_path, monkeypatch):
    local_video = tmp_path / "clip.webm"
    local_video.write_bytes(b"video")
    out_path = tmp_path / "out.mp4"

    def fail_stock(*args, **kwargs):
        raise AssertionError("stock search should not run for local video prompts")

    def fake_run(cmd, *args, **kwargs):
        assert "-stream_loop" in cmd
        assert str(local_video) in cmd
        assert "-filter_complex" in cmd
        filter_arg = cmd[cmd.index("-filter_complex") + 1]
        assert "force_original_aspect_ratio=decrease" in filter_arg
        assert "overlay=(W-w)/2:(H-h)/2" in filter_arg
        out_path.write_bytes(b"mp4")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(broll, "pexels_search", fail_stock)
    monkeypatch.setattr(broll, "pixabay_search", fail_stock)
    monkeypatch.setattr(broll.subprocess, "run", fake_run)

    state = PipiState(
        config={"data_dir": str(tmp_path / "data"), "cache_dir": str(tmp_path / "cache")},
        storyboard=Storyboard(script_id="script_1", resolution=(1080, 1920), fps=30, shots=[]),
    )
    shot = Shot(
        segment_id="seg_1",
        order=1,
        duration=3,
        visual_engine="broll",
        visual_prompt=json.dumps({"kind": "open_video", "local_path": str(local_video)}),
    )

    assert broll.render(shot, str(out_path), state) == str(out_path)
    assert shot.asset_status == "ready_local_video"


def test_broll_does_not_loop_indexed_clip_past_action_bounds(tmp_path, monkeypatch):
    local_video = tmp_path / "clip.webm"
    local_video.write_bytes(b"video")
    out_path = tmp_path / "out.mp4"

    def fake_run(cmd, *args, **kwargs):
        assert "-t" in cmd
        assert cmd[cmd.index("-t") + 1] == "2.00"
        out_path.write_bytes(b"mp4")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(broll.subprocess, "run", fake_run)

    state = PipiState(
        config={},
        storyboard=Storyboard(script_id="script_1", resolution=(1080, 1920), fps=30, shots=[]),
    )
    shot = Shot(
        segment_id="seg_1",
        order=1,
        duration=6,
        visual_engine="broll",
        visual_prompt=json.dumps(
            {
                "kind": "semantic_clip",
                "local_path": str(local_video),
                "start_seconds": 10.0,
                "end_seconds": 12.0,
                "action_unit_id": "clip:10:12:au:scene_0",
                "complete_action": True,
            }
        ),
    )

    broll.render(shot, str(out_path), state)

    assert shot.asset_status == "ready_local_video"


def test_broll_uses_layout_safe_material_stage_for_pipi_frame():
    state = PipiState(
        config={
            "output": {
                "layout": {
                    "enabled": True,
                    "main_x": 46,
                    "main_height": 1060,
                }
            }
        },
        target_aspect="portrait",
    )

    fit_w, fit_h = broll._layout_safe_fit_size(state, 1080, 1920, inset=24)

    assert fit_w <= 1040
    assert 960 <= fit_h <= 1220


def test_broll_exports_source_audio_sidecar_for_local_video(tmp_path, monkeypatch):
    local_video = tmp_path / "clip.mp4"
    local_video.write_bytes(b"video")
    out_path = tmp_path / "out.mp4"

    monkeypatch.setattr(broll, "pexels_search", lambda *args, **kwargs: [])
    monkeypatch.setattr(broll, "pixabay_search", lambda *args, **kwargs: [])
    monkeypatch.setattr(broll, "_has_audio_stream", lambda path: True)

    def fake_run(cmd, *args, **kwargs):
        if "-vn" in cmd:
            broll._source_audio_sidecar_path(str(out_path)).write_bytes(b"audio")
        else:
            out_path.write_bytes(b"mp4")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(broll.subprocess, "run", fake_run)

    state = PipiState(
        config={
            "data_dir": str(tmp_path / "data"),
            "cache_dir": str(tmp_path / "cache"),
            "expression": {"source_audio": {"enabled": True, "policy": "duck", "source_db_below_voice": 20}},
        },
        storyboard=Storyboard(script_id="script_1", resolution=(1080, 1920), fps=30, shots=[]),
    )
    shot = Shot(
        segment_id="seg_1",
        order=1,
        duration=3,
        visual_engine="broll",
        visual_prompt=json.dumps({"kind": "open_video", "local_path": str(local_video), "start_seconds": 4}),
    )

    broll.render(shot, str(out_path), state)

    assert broll._source_audio_sidecar_path(str(out_path)).exists()
    payload = json.loads(shot.sfx_overlay[0])
    assert payload["kind"] == "source_audio"
    assert payload["policy"] == "duck"
    assert payload["db_below_voice"] == 20


def test_broll_source_audio_requires_explicit_enable(tmp_path, monkeypatch):
    local_video = tmp_path / "clip.mp4"
    local_video.write_bytes(b"video")
    out_path = tmp_path / "out.mp4"

    monkeypatch.setattr(broll, "_has_audio_stream", lambda path: True)
    monkeypatch.setattr(broll.subprocess, "run", lambda *args, **kwargs: subprocess.CompletedProcess(args[0], 0))

    state = PipiState(config={})
    shot = Shot(
        segment_id="seg_1",
        order=1,
        duration=3,
        visual_engine="broll",
        visual_prompt=json.dumps({"kind": "open_video", "local_path": str(local_video)}),
    )

    broll.attach_source_audio(local_video, shot, str(out_path), state, duration=3)

    assert shot.sfx_overlay == []
    assert not broll._source_audio_sidecar_path(str(out_path)).exists()


def test_broll_source_audio_policy_controls_mix_level(tmp_path, monkeypatch):
    local_video = tmp_path / "clip.mp4"
    local_video.write_bytes(b"video")
    out_path = tmp_path / "out.mp4"

    monkeypatch.setattr(broll, "_has_audio_stream", lambda path: True)

    def fake_run(cmd, *args, **kwargs):
        broll._source_audio_sidecar_path(str(out_path)).write_bytes(b"audio")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(broll.subprocess, "run", fake_run)

    state = PipiState(
        config={
            "expression": {
                "source_audio": {
                    "enabled": True,
                    "source_db_below_voice": 22,
                    "nat_pop_db_below_voice": 13,
                }
            }
        }
    )
    shot = Shot(
        segment_id="seg_1",
        order=1,
        duration=3,
        visual_engine="broll",
        visual_prompt=json.dumps(
            {
                "kind": "open_video",
                "local_path": str(local_video),
                "material_role": "opening_hook",
                "source_audio_policy": "nat_pop",
                "action_unit_id": "au_1",
            }
        ),
    )

    broll.attach_source_audio(local_video, shot, str(out_path), state, duration=3)

    payload = json.loads(shot.sfx_overlay[0])
    assert payload["policy"] == "nat_pop"
    assert payload["db_below_voice"] == 13
    assert payload["material_role"] == "opening_hook"
    assert payload["action_unit_id"] == "au_1"


def test_broll_cover_mode_still_preserves_full_material_inside_shell(tmp_path, monkeypatch):
    local_video = tmp_path / "square.webm"
    local_video.write_bytes(b"video")

    monkeypatch.setattr(broll, "_video_aspect_ratio", lambda path: 1.0)
    state = PipiState(config={"expression": {"local_broll_fit_mode": "adaptive"}})

    assert broll._local_broll_fit_mode(local_video, state) == "cover"

    filter_arg = broll._preserve_material_filter(1080, 1920, 30, fit_w=980, fit_h=1040, fit_mode="cover")
    assert "force_original_aspect_ratio=decrease" in filter_arg
    assert "crop=980:1040" not in filter_arg
    assert "boxblur" not in filter_arg
