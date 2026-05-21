import sys
from pathlib import Path

from core.state import PipiState, Shot, Storyboard
from core.visual_spec import dump_motion_spec, parse_motion_spec, parse_visual_spec
from expression.visual import motion_spec


def _state(tmp_path, *, motion_renderer=None):
    return PipiState(
        config={
            "cache_dir": str(tmp_path / "cache"),
            "data_dir": str(tmp_path / "data"),
            "output": {"motion_renderer": motion_renderer or {}},
        },
        storyboard=Storyboard(script_id="script_1", resolution=(320, 568), fps=12, shots=[]),
    )


def test_motion_spec_engine_falls_back_when_node_command_is_missing(tmp_path, monkeypatch):
    def fake_html_anim_render(shot, out_path, state):
        assert parse_visual_spec(shot.visual_prompt) is not None
        Path(out_path).write_bytes(b"fake mp4")
        shot.asset_status = "ready_html_anim"
        return out_path

    monkeypatch.setattr(motion_spec.html_anim, "render", fake_html_anim_render)
    state = _state(
        tmp_path,
        motion_renderer={"enabled": True, "command": "__missing_pipi_motion_renderer__"},
    )
    shot = Shot(
        segment_id="seg_1",
        order=1,
        duration=0.5,
        visual_engine="motion_spec",
        visual_prompt=dump_motion_spec(
            "asset_focus",
            preset="evidence_focus",
            source_asset={"kind": "web_screenshot", "title": "来源截图"},
            callouts=[{"label": "关键数字", "style": "corner"}],
        ),
    )

    out_path = tmp_path / "shot.mp4"
    result = motion_spec.render(shot, str(out_path), state)

    assert result == str(out_path)
    assert shot.asset_status == "ready_motion_spec_fallback_html_anim"
    assert out_path.exists()
    assert any(dec.decision_type == "node_renderer_skipped" for dec in state.decisions)


def test_motion_spec_calls_configured_renderer_when_command_exists_then_falls_back(tmp_path, monkeypatch):
    called = {}

    def fake_run(cmd, **kwargs):
        called["cmd"] = cmd

        class Proc:
            returncode = 1
            stderr = "renderer not wired"

        return Proc()

    def fake_html_anim_render(shot, out_path, state):
        Path(out_path).write_bytes(b"fake mp4")
        shot.asset_status = "ready_html_anim"
        return out_path

    monkeypatch.setattr(motion_spec.subprocess, "run", fake_run)
    monkeypatch.setattr(motion_spec.html_anim, "render", fake_html_anim_render)
    state = _state(tmp_path, motion_renderer={"enabled": True, "command": sys.executable, "entry": ""})
    shot = Shot(
        segment_id="seg_1",
        order=1,
        duration=0.5,
        visual_engine="motion_spec",
        visual_prompt=dump_motion_spec("transition_bridge", preset="bridge_pulse"),
    )
    out_path = tmp_path / "shot.mp4"

    motion_spec.render(shot, str(out_path), state)

    assert called["cmd"][0] == sys.executable
    assert "--spec" in called["cmd"]
    assert shot.asset_status == "ready_motion_spec_fallback_html_anim"
    assert any("falling back locally" in err.message for err in state.errors)


