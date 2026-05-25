"""Build story beats from a FilmIndex.

The first implementation is deterministic: it uses local subtitles when
available and falls back to scene windows. This keeps the profile useful before
we add heavier multimodal plot understanding.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core.film_schema import (
    FilmBeat,
    FilmIndex,
    FilmScene,
    FilmSubtitleCue,
    clean_subtitle_text,
    compact_source_excerpt,
    text_keywords,
)
from core.state import PipiState


def _run_dir(state: PipiState) -> Path:
    return state.to_run_dir(Path(state.config.get("data_dir", "./data")))


def _film_cfg(state: PipiState) -> dict[str, Any]:
    return dict(((state.config or {}).get("film_explainer") or {}))


def _index_from_state(state: PipiState) -> FilmIndex | None:
    payload = ((state.story_package or {}).get("film_index") or {})
    if not isinstance(payload, dict) or not payload:
        return None
    return FilmIndex.model_validate(payload)


def _role_for_order(order: int, count: int) -> str:
    if order == 1:
        return "hook"
    if order == count:
        return "takeaway"
    ratio = order / max(1, count)
    if ratio < 0.32:
        return "setup"
    if ratio < 0.72:
        return "turning_point"
    return "climax"


def _scene_ids_for_range(scenes: list[FilmScene], start: float, end: float) -> list[str]:
    return [scene.scene_id for scene in scenes if scene.end > start and scene.start < end]


def _beats_from_subtitles(index: FilmIndex, cfg: dict[str, Any]) -> list[FilmBeat]:
    cues = index.subtitles
    if not cues:
        return []
    max_seconds = max(5.0, float(cfg.get("beat_seconds", 16.0)))
    max_chars = max(30, int(cfg.get("beat_max_subtitle_chars", 110)))
    max_beats = max(1, int(cfg.get("max_beats", 12)))
    groups: list[list[FilmSubtitleCue]] = []
    current: list[FilmSubtitleCue] = []
    for cue in cues:
        if not current:
            current.append(cue)
            continue
        span = cue.end - current[0].start
        chars = len(clean_subtitle_text(" ".join(item.text for item in current + [cue])))
        if (span > max_seconds or chars > max_chars) and len(groups) < max_beats - 1:
            groups.append(current)
            current = [cue]
        else:
            current.append(cue)
    if current:
        groups.append(current)

    beats: list[FilmBeat] = []
    for order, group in enumerate(groups[:max_beats], start=1):
        text = clean_subtitle_text(" ".join(cue.text for cue in group))
        excerpt = compact_source_excerpt(text, limit=28)
        role = _role_for_order(order, min(len(groups), max_beats))
        if role == "hook":
            summary = f"开场先抓住一句关键信息：{excerpt}"
        elif role == "setup":
            summary = f"这一段开始交代人物关系和冲突：{excerpt}"
        elif role == "turning_point":
            summary = f"这里出现剧情转向，台词和反应都在改变局势：{excerpt}"
        elif role == "climax":
            summary = f"冲突被推到更高位置，观众需要看到情绪变化：{excerpt}"
        else:
            summary = f"最后收束这一组信息，把主题落回人物选择：{excerpt}"
        beats.append(
            FilmBeat(
                beat_id=f"beat_{order:04d}",
                order=order,
                start=max(0.0, group[0].start),
                end=max(group[-1].end, group[0].start + 1.0),
                role=role,
                summary=summary,
                evidence_text=text,
                keywords=text_keywords(text),
                source_scene_ids=_scene_ids_for_range(index.scenes, group[0].start, group[-1].end),
            )
        )
    return beats


def _beats_from_scenes(index: FilmIndex, cfg: dict[str, Any]) -> list[FilmBeat]:
    scenes = index.scenes
    if not scenes:
        return []
    max_beats = max(1, int(cfg.get("max_beats", 10)))
    stride = max(1, len(scenes) // max_beats)
    sampled = scenes[::stride][:max_beats]
    beats: list[FilmBeat] = []
    for order, scene in enumerate(sampled, start=1):
        role = _role_for_order(order, len(sampled))
        summary = f"第 {order} 个视觉段落，适合承接 {role}：画面从 {scene.start:.1f}s 推进到 {scene.end:.1f}s。"
        beats.append(
            FilmBeat(
                beat_id=f"beat_{order:04d}",
                order=order,
                start=scene.start,
                end=scene.end,
                role=role,
                summary=summary,
                evidence_text=scene.subtitle_text,
                keywords=scene.keywords,
                source_scene_ids=[scene.scene_id],
            )
        )
    return beats


def build_story_beats(state: PipiState) -> list[FilmBeat]:
    index = _index_from_state(state)
    if not index:
        return []
    cfg = _film_cfg(state)
    beats = _beats_from_subtitles(index, cfg)
    if not beats:
        beats = _beats_from_scenes(index, cfg)
    return beats


def run(state: PipiState) -> PipiState:
    beats = build_story_beats(state)
    if not beats:
        state.add_error(agent="film_story_analyzer", severity="error", message="无法从片源建立剧情 beat")
        return state
    run_dir = _run_dir(state)
    path = run_dir / "story_beats.json"
    path.write_text(json.dumps([beat.model_dump() for beat in beats], ensure_ascii=False, indent=2), encoding="utf-8")
    state.story_package = dict(state.story_package or {})
    state.story_package["film_beats"] = [beat.model_dump() for beat in beats]
    state.story_package["film_beats_path"] = str(path)
    state.add_decision(
        agent="film_story_analyzer",
        decision_type="film_story_beats",
        chosen={
            "beats": len(beats),
            "path": str(path),
            "source": "subtitles" if any(beat.evidence_text for beat in beats) else "scene_ranges",
        },
        rationale="把影视片源切成可讲述的剧情 beat，供编剧和片段绑定共用同一套时间码。",
        confidence=0.8,
    )
    return state
