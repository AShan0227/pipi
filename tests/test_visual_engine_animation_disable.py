from pathlib import Path

import pytest

from core.state import PipiState, Shot
from expression.visual import engine


def _state_with_animation_disabled() -> PipiState:
    return PipiState(
        config={
            "visual_generation": {
                "local_animation": {
                    "enabled": False,
                    "disabled_engines": ["animation", "html_anim", "motion_spec"],
                }
            }
        }
    )


def test_disabled_local_animation_engines_render_blank(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    calls: list[tuple[str, str]] = []

    def fake_blank_render(shot: Shot, out_path: str, state: PipiState) -> str:
        calls.append(("blank", shot.visual_engine))
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        Path(out_path).write_bytes(b"blank")
        return out_path

    def fail_render(*args, **kwargs):
        raise AssertionError("disabled animation engines must not render or fallback to image_motion")

    monkeypatch.setattr(engine.blank, "render", fake_blank_render)
    monkeypatch.setattr(engine.animation, "render", fail_render)
    monkeypatch.setattr(engine.html_anim, "render", fail_render)
    monkeypatch.setattr(engine.motion_spec, "render", fail_render)
    monkeypatch.setattr(engine.image_motion, "render", fail_render)

    state = _state_with_animation_disabled()

    for visual_engine in ["animation", "html_anim", "motion_spec"]:
        shot = Shot(
            segment_id=f"seg-{visual_engine}",
            order=1,
            duration=1.0,
            visual_engine=visual_engine,
            visual_prompt='{"schema":"pipi.motion.v1"}',
        )
        rendered = engine.generate_shot(state, shot, tmp_path)

        assert rendered.asset_status == "ready_animation_disabled_blank"
        assert rendered.asset_path
        assert Path(rendered.asset_path).exists()

    assert calls == [("blank", "animation"), ("blank", "html_anim"), ("blank", "motion_spec")]
    assert [d.decision_type for d in state.decisions] == ["animation_engine_disabled"] * 3

