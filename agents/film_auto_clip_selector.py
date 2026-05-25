"""Automatic film clip selector for the film_explainer profile.

This is the film-side bridge for:

script sentence/action unit -> semantic film scene -> dedupe -> rhythm guard.

It deliberately reuses PIPI's existing action-unit layer and film semantic
scene/vector indexes. The output remains ``FilmClipBinding`` so the downstream
rights guard, director, voice, subtitle and timeline code can keep their normal
contracts.
"""
from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agents.film_clip_binder import build_clip_bindings as build_sequential_bindings
from core.film_schema import (
    FilmClipBinding,
    FilmHookCandidate,
    FilmIndex,
    FilmSceneVector,
    FilmSemanticScene,
    FilmTeaserHookCandidate,
    overlap_score,
    text_keywords,
)
from core.segment_alignment import action_units_by_segment, refresh_script_action_units
from core.state import PipiState, ScriptActionUnit, Segment


@dataclass
class _Candidate:
    scene: FilmSemanticScene
    vector: FilmSceneVector | None
    score: float
    matched_terms: list[str]
    start: float
    end: float
    visual_key: str
    risk_flags: list[str]
    score_parts: dict[str, float]
    required_channels: list[str]
    failed_channels: list[str]

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


def _run_dir(state: PipiState) -> Path:
    return state.to_run_dir(Path(state.config.get("data_dir", "./data")))


def _film_cfg(state: PipiState) -> dict[str, Any]:
    return dict((state.config or {}).get("film_explainer") or {})


def _selector_cfg(state: PipiState) -> dict[str, Any]:
    film_cfg = _film_cfg(state)
    cfg = dict(film_cfg.get("auto_clip_selector") or {})
    cfg.setdefault("enabled", True)
    cfg.setdefault("action_unit_matching", True)
    cfg.setdefault("max_shots_per_segment", 3)
    cfg.setdefault("min_clip_seconds", 1.4)
    cfg.setdefault("rhythm_margin_seconds", 0.35)
    cfg.setdefault("overlap_tolerance_seconds", 0.45)
    cfg.setdefault("max_window_overlap_ratio", 0.35)
    cfg.setdefault("avoid_adjacent_same_scene", True)
    cfg.setdefault("max_reuse_per_source_scene", int(film_cfg.get("semantic_scene_reuse_limit", 1)))
    cfg.setdefault("max_reuse_per_visual_signature", 2)
    cfg.setdefault("min_match_score", float(film_cfg.get("semantic_binding_min_score", 0.22)))
    cfg.setdefault("report_top_k", 5)
    cfg.setdefault("fallback_allow_relaxed_dedupe", True)
    cfg.setdefault("channel_min_score", 0.035)
    cfg.setdefault("min_channel_hits", 2)
    cfg.setdefault("enforce_required_channels", False)
    cfg.setdefault("max_seconds_without_visual_change", 24.0)
    cfg.setdefault("max_consecutive_same_scene_seconds", 9.0)
    cfg.setdefault(
        "channel_weights",
        {
            "subtitle": 0.22,
            "semantic": 0.18,
            "action": 0.16,
            "emotion": 0.08,
            "character": 0.08,
            "visual": 0.20,
            "quality": 0.05,
            "motion": 0.03,
        },
    )
    return cfg


def _index_from_state(state: PipiState) -> FilmIndex | None:
    payload = ((state.story_package or {}).get("film_index") or {})
    if not isinstance(payload, dict) or not payload:
        return None
    return FilmIndex.model_validate(payload)


def _semantic_scenes(state: PipiState) -> list[FilmSemanticScene]:
    rows = ((state.story_package or {}).get("film_semantic_scenes") or [])
    return [FilmSemanticScene.model_validate(row) for row in rows if isinstance(row, dict)]


def _scene_vectors(state: PipiState) -> dict[str, FilmSceneVector]:
    rows = ((state.story_package or {}).get("film_scene_vectors") or [])
    vectors: dict[str, FilmSceneVector] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        vector = FilmSceneVector.model_validate(row)
        vectors[vector.scene_id] = vector
    return vectors


def _hooks(state: PipiState) -> list[FilmHookCandidate]:
    rows = ((state.story_package or {}).get("film_hook_candidates") or [])
    return [FilmHookCandidate.model_validate(row) for row in rows if isinstance(row, dict)]


def _teaser_hook(state: PipiState) -> FilmTeaserHookCandidate | None:
    payload = ((state.story_package or {}).get("film_teaser_hook") or {})
    if not isinstance(payload, dict) or not payload:
        return None
    return FilmTeaserHookCandidate.model_validate(payload)


def _purpose_bonus(segment: Segment, unit: ScriptActionUnit | None, scene: FilmSemanticScene) -> float:
    purpose = (unit.purpose if unit else segment.purpose or "").lower()
    bonus = 0.0
    if purpose == "hook":
        bonus += scene.hook_score * 0.25
    if purpose in {"reveal", "payoff", "counter"} and scene.role in {"reveal", "conflict", "payoff"}:
        bonus += 0.18
    if purpose in {"setup", "explain"} and scene.stage in {"opening", "setup", "turning"}:
        bonus += 0.09
    if purpose == "takeaway" and scene.stage in {"ending", "climax"}:
        bonus += 0.12
    if unit and unit.purpose in {"evidence", "data"} and scene.subtitle_text:
        bonus += 0.04
    return bonus


