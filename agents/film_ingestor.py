"""Film explainer ingestor.

This agent accepts a legal local film/TV file, probes it, optionally parses a
local subtitle file, and creates the time-coded film index used by later
profile stages.
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

from core.film_schema import (
    FilmIndex,
    FilmScene,
    FilmSource,
    FilmSubtitleCue,
    clean_subtitle_text,
    safe_film_slug,
    text_keywords,
)
from core.state import MaterialAsset, MaterialPack, PipiState


def _run_dir(state: PipiState) -> Path:
    return state.to_run_dir(Path(state.config.get("data_dir", "./data")))


def _film_cfg(state: PipiState) -> dict[str, Any]:
    return dict(((state.config or {}).get("film_explainer") or {}))


def _probe_video(path: Path) -> dict[str, Any]:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration:stream=codec_type,width,height",
        "-of",
        "json",
        str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed for film source: {proc.stderr[:300]}")
    payload = json.loads(proc.stdout or "{}")
    streams = payload.get("streams") or []
    video_stream = next((s for s in streams if s.get("codec_type") == "video"), {})
    return {
        "duration": max(0.0, float((payload.get("format") or {}).get("duration") or 0.0)),
        "width": int(video_stream.get("width") or 0),
        "height": int(video_stream.get("height") or 0),
        "has_audio": any(s.get("codec_type") == "audio" for s in streams),
        "raw": payload,
    }


def _parse_timecode(value: str) -> float:
    value = value.strip().replace(",", ".")
    parts = value.split(":")
    if len(parts) == 3:
        hours, minutes, seconds = parts
    elif len(parts) == 2:
        hours, minutes, seconds = "0", parts[0], parts[1]
    else:
        return 0.0
    try:
        return int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    except Exception:
        return 0.0


def _parse_ass_time(value: str) -> float:
    return _parse_timecode(value)


def _parse_srt_or_vtt(text: str) -> list[FilmSubtitleCue]:
    blocks = re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n"))
    cues: list[FilmSubtitleCue] = []
    time_re = re.compile(
        r"(?P<start>\d{1,2}:\d{2}:\d{2}[,.]\d{1,3})\s*-->\s*"
        r"(?P<end>\d{1,2}:\d{2}:\d{2}[,.]\d{1,3})"
    )
    for block in blocks:
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if not lines:
            continue
        time_index = next((i for i, line in enumerate(lines) if "-->" in line), -1)
        if time_index < 0:
            continue
        match = time_re.search(lines[time_index])
        if not match:
            continue
        cue_text = clean_subtitle_text(" ".join(lines[time_index + 1 :]))
        if not cue_text:
            continue
        cues.append(
            FilmSubtitleCue(
                cue_id=f"cue_{len(cues)+1:05d}",
                start=_parse_timecode(match.group("start")),
                end=_parse_timecode(match.group("end")),
                text=cue_text,
            )
        )
    return cues


def _parse_ass(text: str) -> list[FilmSubtitleCue]:
    cues: list[FilmSubtitleCue] = []
    for raw in text.splitlines():
        if not raw.startswith("Dialogue:"):
            continue
        payload = raw.split(":", 1)[1].strip()
        parts = payload.split(",", 9)
        if len(parts) < 10:
            continue
        cue_text = clean_subtitle_text(parts[9])
        if not cue_text:
            continue
        cues.append(
            FilmSubtitleCue(
                cue_id=f"cue_{len(cues)+1:05d}",
                start=_parse_ass_time(parts[1]),
                end=_parse_ass_time(parts[2]),
                text=cue_text,
            )
        )
    return cues


def parse_subtitles(path: Path) -> list[FilmSubtitleCue]:
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8-sig", errors="ignore")
    suffix = path.suffix.lower()
    if suffix == ".ass":
        return _parse_ass(text)
    return _parse_srt_or_vtt(text)


def _fixed_scene_ranges(duration: float, seconds: float) -> list[tuple[float, float, str]]:
    out: list[tuple[float, float, str]] = []
    cursor = 0.0
    seconds = max(4.0, float(seconds or 12.0))
    while cursor < duration - 0.2:
        end = min(duration, cursor + seconds)
        out.append((round(cursor, 2), round(end, 2), "fixed_window"))
        cursor = end
    return out


def _scene_ranges(video: Path, duration: float, cfg: dict[str, Any]) -> list[tuple[float, float, str]]:
    if duration <= 0:
        return []
    if bool(cfg.get("scene_detect_enabled", True)):
        try:
            from agents.material_indexer import _detect_scene_ranges

            detected = _detect_scene_ranges(
                video,
                threshold=float(cfg.get("scene_detect_threshold", 27.0)),
                min_scene_len_frames=int(cfg.get("scene_min_len_frames", 15)),
            )
        except Exception:
            detected = []
        if detected:
            return [(start, end, "pyscenedetect_content") for start, end in detected]
    return _fixed_scene_ranges(duration, float(cfg.get("fallback_scene_seconds", 12.0)))


def _cue_text_for_range(cues: list[FilmSubtitleCue], start: float, end: float) -> str:
    parts = [
        cue.text
        for cue in cues
        if cue.end > start and cue.start < end
    ]
    return clean_subtitle_text(" ".join(parts))


def build_film_index(state: PipiState) -> FilmIndex:
    cfg = _film_cfg(state)
    raw_video = cfg.get("input_video") or cfg.get("video_path")
    if not raw_video:
        raise RuntimeError("film_explainer.input_video is required")
    video = Path(str(raw_video)).expanduser().resolve()
    if not video.exists():
        raise RuntimeError(f"film source not found: {video}")
    subtitle_path = cfg.get("subtitle_path")
    subtitle = Path(str(subtitle_path)).expanduser().resolve() if subtitle_path else None
    probe = _probe_video(video)
    cues = parse_subtitles(subtitle) if subtitle else []
    duration = float(probe["duration"])
    source = FilmSource(
        source_id=f"film_{safe_film_slug(video)}",
        path=str(video),
        title=str(cfg.get("title") or safe_film_slug(video)),
        duration=duration,
        width=int(probe["width"]),
        height=int(probe["height"]),
        has_audio=bool(probe["has_audio"]),
        subtitle_path=str(subtitle) if subtitle else None,
        rights_policy=str(cfg.get("rights_policy") or "personal_review"),
    )
    scenes: list[FilmScene] = []
    max_scenes = int(cfg.get("max_index_scenes", 220))
    for index, (start, end, detector) in enumerate(_scene_ranges(video, duration, cfg)[:max_scenes], start=1):
        subtitle_text = _cue_text_for_range(cues, start, end)
        scenes.append(
            FilmScene(
                scene_id=f"scene_{index:04d}",
                start=start,
                end=end,
                detector=detector,
                subtitle_text=subtitle_text,
                keywords=text_keywords(subtitle_text),
            )
        )
    notes = []
    if not cues:
        notes.append("no_subtitle_file_or_no_readable_cues")
    if not scenes:
        notes.append("no_scene_ranges_detected")
    return FilmIndex(source=source, scenes=scenes, subtitles=cues, notes=notes)


def run(state: PipiState) -> PipiState:
    try:
        index = build_film_index(state)
    except Exception as exc:
        state.add_error(agent="film_ingestor", severity="error", message=str(exc))
        return state

    run_dir = _run_dir(state)
    run_dir.mkdir(parents=True, exist_ok=True)
    index_path = run_dir / "film_index.json"
    index_path.write_text(index.model_dump_json(indent=2), encoding="utf-8")
    state.story_package = dict(state.story_package or {})
    state.story_package["film_index"] = index.model_dump()
    state.story_package["film_index_path"] = str(index_path)
    state.material_pack = MaterialPack(
        topic_id=index.source.source_id,
        assets=[
            MaterialAsset(
                kind="film_source",
                provider="local_file",
                source_url=index.source.path,
                title=index.source.title,
                description="Local film/TV source for film_explainer profile.",
                purpose="film_explainer_source",
                local_path=index.source.path,
                status="ready",
                license=index.source.rights_policy,
                mime_type="video/mp4",
                metadata={
                    "duration": index.source.duration,
                    "width": index.source.width,
                    "height": index.source.height,
                    "has_audio": index.source.has_audio,
                    "subtitle_path": index.source.subtitle_path,
                },
            )
        ],
        notes=[
            "film_explainer uses local, user-provided sources only; no automatic film download is performed."
        ],
    )
    state.add_decision(
        agent="film_ingestor",
        decision_type="film_index",
        chosen={
            "source": index.source.path,
            "duration": round(index.source.duration, 2),
            "scenes": len(index.scenes),
            "subtitle_cues": len(index.subtitles),
            "index_path": str(index_path),
            "rights_policy": index.source.rights_policy,
        },
        rationale="影视解说先建立本地片源的时间码索引，后续文案和剪辑只能绑定到这些片段。",
        confidence=0.86 if index.scenes else 0.45,
    )
    return state