def test_motion_layer_applies_node_renderer_to_existing_material(tmp_path, monkeypatch):
    called = {}

    def fake_run(cmd, **kwargs):
        called["cmd"] = cmd
        out_path = Path(cmd[cmd.index("--out") + 1])
        out_path.write_bytes(b"motion mp4")

        class Proc:
            returncode = 0
            stderr = ""

        return Proc()

    monkeypatch.setattr(motion_spec.subprocess, "run", fake_run)
    source = tmp_path / "source.mp4"
    source.write_bytes(b"source")
    state = _state(
        tmp_path,
        motion_renderer={
            "enabled": True,
            "command": sys.executable,
            "entry": "",
            "provider": "native",
            "apply_to_existing_material": True,
        },
    )
    shot = Shot(
        shot_id="shot_1",
        segment_id="seg_1",
        order=1,
        duration=0.5,
        visual_engine="broll",
        asset_path=str(source),
        asset_status="ready_local_video",
        motion_spec=parse_motion_spec(
            dump_motion_spec(
                "asset_focus",
                preset="slow_push",
                source_asset={"kind": "open_video", "title": "demo"},
            )
        ).model_dump(mode="json"),
    )

    applied = motion_spec.render_motion_layer(shot, state)

    assert applied is True
    assert shot.asset_status == "ready_motion_layer"
    assert shot.asset_path.endswith(".motion.mp4")
    assert "--provider" in called["cmd"]
    assert any(dec.decision_type == "motion_layer_applied" for dec in state.decisions)


def test_motion_spec_forwards_remotion_provider_to_node_renderer(tmp_path, monkeypatch):
    called = {}

    def fake_run(cmd, **kwargs):
        called["cmd"] = cmd
        out_path = Path(cmd[cmd.index("--out") + 1])
        out_path.write_bytes(b"remotion mp4")

        class Proc:
            returncode = 0
            stderr = ""

        return Proc()

    monkeypatch.setattr(motion_spec.subprocess, "run", fake_run)
    state = _state(
        tmp_path,
        motion_renderer={
            "enabled": True,
            "command": sys.executable,
            "entry": "",
            "provider": "remotion",
        },
    )
    shot = Shot(
        segment_id="seg_1",
        order=1,
        duration=0.5,
        visual_engine="motion_spec",
        visual_prompt=dump_motion_spec(
            "source_zoom",
            preset="scan_reveal",
            fit_mode="contain_blur",
            look="source_contrast",
            camera_motion="slow_push",
        ),
    )

    out_path = tmp_path / "shot.mp4"
    motion_spec.render(shot, str(out_path), state)

    assert "--provider" in called["cmd"]
    assert called["cmd"][called["cmd"].index("--provider") + 1] == "remotion"
    assert shot.asset_status == "ready_motion_spec"
    assert any(dec.decision_type == "node_renderer_used" for dec in state.decisions)


def test_motion_spec_forwards_revideo_provider_to_node_renderer(tmp_path, monkeypatch):
    called = {}

    def fake_run(cmd, **kwargs):
        called["cmd"] = cmd
        out_path = Path(cmd[cmd.index("--out") + 1])
        out_path.write_bytes(b"revideo mp4")

        class Proc:
            returncode = 0
            stderr = ""

        return Proc()

    monkeypatch.setattr(motion_spec.subprocess, "run", fake_run)
    state = _state(
        tmp_path,
        motion_renderer={
            "enabled": True,
            "command": sys.executable,
            "entry": "",
            "provider": "revideo",
        },
    )
    shot = Shot(
        segment_id="seg_1",
        order=1,
        duration=0.5,
        visual_engine="motion_spec",
        visual_prompt=dump_motion_spec(
            "source_zoom",
            preset="scan_reveal",
            fit_mode="contain_blur",
            look="news_clean",
            camera_motion="slow_push",
        ),
    )

    out_path = tmp_path / "shot.mp4"
    motion_spec.render(shot, str(out_path), state)

    assert "--provider" in called["cmd"]
    assert called["cmd"][called["cmd"].index("--provider") + 1] == "revideo"
    assert shot.asset_status == "ready_motion_spec"


def test_motion_spec_facade_requires_motion_schema(tmp_path):
    state = _state(tmp_path)
    shot = Shot(
        segment_id="seg_1",
        order=1,
        duration=0.5,
        visual_engine="motion_spec",
        visual_prompt='{"visual_spec":"pipi.v1","component":"takeaway_card","title":"旧卡片"}',
    )

    assert parse_motion_spec(shot.visual_prompt) is None