def _query_text(segment: Segment, unit: ScriptActionUnit | None) -> str:
    if unit is None:
        return " ".join(
            [
                segment.purpose,
                segment.text,
                segment.visual_hint,
                segment.visual_style,
                " ".join(segment.expected_comments or []),
            ]
        )
    return " ".join(
        [
            segment.purpose,
            unit.purpose,
            unit.text,
            " ".join(unit.keywords),
            segment.text,
            segment.visual_hint,
            " ".join(segment.expected_comments or []),
        ]
    )


def _scene_text(scene: FilmSemanticScene, vector: FilmSceneVector | None) -> str:
    parts = [
        scene.summary,
        scene.subtitle_text,
        " ".join(scene.keywords),
        " ".join(scene.actions),
        " ".join(scene.emotions),
        " ".join(scene.characters),
        " ".join(scene.visual_terms),
    ]
    if vector:
        parts.extend([vector.index_text, " ".join(vector.visual_terms)])
    return " ".join(str(part or "") for part in parts)


def _content_terms(segment: Segment, unit: ScriptActionUnit | None) -> list[str]:
    raw_terms: list[str] = []
    if unit:
        raw_terms.extend(str(term) for term in unit.keywords)
        raw_terms.extend(text_keywords(" ".join([unit.text, unit.visual_intent]), limit=16))
    raw_terms.extend(text_keywords(" ".join([segment.text, segment.visual_hint, segment.visual_style]), limit=18))
    seen: set[str] = set()
    out: list[str] = []
    for term in raw_terms:
        clean = str(term or "").strip().lower()
        if len(clean) <= 1 or clean in seen:
            continue
        seen.add(clean)
        out.append(clean)
    return out[:24]


def _term_overlap(query_terms: list[str], target_text: str, target_terms: list[str] | None = None) -> tuple[float, list[str]]:
    target_blob = " ".join([target_text, " ".join(target_terms or [])]).lower()
    if not query_terms or not target_blob.strip():
        return 0.0, []
    matched = [term for term in query_terms if term and term in target_blob]
    target_unique = {str(term).strip().lower() for term in (target_terms or []) if str(term).strip()}
    if target_unique:
        matched.extend([term for term in query_terms if term in target_unique])
    matched = list(dict.fromkeys(matched))
    score = len(matched) / max(1.0, min(len(query_terms), 8))
    return round(min(1.0, score), 4), matched


def _channel_overlap(
    *,
    query: str,
    query_terms: list[str],
    target_text: str,
    target_terms: list[str] | None = None,
) -> tuple[float, list[str]]:
    lexical, lexical_terms = overlap_score(query, " ".join([target_text, " ".join(target_terms or [])]))
    term_score, term_matches = _term_overlap(query_terms, target_text, target_terms)
    score = max(lexical, term_score)
    return score, list(dict.fromkeys([*lexical_terms, *term_matches]))[:8]


def _channel_weights(cfg: dict[str, Any]) -> dict[str, float]:
    defaults = {
        "subtitle": 0.22,
        "semantic": 0.18,
        "action": 0.16,
        "emotion": 0.08,
        "character": 0.08,
        "visual": 0.20,
        "quality": 0.05,
        "motion": 0.03,
    }
    raw = cfg.get("channel_weights")
    if isinstance(raw, dict):
        defaults.update({str(key): float(value) for key, value in raw.items() if isinstance(value, (int, float))})
    return defaults


def _vector_bonus(
    segment: Segment,
    unit: ScriptActionUnit | None,
    vector: FilmSceneVector | None,
) -> tuple[float, list[str], dict[str, float]]:
    if not vector:
        return 0.0, [], {"visual": 0.0, "quality": 0.0, "motion": 0.0}
    query = _query_text(segment, unit)
    visual, visual_matches = overlap_score(query, " ".join(vector.visual_terms))
    try:
        quality = float(vector.quality_score or 0.0)
    except Exception:
        quality = 0.0
    try:
        motion = float(vector.motion_score or 0.0)
    except Exception:
        motion = 0.0
    purpose = ((unit.purpose if unit else segment.purpose) or "").lower()
    wants_motion = purpose in {"hook", "reveal", "counter", "payoff"} or any(
        token in (unit.text if unit else segment.text)
        for token in ("崩", "杀", "逃", "撞", "爆", "冲突", "争吵", "失控", "反转")
    )
    visual_score = min(0.12, visual * 0.16)
    quality_score = min(0.08, max(0.0, quality) * 0.08)
    motion_score = min(0.07 if wants_motion else 0.035, max(0.0, motion) * (0.12 if wants_motion else 0.06))
    matched = [f"visual:{term}" for term in visual_matches[:6]]
    parts = {
        "visual": round(visual_score, 4),
        "quality": round(quality_score, 4),
        "motion": round(motion_score, 4),
    }
    return visual_score + quality_score + motion_score, matched, parts


