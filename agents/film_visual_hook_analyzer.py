"""Visual hook analyzer for film_explainer.

This node finds opening candidates that work because of image/audio tension,
not because the subtitle line itself is the hook.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core.film_schema import (
    FilmIndex,
    FilmSceneVector,
    FilmSemanticScene,
    FilmSubtitleCue,
    FilmTeaserHookCandidate,
    clean_subtitle_text,
)
from core.state import PipiState


VISUAL_ANCHORS = {
    "visual_violence_setup": (
        "raincoat",
        "axe",
        "knife",
        "gun",
        "blood",
        "hey paul",
        "is that a raincoat",
        "杀",
        "斧",
        "刀",
        "枪",
        "血",
        "雨衣",
    ),
    "visual_status_break": (
        "card",
        "watermark",
        "business card",
        "dorsia",
        "reservation",
        "名片",
        "水印",
        "预订",
    ),
    "visual_panic": (
        "help",
        "run",
        "scream",
        "stop it",
        "don't move",
        "don't shoot",
        "救命",
        "快跑",
        "尖叫",
        "别",
    ),
}

VISUAL_BRIDGES = {
    "visual_violence_setup": "他以为自己只是在听一首流行歌。下一秒，体面的华尔街彻底裂开。",
    "visual_status_break": "他什么都没说，但一张名片已经把他击穿。",
    "visual_panic": "这一秒之前，所有体面都还装得住。",
    "visual_peak": "真正的爆点，不在台词里，而在这一刻的画面失控。",
}
RETURN_TEXT = "故事要从纽约华尔街的一顿晚餐说起。"
VISUAL_VIOLENCE_BEAT_END_TERMS = ("stop it", "help", "scream", "住手", "救命", "尖叫")


def _run_dir(state: PipiState) -> Path:
    return state.to_run_dir(Path(state.config.get("data_dir", "./data")))


def _film_cfg(state: PipiState) -> dict[str, Any]:
    return dict(((state.config or {}).get("film_explainer") or {}))


def _visual_cfg(state: PipiState) -> dict[str, Any]:
    cfg = _film_cfg(state)
    out = dict(cfg.get("visual_hook_analyzer") or {})
    out.setdefault("enabled", True)
    out.setdefault("top_k", 8)
    out.setdefault("min_seconds", 3.5)
    out.setdefault("max_seconds", 9.0)
    out.setdefault("anchor_pre_roll_seconds", 2.0)
    out.setdefault("anchor_post_roll_seconds", 1.2)
    out.setdefault("complete_visual_violence_setup_seconds", 42.0)
    out.setdefault("visual_violence_setup_pre_roll_seconds", 0.8)
    out.setdefault("visual_violence_setup_post_roll_seconds", 0.8)
    out.setdefault("visual_violence_setup_gap_seconds", 2.4)
    out.setdefault("visual_violence_setup_min_follow_seconds", 8.0)
    out.setdefault("frame_samples", 4)
    out.setdefault("min_score", 0.42)
    out.setdefault("subtitle_anchor_enabled", True)
    out.setdefault("scene_vector_enabled", True)
    out.setdefault("full_scan_enabled", False)
    return out


def _index_from_state(state: PipiState) -> FilmIndex | None:
    payload = ((state.story_package or {}).get("film_index") or {})
    if not isinstance(payload, dict) or not payload:
        return None
    return FilmIndex.model_validate(payload)


def _semantic_scenes(state: PipiState) -> list[FilmSemanticScene]:
    rows = ((state.story_package or {}).get("film_semantic_scenes") or [])
    return [FilmSemanticScene.model_validate(row) for row in rows if isinstance(row, dict)]


def _scene_vectors(state: PipiState) -> list[FilmSceneVector]:
    rows = ((state.story_package or {}).get("film_scene_vectors") or [])
    return [FilmSceneVector.model_validate(row) for row in rows if isinstance(row, dict)]


def _cue_text_for_range(index: FilmIndex, start: float, end: float, *, limit: int = 220) -> str:
    parts = [cue.text for cue in index.subtitles if cue.end > start and cue.start < end]
    return clean_subtitle_text(" ".join(parts))[:limit]


def _anchor_type(text: str) -> tuple[str, list[str]]:
    lower = clean_subtitle_text(text).lower()
    for hook_type, terms in VISUAL_ANCHORS.items():
        matched = [term for term in terms if term in lower]
        if matched:
            return hook_type, matched
    return "visual_peak", []


def _scene_for_time(scenes: list[FilmSemanticScene], start: float, end: float) -> FilmSemanticScene | None:
    mid = (start + end) / 2.0
    for scene in scenes:
        if scene.start <= mid < scene.end:
            return scene
    return None


def _risk_flags(hook_type: str, text: str, cfg: dict[str, Any]) -> list[str]:
    lower = clean_subtitle_text(text).lower()
    flags: list[str] = []
    if hook_type == "visual_violence_setup":
        flags.extend(["visual_violence_setup", "pre_violence_safe_cut"])
    if any(term in lower for term in ["blood", "axe in the face", "chainsaw", "血", "肢解"]):
        flags.append("possible_gore")
    if "possible_gore" in flags and not bool(cfg.get("allow_gore_teaser", False)):
        flags.append("gore_needs_review")
    return flags


def _visual_metrics_from_features(features: dict[str, Any]) -> dict[str, float]:
    profile = dict(features.get("visual_profile") or {})
    if not profile and (features.get("visual_profiles") or []):
        profiles = [p for p in features.get("visual_profiles") or [] if isinstance(p, dict)]
        if profiles:
            profile = {
                key: sum(float(p.get(key) or 0.0) for p in profiles) / len(profiles)
                for key in ["brightness", "contrast", "saturation", "edge_density"]
            }
    return {
        "motion_score": round(float(features.get("scene_motion_score") or features.get("motion_score") or 0.0), 4),
        "quality_score": round(float(features.get("clip_quality_score") or features.get("quality_score") or 0.0), 4),
        "brightness": round(float(profile.get("brightness") or 0.0), 4),
        "contrast": round(float(profile.get("contrast") or 0.0), 4),
        "saturation": round(float(profile.get("saturation") or 0.0), 4),
        "edge_density": round(float(profile.get("edge_density") or 0.0), 4),
    }


def _score_visual(
    *,
    hook_type: str,
    metrics: dict[str, float],
    scene: FilmSemanticScene | None,
    matched_terms: list[str],
    duration: float,
    flags: list[str],
) -> float:
    motion = min(1.0, metrics.get("motion_score", 0.0) / 0.35)
    quality = min(1.0, metrics.get("quality_score", 0.0))
    contrast = min(1.0, metrics.get("contrast", 0.0) / 0.28)
    edge = min(1.0, metrics.get("edge_density", 0.0) / 0.18)
    score = 0.22 + motion * 0.30 + quality * 0.22 + contrast * 0.13 + edge * 0.08
    if 3.5 <= duration <= 9.5:
        score += 0.04
    if hook_type == "visual_violence_setup":
        score += 0.16
    elif hook_type == "visual_status_break":
        score += 0.09
    elif hook_type == "visual_panic":
        score += 0.11
    if matched_terms:
        score += min(0.08, len(matched_terms) * 0.025)
    if scene:
        score += scene.hook_score * 0.08 + scene.importance * 0.04
    if "complete_visual_beat" in flags:
        score += 0.05
    if "gore_needs_review" in flags:
        score -= 0.08
    return round(max(0.0, min(1.0, score)), 4)


def _cue_position(index: FilmIndex, cue: FilmSubtitleCue) -> int:
    for idx, item in enumerate(index.subtitles):
        if item.cue_id == cue.cue_id:
            return idx
    return 0


def _visual_violence_setup_window(index: FilmIndex, cue: FilmSubtitleCue, cfg: dict[str, Any]) -> tuple[float, float]:
    pre = float(cfg.get("visual_violence_setup_pre_roll_seconds", 0.8))
    post = float(cfg.get("visual_violence_setup_post_roll_seconds", 0.8))
    min_seconds = float(cfg.get("min_seconds", 3.5))
    max_seconds = float(cfg.get("complete_visual_violence_setup_seconds", 42.0))
    gap_seconds = float(cfg.get("visual_violence_setup_gap_seconds", 2.4))
    min_follow_seconds = float(cfg.get("visual_violence_setup_min_follow_seconds", 8.0))
    end_terms = tuple(str(term).lower() for term in cfg.get("visual_violence_end_terms", VISUAL_VIOLENCE_BEAT_END_TERMS))

    start = max(0.0, cue.start - pre)
    hard_end = min(index.source.duration, start + max_seconds)
    end = min(index.source.duration, cue.end + post)
    cue_idx = _cue_position(index, cue)
    explicit_end = None

    for following in index.subtitles[cue_idx:]:
        if following.start > hard_end:
            break
        lower = clean_subtitle_text(following.text).lower()
        if following.start > cue.start + 0.2 and any(term in lower for term in end_terms):
            explicit_end = min(index.source.duration, following.end + post)
            break

    if explicit_end is not None:
        end = explicit_end
    else:
        for following in index.subtitles[cue_idx:]:
            if following.start > hard_end:
                break
            if following.start > end + gap_seconds and end - start >= min_follow_seconds:
                break
            end = min(index.source.duration, following.end + post)

    if end - start < min_seconds:
        end = min(index.source.duration, start + min_seconds)
    if end - start > max_seconds:
        end = min(index.source.duration, start + max_seconds)
    return round(start, 2), round(end, 2)


def _window_for_anchor(index: FilmIndex, cue: FilmSubtitleCue, cfg: dict[str, Any], hook_type: str) -> tuple[float, float]:
    if hook_type == "visual_violence_setup":
        return _visual_violence_setup_window(index, cue, cfg)
    pre = float(cfg.get("anchor_pre_roll_seconds", 2.0))
    post = float(cfg.get("anchor_post_roll_seconds", 1.2))
    min_seconds = float(cfg.get("min_seconds", 3.5))
    max_seconds = float(cfg.get("max_seconds", 9.0))
    start = max(0.0, cue.start - pre)
    end = min(index.source.duration, cue.end + post)
    if end - start < min_seconds:
        end = min(index.source.duration, start + min_seconds)
    if end - start > max_seconds:
        end = start + max_seconds
    return round(start, 2), round(end, 2)


def _probe_visual_features(
    state: PipiState,
    index: FilmIndex,
    start: float,
    end: float,
    key: str,
    cfg: dict[str, Any],
) -> dict[str, Any]:
    source = Path(index.source.path).expanduser().resolve()
    if not source.exists():
        return {}
    try:
        from agents.material_indexer import _clip_visual_features, _extract_clip_frames
    except Exception:
        return {}
    frames_dir = _run_dir(state) / "visual_hook_analyzer" / "frames"
    frames = _extract_clip_frames(source, start, end, frames_dir, key, samples=int(cfg.get("frame_samples", 4)))
    return _clip_visual_features(frames, clip_embedding_enabled=False)


def _candidate(
    *,
    state: PipiState,
    index: FilmIndex,
    scenes: list[FilmSemanticScene],
    start: float,
    end: float,
    hook_type: str,
    matched_terms: list[str],
    evidence_text: str,
    features: dict[str, Any],
    source_scene_id: str,
    source_label: str,
) -> FilmTeaserHookCandidate:
    cfg = _visual_cfg(state)
    scene = _scene_for_time(scenes, start, end)
    metrics = _visual_metrics_from_features(features)
    flags = _risk_flags(hook_type, evidence_text, cfg)
    if hook_type == "visual_violence_setup" and end - start > float(cfg.get("max_seconds", 9.0)) + 0.5:
        flags = [flag for flag in flags if flag != "pre_violence_safe_cut"]
        flags.extend(["complete_visual_beat", "violence_needs_review"])
        if "complete_visual_beat" not in matched_terms:
            matched_terms = [*matched_terms, "complete_visual_beat"]
    score = _score_visual(
        hook_type=hook_type,
        metrics=metrics,
        scene=scene,
        matched_terms=matched_terms,
        duration=end - start,
        flags=flags,
    )
    if score < float(cfg.get("min_score", 0.42)):
        flags.append("visual_low_confidence")
    reason = "画面候选：运动强度、构图可用性、镜头张力和附近字幕锚点共同打分。"
    if hook_type == "visual_violence_setup":
        reason = "画面候选：使用暴力发生前的紧张铺垫，而不是直接用血腥落点。"
    return FilmTeaserHookCandidate(
        teaser_id="visual_hook_pending",
        hook_type=hook_type,
        hook_channel="visual",
        source_path=index.source.path,
        source_scene_id=source_scene_id,
        start=start,
        end=end,
        score=score,
        evidence_text=evidence_text,
        reason=f"{reason} source={source_label}",
        bridge_text=VISUAL_BRIDGES.get(hook_type, VISUAL_BRIDGES["visual_peak"]),
        return_text=RETURN_TEXT,
        risk_flags=flags,
        matched_terms=[*matched_terms[:8], source_label],
        visual_metrics=metrics,
        source_audio_policy="feature",
        source_audio_db_below_voice=0.0,
    )


def _candidates_from_scene_vectors(state: PipiState, index: FilmIndex, scenes: list[FilmSemanticScene]) -> list[FilmTeaserHookCandidate]:
    cfg = _visual_cfg(state)
    if not bool(cfg.get("scene_vector_enabled", True)):
        return []
    out: list[FilmTeaserHookCandidate] = []
    for vector in _scene_vectors(state):
        text = _cue_text_for_range(index, vector.start, vector.end)
        hook_type, matched = _anchor_type(" ".join([text, " ".join(vector.visual_terms)]))
        features = {
            "scene_motion_score": vector.motion_score,
            "clip_quality_score": vector.quality_score,
            "visual_profile": vector.visual_profile,
            "visual_terms": vector.visual_terms,
        }
        out.append(
            _candidate(
                state=state,
                index=index,
                scenes=scenes,
                start=round(vector.start, 2),
                end=round(vector.end, 2),
                hook_type=hook_type,
                matched_terms=matched,
                evidence_text=text,
                features=features,
                source_scene_id=vector.scene_id,
                source_label="scene_vector",
            )
        )
    return out


def _candidates_from_subtitle_anchors(state: PipiState, index: FilmIndex, scenes: list[FilmSemanticScene]) -> list[FilmTeaserHookCandidate]:
    cfg = _visual_cfg(state)
    if not bool(cfg.get("subtitle_anchor_enabled", True)):
        return []
    out: list[FilmTeaserHookCandidate] = []
    for cue in index.subtitles:
        hook_type, matched = _anchor_type(cue.text)
        if not matched:
            continue
        start, end = _window_for_anchor(index, cue, cfg, hook_type)
        features = _probe_visual_features(state, index, start, end, f"{cue.cue_id}_{hook_type}", cfg)
        text = _cue_text_for_range(index, start, end) or clean_subtitle_text(cue.text)
        out.append(
            _candidate(
                state=state,
                index=index,
                scenes=scenes,
                start=start,
                end=end,
                hook_type=hook_type,
                matched_terms=matched,
                evidence_text=text,
                features=features,
                source_scene_id=cue.cue_id,
                source_label="subtitle_visual_anchor",
            )
        )
    return out


def _dedupe(candidates: list[FilmTeaserHookCandidate], top_k: int) -> list[FilmTeaserHookCandidate]:
    ranked = sorted(candidates, key=lambda row: row.score, reverse=True)
    kept: list[FilmTeaserHookCandidate] = []
    for candidate in ranked:
        if "visual_low_confidence" in candidate.risk_flags:
            continue
        overlaps = False
        for existing in kept:
            overlap = max(0.0, min(candidate.end, existing.end) - max(candidate.start, existing.start))
            if overlap / max(0.5, min(candidate.duration, existing.duration)) >= 0.60:
                overlaps = True
                break
        if overlaps:
            continue
        kept.append(candidate.model_copy(update={"teaser_id": f"visual_hook_{len(kept)+1:03d}"}))
        if len(kept) >= top_k:
            break
    return kept


def build_visual_hook_candidates(state: PipiState) -> list[FilmTeaserHookCandidate]:
    index = _index_from_state(state)
    if not index:
        return []
    cfg = _visual_cfg(state)
    if not bool(cfg.get("enabled", True)):
        return []
    scenes = _semantic_scenes(state)
    candidates = [
        *_candidates_from_subtitle_anchors(state, index, scenes),
        *_candidates_from_scene_vectors(state, index, scenes),
    ]
    return _dedupe(candidates, max(1, int(cfg.get("top_k", 8))))


def run(state: PipiState) -> PipiState:
    candidates = build_visual_hook_candidates(state)
    run_dir = _run_dir(state)
    path = run_dir / "visual_hook_candidates.json"
    payload = [row.model_dump() for row in candidates]
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    state.story_package = dict(state.story_package or {})
    state.story_package["film_visual_hook_candidates"] = payload
    state.story_package["film_visual_hook_candidates_path"] = str(path)
    state.add_decision(
        agent="film_visual_hook_analyzer",
        decision_type="film_visual_hook_candidates",
        chosen={
            "candidates": len(candidates),
            "top": candidates[0].model_dump() if candidates else None,
            "path": str(path),
        },
        rationale="补充只靠字幕找不到的画面爆点：运动强度、构图质量、镜头张力和字幕锚点融合评分。",
        confidence=0.78 if candidates else 0.25,
    )
    return state
