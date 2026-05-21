from pathlib import Path

from core.action_unit_extractor import action_units_from_scenes, fixed_window_action_units


def test_action_units_keep_short_detected_scene_whole(tmp_path):
    video = tmp_path / "demo.mp4"
    video.write_bytes(b"video")

    units = action_units_from_scenes(
        video,
        [(0.0, 3.2)],
        duration=3.2,
        max_units=3,
        min_seconds=1.0,
        max_seconds=5.0,
        motion_enabled=False,
    )

    assert units[0]["start_seconds"] == 0.0
    assert units[0]["end_seconds"] == 3.2
    assert units[0]["complete_action"] is True
    assert units[0]["keep_whole_action"] is True
    assert units[0]["boundary_source"] == "pyscenedetect_content"


def test_action_units_mark_long_scene_windows_as_incomplete(tmp_path):
    video = tmp_path / "demo.mp4"
    video.write_bytes(b"video")

    units = action_units_from_scenes(
        video,
        [(0.0, 12.0)],
        duration=12.0,
        max_units=3,
        min_seconds=1.0,
        max_seconds=5.0,
        motion_enabled=False,
    )

    assert [(unit["start_seconds"], unit["end_seconds"]) for unit in units] == [
        (0.0, 5.0),
        (5.0, 10.0),
        (10.0, 12.0),
    ]
    assert all(unit["complete_action"] is False for unit in units)
    assert {unit["split_reason"] for unit in units} == {"long_scene_window"}


def test_fixed_window_action_units_are_not_marked_complete():
    units = fixed_window_action_units(
        starts=[2.0, 8.0],
        duration=14.0,
        clip_seconds=4.0,
        max_units=2,
        video_path=Path("missing.mp4"),
    )

    assert units[0]["start_seconds"] == 2.0
    assert units[0]["end_seconds"] == 6.0
    assert units[0]["boundary_source"] == "fixed_window"
    assert units[0]["complete_action"] is False