def _unit_duration_seconds(segment: Segment, unit: ScriptActionUnit | None, *, unit_count: int = 1) -> float:
    if unit and unit.duration_ms > 0:
        return max(0.35, float(unit.duration_ms) / 1000.0)
    if segment.estimated_duration > 0:
        return max(0.35, float(segment.estimated_duration) / max(1, unit_count))
    return max(1.2, len((unit.text if unit else segment.text) or "") / 5.0)


def _visual_key(scene: FilmSemanticScene, vector: FilmSceneVector | None) -> str:
    if vector and vector.visual_terms:
        return "terms:" + ",".join(vector.visual_terms[:4])
    if scene.visual_terms:
        return "terms:" + ",".join(scene.visual_terms[:4])
    return f"scene:{scene.scene_id}"


def _clip_window(
    scene: FilmSemanticScene,
    source_duration: float,
    *,
    target_seconds: float,
    max_seconds: float,
    min_seconds: float,
    margin_seconds: float,
) -> tuple[float, float, list[str]]:
    scene_duration = max(0.4, scene.end - scene.start)
    desired = max(min_seconds, target_seconds + margin_seconds)
    duration = min(max_seconds, max(min_seconds, desired), max(0.4, source_duration))
    flags: list[str] = []
    if scene_duration + 0.05 < duration:
        flags.append("expanded_beyond_semantic_scene")
    if duration + 0.05 < target_seconds:
        flags.append("clip_short_for_action_unit")
    if duration >= max_seconds - 0.01 and target_seconds + margin_seconds > max_seconds:
        flags.append("max_single_clip_cap")
    if scene.role in {"conflict", "reveal"}:
        center = scene.start + scene_duration * 0.48
    else:
        center = scene.start + scene_duration * 0.42
    start = max(0.0, center - duration / 2)
    end = min(source_duration, start + duration)
    start = max(0.0, end - duration)
    return round(start, 2), round(end, 2), flags


def _channel_scores(
    segment: Segment,
    unit: ScriptActionUnit | None,
    scene: FilmSemanticScene,
    vector: FilmSceneVector | None,
) -> tuple[dict[str, float], dict[str, list[str]]]:
    query = _query_text(segment, unit)
    query_terms = _content_terms(segment, unit)
    channels: dict[str, float] = {}
    matches: dict[str, list[str]] = {}

    subtitle_score, subtitle_matches = _channel_overlap(
        query=query,
        query_terms=query_terms,
        target_text=scene.subtitle_text,
        target_terms=scene.keywords,
    )
    channels["subtitle"] = subtitle_score
    matches["subtitle"] = subtitle_matches

    semantic_score, semantic_matches = _channel_overlap(
        query=query,
        query_terms=query_terms,
        target_text=" ".join([scene.summary, " ".join(scene.keywords)]),
        target_terms=scene.keywords,
    )
    channels["semantic"] = semantic_score
    matches["semantic"] = semantic_matches

    action_score, action_matches = _channel_overlap(
        query=query,
        query_terms=query_terms,
        target_text=" ".join([scene.summary, scene.subtitle_text]),
        target_terms=[*scene.actions, *scene.keywords],
    )
    channels["action"] = action_score
    matches["action"] = action_matches

    emotion_score, emotion_matches = _channel_overlap(
        query=query,
        query_terms=query_terms,
        target_text=" ".join([scene.summary, scene.subtitle_text]),
        target_terms=scene.emotions,
    )
    channels["emotion"] = emotion_score
    matches["emotion"] = emotion_matches

    character_score, character_matches = _channel_overlap(
        query=query,
        query_terms=query_terms,
        target_text=" ".join(scene.characters),
        target_terms=scene.characters,
    )
    channels["character"] = character_score
    matches["character"] = character_matches

    visual_terms = [*scene.visual_terms]
    visual_text = " ".join(scene.visual_terms)
    if vector:
        visual_terms.extend(vector.visual_terms)
        visual_text = " ".join([visual_text, vector.index_text, " ".join(vector.visual_terms)])
    visual_score, visual_matches = _channel_overlap(
        query=query,
        query_terms=query_terms,
        target_text=visual_text,
        target_terms=visual_terms,
    )
    channels["visual"] = visual_score
    matches["visual"] = visual_matches

    channels["quality"] = round(max(0.0, min(1.0, float(vector.quality_score if vector else 0.0))), 4)
    channels["motion"] = round(max(0.0, min(1.0, float(vector.motion_score if vector else 0.0) / 0.45)), 4)
    matches["quality"] = []
    matches["motion"] = []
    return channels, matches


