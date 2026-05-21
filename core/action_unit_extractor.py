"""Extract complete action-unit metadata from source videos.

PySceneDetect gives reliable scene boundaries, but PIPI also needs an explicit
editing contract: this unit is safe to use as a whole, this one is only a slice
of a long scene, and this is the motion profile the director can use later.
The module is dependency-light and treats OpenCV as optional.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any


def _round_time(value: float) -> float:
    return round(max(0.0, float(value)), 3)


def _motion_score_opencv(video_path: Path, start: float, end: float, *, samples: int = 6) -> float | None:
    """Small optical-change estimate for one action unit.

    This is not meant to be a semantic action detector. It gives the curator a
    stable local signal for "does something visibly change in this unit?".
    """
    try:
        import cv2  # type: ignore
        import numpy as np  # type: ignore
    except Exception:
        return None

    if end <= start or not video_path.exists():
        return None
    try:
        cap = cv2.VideoCapture(str(video_path))
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        frame_count = float(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0)
        duration = frame_count / fps if fps > 0 and frame_count > 0 else end
        timestamps = [
            min(duration, start + (end - start) * (i + 1) / (samples + 1))
            for i in range(max(2, int(samples)))
        ]
        frames = []
        for ts in timestamps:
            if fps > 0:
                cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, int(ts * fps)))
            else:
                cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, ts * 1000.0))
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            gray = cv2.resize(gray, (96, 54))
            frames.append(gray)
        cap.release()
    except Exception:
        return None

    if len(frames) < 2:
        return None
    diffs = []
    for left, right in zip(frames, frames[1:], strict=False):
        diff = np.mean(cv2.absdiff(left, right)) / 255.0
        diffs.append(float(diff))
    if not diffs:
        return None
    return round(max(0.0, min(1.0, sum(diffs) / len(diffs) * 3.0)), 4)


def _unit(
    *,
    unit_id: str,
    start: float,
    end: float,
    boundary_source: str,
    source_scene_index: int | None = None,
    complete_action: bool = True,
    split_reason: str = "",
    motion_score: float | None = None,
    recommended_use: str = "context_broll",
    summary: str = "",
) -> dict[str, Any]:
    start = _round_time(start)
    end = _round_time(max(start, end))
    payload: dict[str, Any] = {
        "unit_id": unit_id,
        "start_seconds": start,
        "end_seconds": end,
        "duration_seconds": round(max(0.0, end - start), 3),
        "boundary_source": boundary_source,
        "complete_action": bool(complete_action),
        "keep_whole_action": bool(complete_action),
        "split_reason": split_reason,
        "summary": summary,
        "recommended_use": recommended_use,
        "audio_presence": "unknown",
    }
    if source_scene_index is not None:
        payload["source_scene_index"] = source_scene_index
    if motion_score is not None:
        payload["motion_score"] = motion_score
    return payload


def action_units_from_scenes(
    video_path: Path,
    scene_ranges: list[tuple[float, float]],
    *,
    duration: float,
    max_units: int,
    min_seconds: float = 1.2,
    max_seconds: float = 8.0,
    start_skip_seconds: float = 0.0,
    detector: str = "pyscenedetect_content",
    split_long_scenes: bool = True,
    motion_enabled: bool = True,
    unit_id_prefix: str = "",
) -> list[dict[str, Any]]:
    """Convert scene ranges into action units, preserving whole scenes first."""
    units: list[dict[str, Any]] = []
    min_seconds = max(0.4, float(min_seconds))
    max_seconds = max(min_seconds, float(max_seconds or 8.0))
    start_skip_seconds = max(0.0, float(start_skip_seconds or 0.0))
    duration = max(0.0, float(duration or 0.0))

    for scene_index, (raw_start, raw_end) in enumerate(scene_ranges):
        if len(units) >= max_units:
            break
        scene_start = _round_time(max(0.0, min(duration, raw_start)))
        scene_end = _round_time(max(0.0, min(duration, raw_end)))
        if scene_end - scene_start < min_seconds:
            continue
        start = max(scene_start, min(scene_end, start_skip_seconds))
        if start >= scene_end or scene_end - start < min_seconds:
            continue
        scene_duration = scene_end - start
        if scene_duration <= max_seconds or not split_long_scenes:
            motion = _motion_score_opencv(video_path, start, scene_end) if motion_enabled else None
            unit_id = f"scene_{scene_index}"
            if unit_id_prefix:
                unit_id = f"{unit_id_prefix}:{unit_id}"
            units.append(
                _unit(
                    unit_id=unit_id,
                    start=start,
                    end=scene_end,
                    boundary_source=detector,
                    source_scene_index=scene_index,
                    complete_action=True,
                    motion_score=motion,
                    summary=f"complete scene {scene_index}",
                    recommended_use="action_demo" if motion and motion >= 0.08 else "context_broll",
                )
            )
            continue

        cursor = start
        part = 0
        while cursor < scene_end and len(units) < max_units:
            end = min(scene_end, cursor + max_seconds)
            if end - cursor < min_seconds:
                break
            motion = _motion_score_opencv(video_path, cursor, end) if motion_enabled else None
            unit_id = f"scene_{scene_index}_part_{part}"
            if unit_id_prefix:
                unit_id = f"{unit_id_prefix}:{unit_id}"
            units.append(
                _unit(
                    unit_id=unit_id,
                    start=cursor,
                    end=end,
                    boundary_source=detector,
                    source_scene_index=scene_index,
                    complete_action=False,
                    split_reason="long_scene_window",
                    motion_score=motion,
                    summary=f"scene {scene_index} action window {part + 1}",
                    recommended_use="action_demo" if motion and motion >= 0.08 else "context_broll",
                )
            )
            cursor = end
            part += 1
    return units


def fixed_window_action_units(
    *,
    starts: list[float],
    duration: float,
    clip_seconds: float,
    max_units: int,
    motion_enabled: bool = False,
    video_path: Path | None = None,
    unit_id_prefix: str = "",
) -> list[dict[str, Any]]:
    units: list[dict[str, Any]] = []
    for index, start in enumerate(starts[:max_units]):
        end = min(float(duration), float(start) + float(clip_seconds))
        if end <= start:
            continue
        motion = (
            _motion_score_opencv(video_path, start, end)
            if motion_enabled and video_path is not None
            else None
        )
        unit_id = f"window_{index}"
        if unit_id_prefix:
            unit_id = f"{unit_id_prefix}:{unit_id}"
        units.append(
            _unit(
                unit_id=unit_id,
                start=start,
                end=end,
                boundary_source="fixed_window",
                complete_action=False,
                split_reason="no_scene_boundary",
                motion_score=motion,
                summary=f"fixed fallback window {index + 1}",
                recommended_use="context_broll",
            )
        )
    return units
