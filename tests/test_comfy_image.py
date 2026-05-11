from pathlib import Path

import pytest

from apis.comfyui_client import ComfyUIError
from core.state import PipiState, Shot, Storyboard
from expression.visual import comfy_image, engine


def test_comfy_image_is_disabled_by_default(tmp_path):
    state = PipiState(
        config={"cache_dir": str(tmp_path / "cache")},
        storyboard=Storyboard(script_id="script_1", resolution=(320, 568), fps=12, shots=[]),
    )
    shot = Shot(
        segment_id="seg_1",
        order=1,
        duration=0.5,
        visual_engine="comfy_image",
        visual_prompt="concept cover",
    )

    with pytest.raises(ComfyUIError, match="disabled"):
        comfy_image.render(shot, str(tmp_path / "shot.mp4"), state)


def test_comfy_image_visual_engine_falls_back_to_local_no_text_render(tmp_path, monkeypatch):
    def fake_image_motion_render(shot, out_path, state):
        Path(out_path).write_bytes(b"fake mp4")
        shot.asset_status = "ready_fallback_image_motion_local"
        return out_path

    monkeypatch.setattr(engine.image_motion, "render", fake_image_motion_render)
    state = PipiState(
        config={"cache_dir": str(tmp_path / "cache"), "data_dir": str(tmp_path / "data")},
        storyboard=Storyboard(script_id="script_1", resolution=(320, 568), fps=12, shots=[]),
    )
    shot = Shot(
        segment_id="seg_1",
        order=1,
        duration=0.5,
        visual_engine="comfy_image",
        visual_prompt="missing-material concept cover",
    )

    result = engine.generate_shot(state, shot, tmp_path)

    assert result.asset_status == "ready_fallback_image_motion_local"
    assert result.asset_path == str(tmp_path / f"{shot.shot_id}.mp4")
    assert result.caption_overlay == ""
    assert any("comfy_image 失败回落本地无文字视觉" in err.message for err in state.errors)