def _required_channel_notes(
    segment: Segment,
    unit: ScriptActionUnit | None,
    channels: dict[str, float],
    cfg: dict[str, Any],
) -> tuple[list[str], list[str]]:
    threshold = float(cfg.get("channel_min_score", 0.035))
    content_channels = ["subtitle", "semantic", "action", "emotion", "character", "visual"]
    hits = [name for name in content_channels if channels.get(name, 0.0) >= threshold]
    required = [f"min_{int(cfg.get('min_channel_hits', 2))}_content_channels"]
    failed: list[str] = []
    if len(hits) < int(cfg.get("min_channel_hits", 2)):
        failed.append("weak_multimodal_channel_coverage")

    purpose = ((unit.purpose if unit else segment.purpose) or "").lower()
    query_text = _query_text(segment, unit)
    if purpose in {"hook", "reveal", "counter", "payoff"}:
        required.append("visual_or_action_or_emotion")
        if max(channels.get("visual", 0.0), channels.get("action", 0.0), channels.get("emotion", 0.0)) < threshold:
            failed.append("missing_visual_action_emotion")
    if any(token in query_text for token in ("说", "承认", "台词", "对白", "告诉", "confess", "says", "said")):
        required.append("subtitle")
        if channels.get("subtitle", 0.0) < threshold:
            failed.append("missing_subtitle_evidence")
    if any(token in query_text for token in ("画面", "镜头", "雨衣", "名片", "枪", "刀", "血", "card", "raincoat")):
        required.append("visual_or_semantic")
        if max(channels.get("visual", 0.0), channels.get("semantic", 0.0)) < threshold:
            failed.append("missing_visual_semantic_evidence")
    return list(dict.fromkeys(required)), list(dict.fromkeys(failed))


def _score_candidate(
    segment: Segment,
    unit: ScriptActionUnit | None,
    scene: FilmSemanticScene,
    vector: FilmSceneVector | None,
    cfg: dict[str, Any],
) -> tuple[float, list[str], dict[str, float], list[str], list[str]]:
    query = _query_text(segment, unit)
    lexical, matched = overlap_score(query, _scene_text(scene, vector))
    vector_score, vector_terms, vector_parts = _vector_bonus(segment, unit, vector)
    channels, channel_matches = _channel_scores(segment, unit, scene, vector)
    weights = _channel_weights(cfg)
    purpose = _purpose_bonus(segment, unit, scene)
    importance = max(0.0, min(1.0, scene.importance)) * 0.20
    # Keep the legacy mixed-text overlap as a small backstop, but make the
    # primary signal explicit: subtitles, scene semantics, action/emotion,
    # characters, visual terms, and clip quality/motion each get their own lane.
    channel_score = sum(channels.get(name, 0.0) * weight for name, weight in weights.items())
    score = lexical * 0.12 + channel_score + importance + purpose + vector_score * 0.35
    if any(scene.scene_id in material_id for material_id in segment.material_ids):
        score += 0.22
        matched.append("script_scene_hint")
    if unit and any(scene.scene_id in material_id for material_id in unit.material_ids):
        score += 0.18
        matched.append("unit_scene_hint")
    channel_terms = [
        f"{channel}:{term}"
        for channel, terms in channel_matches.items()
        for term in terms[:4]
    ]
    matched = list(dict.fromkeys([*matched, *vector_terms, *channel_terms]))
    parts = {
        "lexical": round(lexical * 0.12, 4),
        "importance": round(importance, 4),
        "purpose": round(purpose, 4),
        **vector_parts,
        "channel_total": round(channel_score, 4),
        **{f"channel_{name}": round(value, 4) for name, value in channels.items()},
    }
    required, failed = _required_channel_notes(segment, unit, channels, cfg)
    if failed:
        score -= 0.06 * len(failed)
    return round(max(0.0, min(1.0, score)), 4), matched[:18], parts, required, failed


def _rank_scene_candidates(
    *,
    segment: Segment,
    unit: ScriptActionUnit | None,
    unit_count: int,
    scenes: list[FilmSemanticScene],
    vectors: dict[str, FilmSceneVector],
    source_duration: float,
    cfg: dict[str, Any],
    hook_scene_id: str = "",
    segment_index: int = 0,
) -> list[_Candidate]:
    target_seconds = _unit_duration_seconds(segment, unit, unit_count=unit_count)
    ranked: list[_Candidate] = []
    for scene in scenes:
        vector = vectors.get(scene.scene_id)
        score, matched, parts, required_channels, failed_channels = _score_candidate(segment, unit, scene, vector, cfg)
        if segment_index == 0 and scene.scene_id == hook_scene_id:
            score = min(1.0, score + 0.35)
            matched.append("hook_candidate")
        start, end, flags = _clip_window(
            scene,
            source_duration,
            target_seconds=target_seconds,
            max_seconds=max(1.0, float(_film_cfg_from_selector_cfg(cfg).get("max_single_clip_seconds", 8.0))),
            min_seconds=max(0.4, float(cfg.get("min_clip_seconds", 1.4))),
            margin_seconds=max(0.0, float(cfg.get("rhythm_margin_seconds", 0.35))),
        )
        if not scene.subtitle_text:
            flags.append("scene_only_no_subtitle")
        if score < float(cfg.get("min_match_score", 0.22)):
            flags.append("low_semantic_match")
        if failed_channels:
            flags.append("weak_multimodal_match")
        if unit:
            matched.append(f"action_unit:{unit.purpose}")
        ranked.append(
            _Candidate(
                scene=scene,
                vector=vector,
                score=round(score, 4),
                matched_terms=list(dict.fromkeys(matched))[:16],
                start=start,
                end=end,
                visual_key=_visual_key(scene, vector),
                risk_flags=list(dict.fromkeys(flags)),
                score_parts=parts,
                required_channels=required_channels,
                failed_channels=failed_channels,
            )
        )
    ranked.sort(key=lambda item: item.score, reverse=True)
    return ranked


