"""Director stage for film_explainer.

It materializes the bound source ranges into local clip assets and builds a
normal PIPI storyboard. From that point on the existing voice and editor stages
can do their usual work.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from core.film_schema import FilmClipBinding
from core.state import PipiState, Shot, Storyboard


def _run_dir(state: PipiState) -> Path:
    return state.to_run_dir(Path(state.config.get("data_dir", "./data")))


def _film_cfg(state: PipiState) -> dict[str, Any]:
    return dict((state.config or {}).get("film_explainer") or {})


def _bindings_from_state(state: PipiState) -> list[FilmClipBinding]:
    rows = ((state.story_package or {}).get("film_clip_bindings") or [])
    return [FilmClipBinding.model_validate(row) for row in rows if isinstance(row, dict)]


def _bindings_by_segment(bindings: list[FilmClipBinding]) -> dict[str, list[FilmClipBinding]]:
    grouped: dict[str, list[FilmClipBinding]] = {}
    for binding in sorted(
        bindings,
        key=lambda item: (
            item.segment_id,
            int(item.script_action_unit_order or 0),
            item.binding_id,
        ),
    ):
        grouped.setdefault(binding.segment_id, []).append(binding)
    return grouped


def _resolution(state: PipiState) -> tuple[int, int]:
    cfg = _film_cfg(state)
    raw = cfg.get("resolution")
    if isinstance(raw, str) and raw.strip().lower() in {"source", "auto", "original"}:
        source_resolution = _source_resolution(state)
        if source_resolution:
            return source_resolution
    if isinstance(raw, (list, tuple)) and len(raw) == 2:
        try:
            return int(raw[0]), int(raw[1])
        except Exception:
            pass
    return (720, 1280) if state.target_aspect == "portrait" else (1280, 720)


def _even(value: float | int) -> int:
    out = max(2, round(float(value)))
    return out if out % 2 == 0 else out - 1


def _source_resolution(state: PipiState) -> tuple[int, int] | None:
    cfg = _film_cfg(state)
    payload = ((state.story_package or {}).get("film_index") or {})
    if not isinstance(payload, dict):
        return None
    source = payload.get("source") or {}
    if not isinstance(source, dict):
        return None
    try:
        width = int(source.get("width") or 0)
        height = int(source.get("height") or 0)
    except Exception:
        return None
    if width <= 0 or height <= 0:
        return None
    try:
        max_long = int(cfg.get("source_resolution_max_long_edge") or 1920)
    except Exception:
        max_long = 1920
    max_long = max(240, max_long)
    long_edge = max(width, height)
    if long_edge > max_long:
        scale = max_long / long_edge
        width = _even(width * scale)
        height = _even(height * scale)
    else:
        width = _even(width)
        height = _even(height)
    return width, height


def _has_audio_stream(path: Path) -> bool:
    proc = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=codec_type",
            "-of",
            "csv=p=0",
            str(path),
        ],
        capture_output=True,
        text=True,
        timeout=20,
    )
    return proc.returncode == 0 and "audio" in proc.stdout


def _cut_clip(binding: FilmClipBinding, out_path: Path, *, width: int, height: int, fps: int) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    source = Path(binding.source_path).expanduser().resolve()
    duration = max(0.25, binding.duration)
    vf = (
        f"fps={fps},"
        f"scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},setsar=1,format=yuv420p"
    )
    has_audio = _has_audio_stream(source)
    map_args = ["-map", "0:v:0"]
    if has_audio:
        map_args.extend(["-map", "0:a:0?"])
    cmd = [
        "ffmpeg",
        "-y",
        "-ss",
        f"{binding.start:.3f}",
        "-i",
        str(source),
        "-t",
        f"{duration:.3f}",
        *map_args,
        "-vf",
        vf,
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
    ]
    if has_audio:
        cmd.extend(["-c:a", "aac", "-b:a", "128k", "-shortest"])
    else:
        cmd.extend(["-an"])
    cmd.append(str(out_path))
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if proc.returncode != 0:
        raise RuntimeError(f"film clip cut failed: {proc.stderr[:400]}")
    return out_path


def build_storyboard(state: PipiState) -> Storyboard | None:
    if not state.final_script:
        return None
    manifest = ((state.story_package or {}).get("film_rights_manifest") or {})
    if (
        isinstance(manifest, dict)
        and manifest.get("status") == "blocked"
        and bool(_film_cfg(state).get("fail_on_rights_error", True))
    ):
        raise RuntimeError("rights guard blocked film_explainer render")
    bindings = _bindings_from_state(state)
    if not bindings:
        return None
    cfg = _film_cfg(state)
    width, height = _resolution(state)
    fps = int(cfg.get("fps", 24))
    clips_dir = _run_dir(state) / "clips"
    by_segment = _bindings_by_segment(bindings)
    shots: list[Shot] = []
    shot_order = 1
    for segment in state.final_script.segments:
        segment_bindings = by_segment.get(segment.seg_id) or []
        if not segment_bindings:
            continue
        for local_index, binding in enumerate(segment_bindings, start=1):
            asset_path = clips_dir / (
                f"{shot_order:03d}_{segment.seg_id}_{local_index:02d}_"
                f"{binding.start:.2f}_{binding.end:.2f}.mp4"
            )
            _cut_clip(binding, asset_path, width=width, height=height, fps=fps)
            db_below_voice = (
                binding.source_audio_db_below_voice
                if binding.source_audio_db_below_voice is not None
                else float(cfg.get("source_audio_db_below_voice", 15.0))
            )
            audio_policy = binding.source_audio_policy or str(cfg.get("source_audio_policy", "ambience_under"))
            source_audio_payload = {
                "kind": "source_audio",
                "path": str(asset_path),
                "db_below_voice": float(db_below_voice),
                "policy": audio_policy,
            }
            prompt_payload = {
                "kind": "film_clip",
                "binding_id": binding.binding_id,
                "beat_id": binding.beat_id,
                "source_path": binding.source_path,
                "start_seconds": binding.start,
                "end_seconds": binding.end,
                "clip_duration": round(binding.duration, 3),
                "source_scene_id": binding.source_scene_id,
                "script_action_unit_id": binding.script_action_unit_id,
                "script_action_unit_text": binding.script_action_unit_text,
                "selection_pass": binding.selection_pass,
                "reason": binding.reason,
            }
            if binding.script_action_unit_duration > 0:
                shot_duration = binding.script_action_unit_duration
            elif len(segment_bindings) > 1 and segment.estimated_duration > 0:
                shot_duration = max(0.4, float(segment.estimated_duration) / len(segment_bindings))
            else:
                shot_duration = max(float(segment.estimated_duration or 0.0), min(binding.duration, 5.0))
            shots.append(
                Shot(
                    shot_id=f"film_shot_{shot_order:03d}",
                    segment_id=segment.seg_id,
                    order=shot_order,
                    duration=round(float(shot_duration), 3),
                    visual_engine="broll",
                    visual_prompt=json.dumps(prompt_payload, ensure_ascii=False),
                    action_unit_id=binding.script_action_unit_id or None,
                    asset_path=str(asset_path),
                    asset_status="ready",
                    caption_overlay=None,
                    sfx_overlay=[json.dumps(source_audio_payload, ensure_ascii=False)] if _has_audio_stream(asset_path) else [],
                    transition_in="cut" if shot_order == 1 or local_index > 1 else "fade",
                    transition_out="fade",
                )
            )
            shot_order += 1
    return Storyboard(
        script_id=state.final_script.script_id,
        aspect=state.target_aspect,
        resolution=(width, height),
        fps=fps,
        shots=shots,
    )


def run(state: PipiState) -> PipiState:
    try:
        storyboard = build_storyboard(state)
    except Exception as exc:
        state.add_error(agent="film_director", severity="error", message=str(exc))
        return state
    if not storyboard or not storyboard.shots:
        state.add_error(agent="film_director", severity="error", message="无法生成影视解说 storyboard")
        return state
    state.storyboard = storyboard
    run_dir = _run_dir(state)
    path = run_dir / "storyboard.json"
    path.write_text(storyboard.model_dump_json(indent=2), encoding="utf-8")
    state.story_package = dict(state.story_package or {})
    state.story_package["film_storyboard_path"] = str(path)
    state.add_decision(
        agent="film_director",
        decision_type="film_storyboard",
        chosen={
            "shots": len(storyboard.shots),
            "resolution": storyboard.resolution,
            "fps": storyboard.fps,
            "path": str(path),
        },
        rationale="把影视片段变成普通 PIPI storyboard，复用现有配音、字幕和时间线合成。",
        confidence=0.82,
    )
    return state
