from core.state import PipiState, Shot, Storyboard
from rendering.motion_effects import motion_effect_filter


def _state():
    return PipiState(
        config={
            "output": {
                "motion_effects": {
                    "enabled": True,
                    "screenshot_punch_scale": 1.035,
                    "video_punch_scale": 1.022,
                    "boundary_flash_seconds": 0.14,
                }
            }
        },
        storyboard=Storyboard(script_id="s", resolution=(1080, 1920), shots=[]),
    )


def test_screenshot_gets_overlay_reveal_without_moving_source():
    shot = Shot(segment_id="seg", order=1, duration=3.0, visual_engine="screenshot")

    vf = motion_effect_filter("fps=30,setsar=1", shot=shot, state=_state(), duration=3.0)

    assert "drawbox" in vf
    assert "scale=w='trunc(1080" not in vf
    assert "crop=1080:1920" not in vf
    assert "rotate=" not in vf
    assert "sin(2*PI*t" not in vf
    assert "drawtext" not in vf
    assert "zoompan" not in vf


def test_compare_prompt_gets_split_compare_marks():
    shot = Shot(
        segment_id="seg",
        order=1,
        duration=2.5,
        visual_engine="screenshot",
        visual_prompt='{"title":"OpenAI vs Anthropic 对比"}',
    )

    vf = motion_effect_filter("fps=30,setsar=1", shot=shot, state=_state(), duration=2.5)

    assert "iw/2-2" in vf
    assert "0xFFD60A" in vf
    assert "drawtext" not in vf


def test_synthetic_card_does_not_get_motion_effects():
    shot = Shot(segment_id="seg", order=1, duration=2.0, visual_engine="animation")

    vf = motion_effect_filter("fps=30,setsar=1", shot=shot, state=_state(), duration=2.0)

    assert vf == "fps=30,setsar=1"


def test_source_video_gets_overlay_markers_without_drift():
    shot = Shot(segment_id="seg", order=1, duration=3.0, visual_engine="broll")

    vf = motion_effect_filter("fps=30,setsar=1", shot=shot, state=_state(), duration=3.0)

    assert "drawbox" in vf
    assert "sin(2*PI*t" not in vf
    assert "rotate=" not in vf
    assert "scale=w='trunc(1080" not in vf
    assert "zoompan" not in vf