def _film_cfg_from_selector_cfg(selector_cfg: dict[str, Any]) -> dict[str, Any]:
    # ``_rank_scene_candidates`` gets the compact selector config. Keep the
    # legacy name available without threading the whole state through every
    # scoring helper.
    return dict(selector_cfg.get("_film_cfg") or {})


def _window_overlap(left: tuple[float, float], right: tuple[float, float]) -> float:
    return max(0.0, min(left[1], right[1]) - max(left[0], right[0]))


def _overlap_ratio(left: tuple[float, float], right: tuple[float, float]) -> float:
    overlap = _window_overlap(left, right)
    if overlap <= 0:
        return 0.0
    short = max(0.01, min(left[1] - left[0], right[1] - right[0]))
    return overlap / short


def _candidate_allowed(
    candidate: _Candidate,
    *,
    scene_reuse: Counter[str],
    visual_reuse: Counter[str],
    selected_windows: list[tuple[str, float, float]],
    last_scene_id: str,
    cfg: dict[str, Any],
    strict: bool,
) -> tuple[bool, list[str]]:
    notes: list[str] = []
    scene_id = candidate.scene.scene_id
    max_scene_reuse = max(1, int(cfg.get("max_reuse_per_source_scene", 1)))
    max_visual_reuse = max(1, int(cfg.get("max_reuse_per_visual_signature", 2)))
    if scene_reuse[scene_id] >= max_scene_reuse:
        notes.append("source_scene_reuse_limit")
        if strict:
            return False, notes
    if visual_reuse[candidate.visual_key] >= max_visual_reuse:
        notes.append("visual_signature_reuse_limit")
        if strict:
            return False, notes
    if strict and bool(cfg.get("avoid_adjacent_same_scene", True)) and last_scene_id == scene_id:
        notes.append("adjacent_same_scene")
        return False, notes
    if strict and bool(cfg.get("enforce_required_channels", False)) and candidate.failed_channels:
        notes.extend(candidate.failed_channels)
        return False, notes
    tolerance = float(cfg.get("overlap_tolerance_seconds", 0.45))
    max_ratio = float(cfg.get("max_window_overlap_ratio", 0.35))
    for source_path, start, end in selected_windows:
        if source_path and candidate.start >= 0:
            overlap_seconds = _window_overlap((candidate.start, candidate.end), (start, end))
            overlap_ratio = _overlap_ratio((candidate.start, candidate.end), (start, end))
            if overlap_seconds > tolerance and overlap_ratio > max_ratio:
                notes.append("time_window_overlap")
                if strict:
                    return False, notes
    return True, notes


def _limit_units(units: list[ScriptActionUnit], cfg: dict[str, Any]) -> tuple[list[ScriptActionUnit], bool]:
    max_units = int(cfg.get("max_shots_per_segment", 3))
    units = sorted(units, key=lambda item: item.order)
    if max_units <= 0 or len(units) <= max_units:
        return units, False
    return units[:max_units], True


def _teaser_clip_limit(teaser: FilmTeaserHookCandidate, film_cfg: dict[str, Any], max_single: float) -> float:
    flags = set(teaser.risk_flags or [])
    matched = set(teaser.matched_terms or [])
    teaser_cfg = dict(film_cfg.get("teaser_hook") or {})
    if teaser.hook_channel == "visual" and "complete_visual_beat" in flags:
        return max(max_single, float(film_cfg.get("max_visual_teaser_seconds", 42.0)))
    if teaser.hook_channel == "dialogue" and "complete_dialogue_beat" in matched and "mid_speech_cut_risk" not in flags:
        return max(max_single, float(teaser_cfg.get("max_dialogue_teaser_seconds", teaser_cfg.get("max_seconds", max_single))))
    if teaser.hook_channel == "visual":
        return max(max_single, float(film_cfg.get("max_visual_hook_seconds", max_single)))
    return max_single


