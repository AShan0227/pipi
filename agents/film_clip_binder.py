"""Bind film commentary segments to exact source timecodes."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core.film_schema import FilmBeat, FilmClipBinding, FilmIndex
from core.state import PipiState


def _run_dir(state: PipiState) -> Path:
    return state.to_run_dir(Path(state.config.get("data_dir", "./data")))


def _film_cfg(state: PipiState) -> dict[str, Any]:
    return dict(((state.config or {}).get("film_explainer") or {}))


def _beats_from_state(state: PipiState) -> list[FilmBeat]:
    rows = ((state.story_package or {}).get("film_beats") or [])
    return [FilmBeat.model_validate(row) for row in rows if isinstance(row, dict)]


def _index_from_state(state: PipiState) -> FilmIndex | None:
    payload = ((state.story_package or {}).get("film_index") or {})
    if not isinstance(payload, dict) or not payload:
        return None
    return FilmIndex.model_validate(payload)


def _clip_window(beat: FilmBeat, source_duration: float, *, preferred: float, max_seconds: float) -> tuple[float, float]:
    beat_start = max(0.0, float(beat.start))
    beat_end = max(beat_start + 0.2, float(beat.end))
    beat_mid = (beat_start + beat_end) / 2.0
    available = max(0.3, min(max_seconds, max(preferred, beat_end - beat_start)))
    available = min(available, max_seconds, max(0.3, source_duration))
    start = max(0.0, beat_mid - available / 2.0)
    end = min(source_duration, start + available)
    start = max(0.0, end - available)
    return round(start, 2), round(end, 2)


def build_clip_bindings(state: PipiState) -> list[FilmClipBinding]:
    if not state.final_script:
        return []
    index = _index_from_state(state)
    beats = _beats_from_state(state)
    if not index or not beats:
        return []
    cfg = _film_cfg(state)
    max_single = max(1.0, float(cfg.get("max_single_clip_seconds", 8.0)))
    preferred = max(1.0, float(cfg.get("preferred_clip_seconds", 5.0)))
    bindings: list[FilmClipBinding] = []
    for idx, segment in enumerate(state.final_script.segments):
        beat = beats[min(idx, len(beats) - 1)]
        start, end = _clip_window(
            beat,
            index.source.duration,
            preferred=max(preferred, float(segment.estimated_duration or 0.0) + 0.6),
            max_seconds=max_single,
        )
        flags: list[str] = []
        if end - start >= max_single - 0.01:
            flags.append("max_single_clip_cap")
        if not beat.evidence_text:
            flags.append("scene_only_no_subtitle")
        bindings.append(
            FilmClipBinding(
                binding_id=f"binding_{idx+1:04d}",
                segment_id=segment.seg_id,
                beat_id=beat.beat_id,
                source_path=index.source.path,
                start=start,
                end=end,
                reason=f"{segment.purpose} -> {beat.role}; {beat.summary}",
                risk_flags=flags,
            )
        )
    return bindings


def run(state: PipiState) -> PipiState:
    bindings = build_clip_bindings(state)
    if not bindings:
        state.add_error(agent="film_clip_binder", severity="error", message="没有可用的 segment-to-clip 绑定")
        return state
    run_dir = _run_dir(state)
    path = run_dir / "clip_bindings.json"
    path.write_text(json.dumps([binding.model_dump() for binding in bindings], ensure_ascii=False, indent=2), encoding="utf-8")
    state.story_package = dict(state.story_package or {})
    state.story_package["film_clip_bindings"] = [binding.model_dump() for binding in bindings]
    state.story_package["film_clip_bindings_path"] = str(path)
    state.add_decision(
        agent="film_clip_binder",
        decision_type="segment_to_film_clip_bindings",
        chosen={
            "bindings": len(bindings),
            "total_source_seconds": round(sum(binding.duration for binding in bindings), 2),
            "path": str(path),
            "risk_flags": sorted({flag for binding in bindings for flag in binding.risk_flags}),
        },
        rationale="每句解说必须绑定具体原片时间码，避免新闻式泛素材匹配误用在影视解说里。",
        confidence=0.83,
    )
    return state
