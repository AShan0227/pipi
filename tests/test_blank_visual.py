from pathlib import Path

from core.state import PipiState, Shot, Storyboard
from expression.visual import blank


def test_blank_visual_renders_black_video(tmp_path: Path):
    state = PipiState(storyboard=Storyboard(script_id="s", resolution=(320, 568), fps=24, shots=[]))
    shot = Shot(segment_id="seg", order=1, duration=0.6, visual_engine="blank")
    out = tmp_path / "blank.mp4"

    blank.render(shot, str(out), state)

    assert out.exists()
    assert out.stat().st_size > 1000