def _teaser_binding(
    *,
    teaser: FilmTeaserHookCandidate,
    index: FilmIndex,
    segment: Segment,
    binding_index: int,
    film_cfg: dict[str, Any],
    unit: ScriptActionUnit | None,
) -> FilmClipBinding:
    max_single = max(1.0, float(film_cfg.get("max_single_clip_seconds", 8.0)))
    teaser_limit = _teaser_clip_limit(teaser, film_cfg, max_single)
    teaser_end = min(index.source.duration, teaser.end, teaser.start + teaser_limit)
    flags = list(teaser.risk_flags)
    if teaser_end < teaser.end - 0.01:
        flags.append("teaser_clip_cap")
    elif teaser.duration >= max_single - 0.01 and teaser_limit <= max_single + 0.01:
        flags.append("max_single_clip_cap")
    return FilmClipBinding(
        binding_id=f"binding_{binding_index:04d}",
        segment_id=segment.seg_id,
        beat_id=teaser.source_scene_id or teaser.teaser_id,
        source_path=teaser.source_path or index.source.path,
        start=round(teaser.start, 2),
        end=round(teaser_end, 2),
        reason=f"teaser_hook {teaser.hook_type}: {teaser.reason}",
        risk_flags=list(dict.fromkeys(flags)),
        source_scene_id=teaser.source_scene_id,
        match_score=teaser.score,
        matched_terms=["teaser_hook", teaser.hook_type, *teaser.matched_terms[:8]],
        source_audio_policy=teaser.source_audio_policy,
        source_audio_db_below_voice=teaser.source_audio_db_below_voice,
        script_action_unit_id=unit.unit_id if unit else "",
        script_action_unit_order=unit.order if unit else 0,
        script_action_unit_text=unit.text if unit else "",
        script_action_unit_duration=_unit_duration_seconds(segment, unit),
        visual_diversity_key=f"teaser:{teaser.source_scene_id or teaser.teaser_id}",
        selection_pass="teaser_hook",
        channel_scores={"teaser_score": round(float(teaser.score or 0.0), 4)},
        required_channels=["complete_teaser_beat"],
        failed_channels=["mid_speech_cut_risk"] if "mid_speech_cut_risk" in flags else [],
    )


def _candidate_report(candidate: _Candidate) -> dict[str, Any]:
    return {
        "scene_id": candidate.scene.scene_id,
        "start": candidate.start,
        "end": candidate.end,
        "score": candidate.score,
        "matched_terms": candidate.matched_terms,
        "risk_flags": candidate.risk_flags,
        "score_parts": candidate.score_parts,
        "required_channels": candidate.required_channels,
        "failed_channels": candidate.failed_channels,
        "summary": candidate.scene.summary,
    }


def _rhythm_timeline_issues(bindings: list[FilmClipBinding], cfg: dict[str, Any]) -> list[dict[str, Any]]:
    max_without_change = max(8.0, float(cfg.get("max_seconds_without_visual_change", 24.0)))
    max_same_scene = max(3.0, float(cfg.get("max_consecutive_same_scene_seconds", 9.0)))
    issues: list[dict[str, Any]] = []
    timeline_seconds = 0.0
    last_visual_key = ""
    last_scene_id = ""
    visual_change_at = 0.0
    same_scene_started_at = 0.0

    for binding in bindings:
        display_duration = binding.script_action_unit_duration if binding.script_action_unit_duration > 0 else binding.duration
        display_duration = max(0.1, float(display_duration or 0.0))
        visual_key = binding.visual_diversity_key or binding.source_scene_id or binding.binding_id
        scene_id = binding.source_scene_id or binding.beat_id
        if visual_key != last_visual_key:
            visual_change_at = timeline_seconds
            last_visual_key = visual_key
        elif timeline_seconds + display_duration - visual_change_at > max_without_change:
            issues.append(
                {
                    "binding_id": binding.binding_id,
                    "segment_id": binding.segment_id,
                    "type": "long_without_visual_change",
                    "seconds": round(timeline_seconds + display_duration - visual_change_at, 3),
                    "visual_key": visual_key,
                }
            )

        if scene_id != last_scene_id:
            same_scene_started_at = timeline_seconds
            last_scene_id = scene_id
        elif timeline_seconds + display_duration - same_scene_started_at > max_same_scene:
            issues.append(
                {
                    "binding_id": binding.binding_id,
                    "segment_id": binding.segment_id,
                    "type": "long_consecutive_same_source_scene",
                    "seconds": round(timeline_seconds + display_duration - same_scene_started_at, 3),
                    "source_scene_id": scene_id,
                }
            )

        timeline_seconds += display_duration
    return issues


