from core.state import PipiState, Shot, Storyboard
from expression.visual import image_motion


def test_image_motion_renders_black_without_online_generation(tmp_path, monkeypatch):
    def fail_download(*args, **kwargs):
        raise AssertionError("online image generation should stay disabled by default")

    monkeypatch.setattr(image_motion, "_download_image", fail_download)
    state = PipiState(
        config={"cache_dir": str(tmp_path / "cache")},
        storyboard=Storyboard(script_id="script_1", resolution=(320, 568), fps=12, shots=[]),
    )
    shot = Shot(
        segment_id="seg_1",
        order=1,
        duration=0.5,
        visual_engine="image_motion",
        visual_prompt="AI lab context",
    )
    out_path = tmp_path / "shot.mp4"

    assert image_motion.render(shot, str(out_path), state) == str(out_path)
    assert out_path.exists()
    assert shot.asset_status == "ready_no_material_blank"
    assert shot.caption_overlay == ""