def build_auto_clip_selection(state: PipiState) -> tuple[list[FilmClipBinding], dict[str, Any]]:
    if not state.final_script:
        return [], {"version": "film_auto_clip_selector_v1", "error": "missing_final_script"}
    index = _index_from_state(state)
    scenes = _semantic_scenes(state)
    if not index or not scenes:
        fallback = build_sequential_bindings(state)
        return fallback, {
            "version": "film_auto_clip_selector_v1",
            "fallback": "sequential_film_clip_binder",
            "bindings": len(fallback),
            "reason": "missing_film_index_or_semantic_scenes",
        }

    film_cfg = _film_cfg(state)
    cfg = _selector_cfg(state)
    cfg["_film_cfg"] = film_cfg
    vectors = _scene_vectors(state)
    if not state.action_units:
        refresh_script_action_units(state, stage="film_auto_clip_selector_prevoice", add_decision=False)
    units_by_segment = action_units_by_segment(state.action_units)
    hooks = _hooks(state)
    hook_scene_id = hooks[0].scene_id if hooks else ""
    teaser = _teaser_hook(state)

    bindings: list[FilmClipBinding] = []
    segment_reports: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    scene_reuse: Counter[str] = Counter()
    visual_reuse: Counter[str] = Counter()
    selected_windows: list[tuple[str, float, float]] = []
    last_scene_id = ""
    binding_index = 1

    for segment_index, segment in enumerate(state.final_script.segments):
        raw_units = units_by_segment.get(segment.seg_id) if cfg.get("action_unit_matching", True) else []
        selected_units, truncated = _limit_units(raw_units or [], cfg)
        unit_slots: list[ScriptActionUnit | None] = selected_units or [None]
        segment_report: dict[str, Any] = {
            "segment_id": segment.seg_id,
            "segment_order": segment.order,
            "segment_purpose": segment.purpose,
            "segment_text": segment.text,
            "action_units_total": len(raw_units or []),
            "action_units_selected": len([unit for unit in unit_slots if unit is not None]),
            "action_units_truncated": truncated,
            "selections": [],
        }

        if segment_index == 0 and teaser:
            teaser_unit = unit_slots[0] if unit_slots and unit_slots[0] else None
            binding = _teaser_binding(
                teaser=teaser,
                index=index,
                segment=segment,
                binding_index=binding_index,
                film_cfg=film_cfg,
                unit=teaser_unit,
            )
            bindings.append(binding)
            binding_index += 1
            if binding.source_scene_id:
                scene_reuse[binding.source_scene_id] += 1
                last_scene_id = binding.source_scene_id
            visual_reuse[binding.visual_diversity_key] += 1
            selected_windows.append((binding.source_path, binding.start, binding.end))
            segment_report["selections"].append(
                {
                    "binding_id": binding.binding_id,
                    "selection_pass": binding.selection_pass,
                    "source_scene_id": binding.source_scene_id,
                    "start": binding.start,
                    "end": binding.end,
                    "duration": binding.duration,
                    "risk_flags": binding.risk_flags,
                    "matched_terms": binding.matched_terms,
                }
            )
            segment_reports.append(segment_report)
            continue

        for unit in unit_slots:
            ranked = _rank_scene_candidates(
                segment=segment,
                unit=unit,
                unit_count=len(unit_slots),
                scenes=scenes,
                vectors=vectors,
                source_duration=index.source.duration,
                cfg=cfg,
                hook_scene_id=hook_scene_id,
                segment_index=segment_index,
            )
            candidate = None
            relaxed_notes: list[str] = []
            for item in ranked:
                ok, notes = _candidate_allowed(
                    item,
                    scene_reuse=scene_reuse,
                    visual_reuse=visual_reuse,
                    selected_windows=selected_windows,
                    last_scene_id=last_scene_id,
                    cfg=cfg,
                    strict=True,
                )
                if ok:
                    candidate = item
                    break
                relaxed_notes = notes
            if candidate is None and ranked and cfg.get("fallback_allow_relaxed_dedupe", True):
                candidate = ranked[0]
                _, relaxed_notes = _candidate_allowed(
                    candidate,
                    scene_reuse=scene_reuse,
                    visual_reuse=visual_reuse,
                    selected_windows=selected_windows,
                    last_scene_id=last_scene_id,
                    cfg=cfg,
                    strict=False,
                )
                if relaxed_notes:
                    candidate.risk_flags.extend([f"dedupe_relaxed:{note}" for note in relaxed_notes])
                    warnings.append(
                        {
                            "segment_id": segment.seg_id,
                            "script_action_unit_id": unit.unit_id if unit else "",
                            "type": "relaxed_dedupe",
                            "notes": relaxed_notes,
                        }
                    )
            if candidate is None:
                warnings.append(
                    {
                        "segment_id": segment.seg_id,
                        "script_action_unit_id": unit.unit_id if unit else "",
                        "type": "unbound_action_unit",
                    }
                )
                continue

            target_duration = _unit_duration_seconds(segment, unit, unit_count=len(unit_slots))
            risk_flags = list(dict.fromkeys(candidate.risk_flags))
            if candidate.duration + 0.05 < target_duration:
                risk_flags.append("clip_short_for_action_unit")
            binding = FilmClipBinding(
                binding_id=f"binding_{binding_index:04d}",
                segment_id=segment.seg_id,
                beat_id=candidate.scene.scene_id,
                source_path=index.source.path,
                start=candidate.start,
                end=candidate.end,
                reason=(
                    f"auto_semantic {segment.purpose}"
                    f"{'/' + unit.purpose if unit else ''} -> "
                    f"{candidate.scene.stage}/{candidate.scene.role}: {candidate.scene.summary}"
                ),
                risk_flags=risk_flags,
                source_scene_id=candidate.scene.scene_id,
                match_score=candidate.score,
                matched_terms=candidate.matched_terms,
                script_action_unit_id=unit.unit_id if unit else "",
                script_action_unit_order=unit.order if unit else 0,
                script_action_unit_text=unit.text if unit else "",
                script_action_unit_duration=round(target_duration, 3),
                visual_diversity_key=candidate.visual_key,
                selection_pass="action_unit_semantic" if unit else "segment_semantic",
                channel_scores={
                    key.removeprefix("channel_"): value
                    for key, value in candidate.score_parts.items()
                    if key.startswith("channel_")
                },
                required_channels=candidate.required_channels,
                failed_channels=candidate.failed_channels,
            )
            bindings.append(binding)
            binding_index += 1
            scene_reuse[candidate.scene.scene_id] += 1
            visual_reuse[candidate.visual_key] += 1
            selected_windows.append((binding.source_path, binding.start, binding.end))
            last_scene_id = candidate.scene.scene_id
            segment_report["selections"].append(
                {
                    "binding_id": binding.binding_id,
                    "selection_pass": binding.selection_pass,
                    "script_action_unit_id": binding.script_action_unit_id,
                    "script_action_unit_text": binding.script_action_unit_text,
                    "target_duration": binding.script_action_unit_duration,
                    "source_scene_id": binding.source_scene_id,
                    "start": binding.start,
                    "end": binding.end,
                    "duration": binding.duration,
                    "match_score": binding.match_score,
                    "matched_terms": binding.matched_terms,
                    "risk_flags": binding.risk_flags,
                    "channel_scores": binding.channel_scores,
                    "required_channels": binding.required_channels,
                    "failed_channels": binding.failed_channels,
                    "top_candidates": [
                        _candidate_report(item)
                        for item in ranked[: max(1, int(cfg.get("report_top_k", 5)))]
                    ],
                }
            )
        segment_reports.append(segment_report)

    if not bindings:
        fallback = build_sequential_bindings(state)
        return fallback, {
            "version": "film_auto_clip_selector_v1",
            "fallback": "sequential_film_clip_binder",
            "bindings": len(fallback),
            "reason": "no_auto_bindings_selected",
            "segments": segment_reports,
            "warnings": warnings,
        }

    rhythm_issues = [
        {
            "binding_id": binding.binding_id,
            "segment_id": binding.segment_id,
            "script_action_unit_id": binding.script_action_unit_id,
            "target_duration": binding.script_action_unit_duration,
            "clip_duration": round(binding.duration, 3),
            "risk_flags": binding.risk_flags,
        }
        for binding in bindings
        if "clip_short_for_action_unit" in binding.risk_flags
    ]
    rhythm_timeline_issues = _rhythm_timeline_issues(bindings, cfg)
    notes_by_binding: dict[str, list[str]] = {}
    for issue in rhythm_timeline_issues:
        binding_id = str(issue.get("binding_id") or "")
        if not binding_id:
            continue
        notes_by_binding.setdefault(binding_id, []).append(str(issue.get("type") or "rhythm_issue"))
    for binding in bindings:
        if notes := notes_by_binding.get(binding.binding_id):
            binding.rhythm_notes = list(dict.fromkeys([*binding.rhythm_notes, *notes]))
    report = {
        "version": "film_auto_clip_selector_v1",
        "strategy": "script_action_units_to_semantic_scenes_with_dedupe_and_rhythm_guard",
        "bindings": len(bindings),
        "segments": segment_reports,
        "warnings": warnings,
        "metrics": {
            "script_segments": len(state.final_script.segments),
            "action_units": len(state.action_units),
            "semantic_scenes": len(scenes),
            "scene_vectors": len(vectors),
            "unique_source_scenes": len({binding.source_scene_id for binding in bindings if binding.source_scene_id}),
            "unique_visual_signatures": len({binding.visual_diversity_key for binding in bindings if binding.visual_diversity_key}),
            "avg_match_score": round(sum(binding.match_score for binding in bindings) / max(1, len(bindings)), 4),
            "rhythm_issues": len(rhythm_issues) + len(rhythm_timeline_issues),
            "weak_multimodal_matches": sum(1 for binding in bindings if binding.failed_channels),
            "risk_flags": sorted({flag for binding in bindings for flag in binding.risk_flags}),
        },
        "rhythm_issues": rhythm_issues,
        "rhythm_timeline_issues": rhythm_timeline_issues,
    }
    return bindings, report


def run(state: PipiState) -> PipiState:
    bindings, report = build_auto_clip_selection(state)
    if not bindings:
        state.add_error(agent="film_auto_clip_selector", severity="error", message="没有可用的自动电影片段绑定")
        return state
    run_dir = _run_dir(state)
    path = run_dir / "clip_bindings.json"
    semantic_path = run_dir / "semantic_clip_bindings.json"
    report_path = run_dir / "auto_clip_selection_report.json"
    payload = [binding.model_dump() for binding in bindings]
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    semantic_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    state.story_package = dict(state.story_package or {})
    state.story_package["film_clip_bindings"] = payload
    state.story_package["film_clip_bindings_path"] = str(path)
    state.story_package["film_semantic_clip_bindings_path"] = str(semantic_path)
    state.story_package["film_auto_clip_selection_report"] = report
    state.story_package["film_auto_clip_selection_report_path"] = str(report_path)
    state.add_decision(
        agent="film_auto_clip_selector",
        decision_type="film_auto_clip_selection",
        chosen={
            "bindings": len(bindings),
            "segments": len(state.final_script.segments if state.final_script else []),
            "action_units": len(state.action_units),
            "avg_match_score": report.get("metrics", {}).get("avg_match_score"),
            "rhythm_issues": report.get("metrics", {}).get("rhythm_issues"),
            "risk_flags": report.get("metrics", {}).get("risk_flags", []),
            "path": str(path),
            "report_path": str(report_path),
        },
        rationale="按 action-unit 级语义匹配电影场景，并在渲染前完成去重和节奏校验。",
        confidence=0.84,
    )
    return state
