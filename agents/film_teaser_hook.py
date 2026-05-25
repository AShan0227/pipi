"""Select and preview original-sound teaser hooks for film explainers."""
from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.film_schema import (
    FilmHookCandidate,
    FilmIndex,
    FilmSceneVector,
    FilmSemanticScene,
    FilmSubtitleCue,
    FilmTeaserHookCandidate,
    FilmTeaserHookReport,
    clean_subtitle_text,
)
from core.state import PipiState


@dataclass(frozen=True)
class HookSpec:
    hook_type: str
    terms: tuple[str, ...]
    base_score: float
    bridge_text: str
    reason: str


HOOK_SPECS = (
    HookSpec(
        "confession",
        (
            "i've killed",
            "i killed",
            "killed a lot",
            "killed maybe",
            "confession",
            "我杀",
            "我杀了",
            "坦白",
            "忏悔",
        ),
        0.76,
        "他终于承认自己杀了很多人。但最恐怖的是，根本没人相信。",
        "犯罪自白能立刻抬高悬念，并反向提出影片主题。",
    ),
    HookSpec(
        "denial",
        (
            "dinner with paul allen",
            "twice in london",
            "you're my lawyer",
            "if you recognize me",
            "not davis",
            "没人相信",
            "律师",
            "伦敦",
            "认错人",
        ),
        0.72,
        "他说自己杀了人，可这个世界只当成一场误会。",
        "否认与错认能制造强反差，让观众想知道真相为什么失效。",
    ),
    HookSpec(
        "status_collapse",
        (
            "paul allen's card",
            "business card",
            "new card",
            "watermark",
            "名片",
            "水印",
        ),
        0.70,
        "一张名片，能把一个华尔街精英逼到崩溃。",
        "地位竞争被压缩成一个物件，短、怪、好懂，适合开头。",
    ),
    HookSpec(
        "identity_void",
        (
            "i simply am not there",
            "no real me",
            "idea of patrick bateman",
            "mask of sanity",
            "我并不存在",
            "没有真正的我",
            "面具",
        ),
        0.67,
        "他说自己并不存在。这个念头，才是整部片最冷的地方。",
        "人物自我否定直指主题，适合做心理向开场。",
    ),
    HookSpec(
        "mystery",
        (
            "disappearance",
            "people just disappear",
            "answering machine",
            "went to london",
            "失踪",
            "消失",
            "电话留言",
        ),
        0.61,
        "一个人失踪了，但所有人都像没看见。",
        "悬案入口清楚，适合从疑点回到剧情开端。",
    ),
    HookSpec(
        "threat",
        (
            "axe",
            "blood",
            "kill you",
            "chainsaw",
            "murder",
            "杀了你",
            "斧头",
            "血",
            "追杀",
        ),
        0.58,
        "他的体面，只差一步就会裂开。",
        "危险动作能抓注意力，但需要避开过度血腥画面。",
    ),
)

VIOLENCE_TERMS = ("kill", "killed", "murder", "axe", "blood", "chainsaw", "杀", "血", "斧")
GORE_TERMS = ("axe in the face", "chainsaw", "blood", "guts", "face", "斧头", "血腥", "肢解")
RETURN_TEXT = "故事要从纽约华尔街的一顿晚餐说起。"
CONTINUATION_STARTERS = (
    "and ",
    "but ",
    "or ",
    "so ",
    "then ",
    "because ",
    "some ",
    "my ",
    "uh",
    "以及",
    "还有",
    "然后",
    "而且",
    "但是",
)
HOOK_PRIORITY = {
    "confession": 6,
    "denial": 5,
    "status_collapse": 4,
    "identity_void": 3,
    "mystery": 2,
    "threat": 1,
    "visual_violence_setup": 6,
    "visual_panic": 5,
    "visual_status_break": 4,
    "visual_peak": 3,
}


def _run_dir(state: PipiState) -> Path:
    return state.to_run_dir(Path(state.config.get("data_dir", "./data")))


def _film_cfg(state: PipiState) -> dict[str, Any]:
    return dict((state.config or {}).get("film_explainer") or {})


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
    vectors = [FilmSceneVector.model_validate(row) for row in rows if isinstance(row, dict)]
    return {row.scene_id: row for row in vectors}


def _legacy_hooks(state: PipiState) -> list[FilmHookCandidate]:
    rows = ((state.story_package or {}).get("film_hook_candidates") or [])
    return [FilmHookCandidate.model_validate(row) for row in rows if isinstance(row, dict)]


def _visual_hooks(state: PipiState) -> list[FilmTeaserHookCandidate]:
    rows = ((state.story_package or {}).get("film_visual_hook_candidates") or [])
    return [FilmTeaserHookCandidate.model_validate(row) for row in rows if isinstance(row, dict)]


def _contains_term(text_lower: str, term: str) -> bool:
    term_lower = term.lower()
    if not term_lower:
        return False
    if re.fullmatch(r"[a-z0-9_+-]+", term_lower):
        return bool(re.search(rf"\b{re.escape(term_lower)}\b", text_lower))
    return term_lower in text_lower


def _matched_terms(text: str, spec: HookSpec) -> list[str]:
    lower = text.lower()
    return [term for term in spec.terms if _contains_term(lower, term)]


def _risk_flags(text: str, scene: FilmSemanticScene | None) -> list[str]:
    lower = text.lower()
    flags: list[str] = []
    if any(term in lower for term in VIOLENCE_TERMS):
        flags.append("violence_dialogue")
    if any(term in lower for term in GORE_TERMS):
        flags.append("gore_dialogue")
    if scene and scene.spoiler_level == "high":
        flags.append("high_spoiler")
    return flags


def _looks_like_continuation(text: str) -> bool:
    clean = clean_subtitle_text(text).strip()
    if not clean:
        return False
    lower = clean.lower()
    return lower.startswith(CONTINUATION_STARTERS)


def _ends_open(text: str) -> bool:
    clean = clean_subtitle_text(text).strip()
    return bool(clean) and clean[-1] in {",", "，", "、", ":", "：", "-", "—"}


def _scene_for_time(scenes: list[FilmSemanticScene], start: float, end: float) -> FilmSemanticScene | None:
    if not scenes:
        return None
    mid = (start + end) / 2.0
    for scene in scenes:
        if scene.start <= mid < scene.end:
            return scene
    best: tuple[float, FilmSemanticScene] | None = None
    for scene in scenes:
        overlap = max(0.0, min(end, scene.end) - max(start, scene.start))
        if overlap > 0 and (best is None or overlap > best[0]):
            best = (overlap, scene)
    return best[1] if best else None


def _index_scene_id_for_time(index: FilmIndex, start: float, end: float) -> str:
    mid = (start + end) / 2.0
    for scene in index.scenes:
        if scene.start <= mid < scene.end:
            return scene.scene_id
    best: tuple[float, str] | None = None
    for scene in index.scenes:
        overlap = max(0.0, min(end, scene.end) - max(start, scene.start))
        if overlap > 0 and (best is None or overlap > best[0]):
            best = (overlap, scene.scene_id)
    return best[1] if best else ""


def _clip_window(
    cue: FilmSubtitleCue,
    source_duration: float,
    cfg: dict[str, Any],
    *,
    cluster_start: float | None = None,
    cluster_end: float | None = None,
    next_cue_start: float | None = None,
) -> tuple[float, float]:
    min_seconds = max(1.0, float(cfg.get("min_seconds", 4.2)))
    max_seconds = max(min_seconds, float(cfg.get("max_seconds", 10.5)))
    pre = max(0.0, float(cfg.get("pre_roll_seconds", 0.35)))
    post = max(0.0, float(cfg.get("post_roll_seconds", 0.85)))
    source_tail = max(post, float(cfg.get("source_tail_seconds", 1.65)))
    start = max(0.0, float(cluster_start if cluster_start is not None else cue.start) - pre)
    cluster_end_value = float(cluster_end if cluster_end is not None else cue.end)
    raw_end = cluster_end_value + source_tail
    if next_cue_start is not None:
        gap_before_next = next_cue_start - cluster_end_value
        if gap_before_next <= 0.25:
            raw_end = min(raw_end, cluster_end_value + 0.22)
        elif gap_before_next >= 0.45:
            raw_end = min(raw_end, next_cue_start - 0.16)
    end = min(source_duration, raw_end)
    if end - start < min_seconds:
        extra = min_seconds - (end - start)
        start = max(0.0, start - extra * 0.55)
        end = min(source_duration, end + extra * 0.45)
    if end - start > max_seconds:
        end = start + max_seconds
    if end > source_duration:
        end = source_duration
        start = max(0.0, end - min(max_seconds, max(min_seconds, end - start)))
    return round(start, 2), round(max(start + 0.5, end), 2)


def _cue_cluster(
    cues: list[FilmSubtitleCue],
    cue_index: int,
    source_duration: float,
    cfg: dict[str, Any],
    spec: HookSpec,
) -> tuple[float, float, str, float | None, bool]:
    """Expand a hook cue to a short neighboring dialogue unit."""
    if not cues:
        return 0.0, 0.0, "", None, False
    max_seconds = max(3.0, float(cfg.get("max_seconds", 10.5)))
    max_gap = max(0.0, float(cfg.get("cluster_gap_seconds", 1.35)))
    selected = [cue_index]
    base = cues[cue_index]

    left = cue_index - 1
    while left >= 0:
        previous = cues[left]
        current_first = cues[selected[0]]
        if current_first.start - previous.end > max_gap:
            break
        if not (_looks_like_continuation(current_first.text) or _ends_open(previous.text)):
            break
        if base.end - previous.start > max_seconds - 0.4:
            break
        selected.insert(0, left)
        left -= 1

    right = cue_index + 1
    while right < len(cues):
        following = cues[right]
        current_last = cues[selected[-1]]
        if following.start - current_last.end > max_gap:
            break
        if spec.hook_type in {"confession", "threat"} and not (
            _looks_like_continuation(following.text) or _ends_open(current_last.text)
        ):
            break
        if following.end - cues[selected[0]].start > max_seconds - 0.4:
            break
        selected.append(right)
        right += 1

    text = clean_subtitle_text(" ".join(cues[index].text for index in selected))
    next_index = selected[-1] + 1
    next_start = cues[next_index].start if next_index < len(cues) else None
    continuation_cut = False
    if next_index < len(cues):
        next_cue = cues[next_index]
        if next_cue.start - cues[selected[-1]].end <= max_gap and (
            _looks_like_continuation(next_cue.text) or _ends_open(cues[selected[-1]].text)
        ):
            continuation_cut = True
    return max(0.0, cues[selected[0]].start), min(source_duration, cues[selected[-1]].end), text, next_start, continuation_cut


def _hook_integrity_cfg(cfg: dict[str, Any]) -> dict[str, Any]:
    integrity = dict(cfg.get("hook_integrity") or {})
    integrity.setdefault("enabled", True)
    integrity.setdefault("speech_completion_gap_seconds", cfg.get("cluster_gap_seconds", 1.35))
    integrity.setdefault("completion_post_roll_seconds", 0.35)
    integrity.setdefault("max_dialogue_teaser_seconds", cfg.get("max_seconds", 10.5))
    integrity.setdefault("reject_mid_speech_cut", True)
    return integrity


def _overlapping_cue_indexes(cues: list[FilmSubtitleCue], start: float, end: float) -> list[int]:
    return [
        index
        for index, cue in enumerate(cues)
        if cue.end > start + 0.02 and cue.start < end - 0.02
    ]


def _complete_dialogue_window(
    cues: list[FilmSubtitleCue],
    *,
    start: float,
    end: float,
    source_duration: float,
    cfg: dict[str, Any],
) -> tuple[float, float, str, list[str], list[str]]:
    """Extend dialogue hooks to a complete subtitle/speech beat when possible."""
    integrity = _hook_integrity_cfg(cfg)
    if not bool(integrity.get("enabled", True)) or not cues:
        return start, end, "", [], []
    indexes = _overlapping_cue_indexes(cues, start, end)
    if not indexes:
        return start, end, "", [], []

    max_seconds = max(1.0, float(integrity.get("max_dialogue_teaser_seconds", cfg.get("max_seconds", 10.5))))
    completion_gap = max(0.0, float(integrity.get("speech_completion_gap_seconds", cfg.get("cluster_gap_seconds", 1.35))))
    post = max(0.0, float(integrity.get("completion_post_roll_seconds", 0.35)))
    first_idx = indexes[0]
    last_idx = indexes[-1]
    flags: list[str] = []
    terms: list[str] = []

    # If the current window cuts through an overlapped cue, make that explicit.
    if end < cues[last_idx].end - 0.05:
        flags.append("mid_speech_cut_risk")

    while last_idx + 1 < len(cues):
        current = cues[last_idx]
        following = cues[last_idx + 1]
        gap = following.start - current.end
        if gap > completion_gap:
            break
        continuation = _looks_like_continuation(following.text) or _ends_open(current.text)
        if not continuation:
            break
        proposed_end = min(source_duration, following.end + post)
        if proposed_end - start > max_seconds + 0.05:
            flags.extend(["mid_speech_cut_risk", "dialogue_completion_over_cap"])
            break
        last_idx += 1
        end = proposed_end
        terms.append("dialogue_continuity_protected")

    cue_end = min(source_duration, cues[last_idx].end + post)
    if cue_end - start <= max_seconds + 0.05:
        if cue_end > end + 0.02:
            terms.append("dialogue_cue_tail_protected")
        end = max(end, cue_end)
    elif end < cues[last_idx].end - 0.05:
        flags.extend(["mid_speech_cut_risk", "dialogue_completion_over_cap"])

    protected_text = clean_subtitle_text(" ".join(cues[index].text for index in range(first_idx, last_idx + 1)))
    if protected_text:
        terms.append("complete_dialogue_beat")
    return (
        round(max(0.0, start), 2),
        round(min(source_duration, max(start + 0.5, end)), 2),
        protected_text,
        list(dict.fromkeys(flags)),
        list(dict.fromkeys(terms)),
    )


def _score_candidate(
    *,
    spec: HookSpec,
    text: str,
    matched: list[str],
    start: float,
    end: float,
    scene: FilmSemanticScene | None,
    vector: FilmSceneVector | None,
    cfg: dict[str, Any],
    flags: list[str],
) -> float:
    score = spec.base_score + min(0.14, len(matched) * 0.035)
    duration = end - start
    if 3.0 <= duration <= 6.5:
        score += 0.045
    elif duration > 8.0:
        score -= 0.04
    lower = text.lower()
    if "?" in text or any(term in lower for term in ("why", "what", "怎么", "为什么")):
        score += 0.025
    if "i've killed a lot of people" in lower or "killed a lot of people" in lower:
        score += 0.11
    if "watermark" in lower or "paul allen's card" in lower:
        score += 0.055
    if "i simply am not there" in lower:
        score += 0.07
    if scene:
        score += scene.hook_score * 0.12 + scene.importance * 0.06
        if scene.role in {"conflict", "reveal", "payoff"}:
            score += 0.035
        if scene.spoiler_level == "high" and not bool(cfg.get("allow_spoiler_teaser", True)):
            score -= 0.22
    if vector:
        score += min(0.06, vector.motion_score * 0.08) + min(0.035, vector.quality_score * 0.04)
    if "gore_dialogue" in flags and not bool(cfg.get("allow_gore_teaser", False)):
        score -= 0.16
    if "mid_speech_cut_risk" in flags:
        score -= 0.42
    if "dialogue_completion_over_cap" in flags:
        score -= 0.18
    if "complete_dialogue_beat" in matched:
        score += 0.035
    return round(max(0.0, min(1.0, score)), 4)


def _subtitle_candidates(
    state: PipiState,
    index: FilmIndex,
    scenes: list[FilmSemanticScene],
    vectors: dict[str, FilmSceneVector],
) -> list[FilmTeaserHookCandidate]:
    cfg = dict(_film_cfg(state).get("teaser_hook") or {})
    source_duration = float(index.source.duration or 0.0)
    candidates: list[FilmTeaserHookCandidate] = []
    for cue_index, cue in enumerate(index.subtitles):
        text = clean_subtitle_text(cue.text)
        if not text:
            continue
        for spec in HOOK_SPECS:
            matched = _matched_terms(text, spec)
            if not matched:
                continue
            cluster_start, cluster_end, evidence_text, next_cue_start, continuation_cut = _cue_cluster(
                index.subtitles,
                cue_index,
                source_duration,
                cfg,
                spec,
            )
            start, end = _clip_window(
                cue,
                source_duration,
                cfg,
                cluster_start=cluster_start,
                cluster_end=cluster_end,
                next_cue_start=next_cue_start,
            )
            start, end, protected_text, integrity_flags, integrity_terms = _complete_dialogue_window(
                index.subtitles,
                start=start,
                end=end,
                source_duration=source_duration,
                cfg=cfg,
            )
            candidate_text = protected_text or evidence_text or text
            scene = _scene_for_time(scenes, start, end)
            vector = vectors.get(scene.scene_id) if scene else None
            flags = _risk_flags(candidate_text, scene)
            flags.extend(integrity_flags)
            if continuation_cut and "complete_dialogue_beat" not in integrity_terms:
                flags.append("mid_speech_cut_risk")
            flags = list(dict.fromkeys(flags))
            matched_terms = list(dict.fromkeys([*matched, *integrity_terms]))
            score = _score_candidate(
                spec=spec,
                text=candidate_text,
                matched=matched_terms,
                start=start,
                end=end,
                scene=scene,
                vector=vector,
                cfg=cfg,
                flags=flags,
            )
            candidates.append(
                FilmTeaserHookCandidate(
                    teaser_id=f"teaser_{len(candidates)+1:04d}",
                    hook_type=spec.hook_type,
                    hook_channel="dialogue",
                    source_path=index.source.path,
                    source_scene_id=scene.scene_id if scene else (_index_scene_id_for_time(index, start, end) or cue.cue_id),
                    start=start,
                    end=end,
                    score=score,
                    evidence_text=candidate_text,
                    reason=spec.reason,
                    bridge_text=spec.bridge_text,
                    return_text=str(cfg.get("return_text") or RETURN_TEXT),
                    risk_flags=flags,
                    matched_terms=matched_terms[:12],
                    source_audio_policy="feature",
                    source_audio_db_below_voice=float(cfg.get("source_audio_db_below_voice", 0.0)),
                )
            )
    return candidates


def _fallback_visual_candidates(state: PipiState, index: FilmIndex) -> list[FilmTeaserHookCandidate]:
    out: list[FilmTeaserHookCandidate] = []
    for row in _legacy_hooks(state):
        out.append(
            FilmTeaserHookCandidate(
                teaser_id=f"teaser_visual_{len(out)+1:03d}",
                hook_type="visual_peak",
                hook_channel="visual_fallback",
                source_path=index.source.path,
                source_scene_id=row.scene_id,
                start=row.start,
                end=row.end,
                score=round(min(1.0, 0.18 + row.score * 0.72), 4),
                evidence_text=row.text,
                reason="没有可用字幕时，回退到视觉/运动强度最高的原片段。",
                bridge_text="这个画面不是开场，但它比开场更能抓住人。",
                return_text=RETURN_TEXT,
                risk_flags=["no_subtitle_evidence"],
                matched_terms=["legacy_hook_candidate"],
                source_audio_policy="feature",
                source_audio_db_below_voice=0.0,
            )
        )
    return out


def _dedupe_ranked(candidates: list[FilmTeaserHookCandidate], top_k: int) -> list[FilmTeaserHookCandidate]:
    cfg_mode = "auto"
    ranked = sorted(
        candidates,
        key=lambda row: (_fusion_score(row, cfg_mode=cfg_mode), HOOK_PRIORITY.get(row.hook_type, 0), -row.start),
        reverse=True,
    )
    kept: list[FilmTeaserHookCandidate] = []
    type_counts: dict[str, int] = {}

    def _try_keep(candidate: FilmTeaserHookCandidate, *, max_per_type: int | None) -> None:
        if len(kept) >= top_k:
            return
        if max_per_type is not None and type_counts.get(candidate.hook_type, 0) >= max_per_type:
            return
        overlaps_existing = False
        for existing in kept:
            overlap = max(0.0, min(candidate.end, existing.end) - max(candidate.start, existing.start))
            if overlap / max(0.5, min(candidate.duration, existing.duration)) >= 0.65:
                overlaps_existing = True
                break
        if overlaps_existing:
            return
        kept.append(candidate.model_copy(update={"teaser_id": f"teaser_{len(kept)+1:03d}", "score": _fusion_score(candidate, cfg_mode=cfg_mode)}))
        type_counts[candidate.hook_type] = type_counts.get(candidate.hook_type, 0) + 1

    for candidate in ranked:
        _try_keep(candidate, max_per_type=2)
    for candidate in ranked:
        _try_keep(candidate, max_per_type=None)
    return kept


def _fusion_score(candidate: FilmTeaserHookCandidate, *, cfg_mode: str = "auto") -> float:
    score = float(candidate.score or 0.0)
    channel = str(candidate.hook_channel or "dialogue").lower()
    flags = set(candidate.risk_flags or [])
    if cfg_mode == "dialogue" and channel.startswith("visual"):
        score -= 0.55
    elif cfg_mode == "visual" and channel == "dialogue":
        score -= 0.45
    if channel.startswith("visual"):
        score += 0.035
        if "visual_violence_setup" in flags or candidate.hook_type == "visual_violence_setup":
            score += 0.08
        if "pre_violence_safe_cut" in flags:
            score += 0.035
        if "complete_visual_beat" in flags:
            score += 0.045
        if "gore_needs_review" in flags:
            score -= 0.10
        if "visual_low_confidence" in flags:
            score -= 0.14
    else:
        score += 0.015 if candidate.evidence_text else 0.0
        if "mid_speech_cut_risk" in flags:
            score -= 0.30
        if "dialogue_completion_over_cap" in flags:
            score -= 0.14
        if "complete_dialogue_beat" in set(candidate.matched_terms or []):
            score += 0.03
        if "gore_dialogue" in flags:
            score -= 0.08
    return round(max(0.0, min(1.0, score)), 4)


def build_teaser_hook_candidates(state: PipiState) -> list[FilmTeaserHookCandidate]:
    index = _index_from_state(state)
    if not index:
        return []
    cfg = dict(_film_cfg(state).get("teaser_hook") or {})
    top_k = max(1, int(cfg.get("top_k", 8)))
    scenes = _semantic_scenes(state)
    vectors = _scene_vectors(state)
    cfg_mode = str(cfg.get("selection_mode") or "auto").strip().lower()
    candidates = [*_subtitle_candidates(state, index, scenes, vectors), *_visual_hooks(state)]
    if not candidates:
        candidates = _fallback_visual_candidates(state, index)
    ranked = _dedupe_ranked(candidates, top_k)
    if cfg_mode in {"dialogue", "visual"}:
        ranked = sorted(
            ranked,
            key=lambda row: (_fusion_score(row, cfg_mode=cfg_mode), HOOK_PRIORITY.get(row.hook_type, 0)),
            reverse=True,
        )
    return ranked


def select_teaser_hook(state: PipiState) -> FilmTeaserHookReport:
    candidates = build_teaser_hook_candidates(state)
    selected = candidates[0] if candidates else None
    return FilmTeaserHookReport(selected=selected, candidates=candidates, strategy="multimodal_dialogue_visual_fusion")


def _ffmpeg_with_libass() -> str:
    try:
        import imageio_ffmpeg

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).exists():
            return exe
    except Exception:
        pass
    return "ffmpeg"


def _media_duration(path: Path) -> float:
    proc = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=nw=1:nk=1",
            str(path),
        ],
        capture_output=True,
        text=True,
        timeout=20,
    )
    if proc.returncode != 0:
        return 0.0
    try:
        return max(0.0, float(proc.stdout.strip()))
    except Exception:
        return 0.0


def _even(value: float | int) -> int:
    out = max(2, round(float(value)))
    return out if out % 2 == 0 else out - 1


def _render_resolution(state: PipiState, index: FilmIndex) -> tuple[int, int]:
    cfg = _film_cfg(state)
    width = int(index.source.width or 1280)
    height = int(index.source.height or 720)
    raw = cfg.get("resolution")
    if isinstance(raw, (list, tuple)) and len(raw) == 2:
        try:
            return _even(raw[0]), _even(raw[1])
        except Exception:
            pass
    max_long = max(240, int(cfg.get("source_resolution_max_long_edge") or 1920))
    long_edge = max(width, height)
    if long_edge > max_long:
        scale = max_long / long_edge
        width = _even(width * scale)
        height = _even(height * scale)
    return _even(width), _even(height)


def _base_video_filter(*, width: int, height: int, fps: int, hide_burned_subtitles: bool) -> str:
    if hide_burned_subtitles:
        return (
            f"fps={fps},"
            "crop=w=iw:h=trunc(ih*0.745/2)*2:x=0:y=trunc(ih*0.115/2)*2,"
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,"
            "setsar=1,format=yuv420p"
        )
    return (
        f"fps={fps},"
        f"scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},setsar=1,format=yuv420p"
    )


def _srt_time(seconds: float) -> str:
    seconds = max(0.0, seconds)
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = seconds % 60
    return f"{hours}:{minutes:02d}:{secs:05.2f}"


def _ass_escape(text: str) -> str:
    return (
        clean_subtitle_text(text)
        .replace("\\", "")
        .replace("{", "(")
        .replace("}", ")")
        .replace("\n", r"\N")
    )


def _caption_margin_v(*, width: int, height: int, font_size: int, text: str, position: str, fallback: int) -> int:
    if str(position or "").lower() not in {"lower_black_bar", "black_bar", "matte"}:
        return fallback
    lower_bar = max(0, round(height * (1.0 - 0.745) / 2.0))
    if lower_bar <= 0:
        return fallback
    usable_width = max(320, width - int(width * 0.15))
    chars_per_line = max(12, int(usable_width / max(1.0, font_size * 0.82)))
    line_count = max(1, min(2, (len(clean_subtitle_text(text)) + chars_per_line - 1) // chars_per_line))
    estimated_text_height = font_size * (1.12 + max(0, line_count - 1) * 1.05)
    return max(10, int((lower_bar - estimated_text_height) / 2.0))


def _write_teaser_ass(
    path: Path,
    *,
    width: int,
    height: int,
    source_duration: float,
    bridge_duration: float,
    evidence_text: str,
    bridge_text: str,
    return_text: str,
    show_source_caption: bool = False,
    source_caption_position: str = "lower_black_bar",
    bridge_caption_position: str = "lower_black_bar",
) -> None:
    source_in_bar = str(source_caption_position or "").lower() in {"lower_black_bar", "black_bar", "matte"}
    bridge_in_bar = str(bridge_caption_position or "").lower() in {"lower_black_bar", "black_bar", "matte"}
    source_font = max(26, min(40 if source_in_bar else 46, int(height * (0.038 if source_in_bar else 0.044))))
    bridge_font = max(30, min(48 if bridge_in_bar else 56, int(height * (0.044 if bridge_in_bar else 0.052))))
    source_margin_v = _caption_margin_v(
        width=width,
        height=height,
        font_size=source_font,
        text=evidence_text[:82],
        position=source_caption_position,
        fallback=max(54, int(height * 0.085)),
    )
    bridge_margin_v = _caption_margin_v(
        width=width,
        height=height,
        font_size=bridge_font,
        text=max([bridge_text, return_text], key=len, default=""),
        position=bridge_caption_position,
        fallback=max(72, int(height * 0.105)),
    )
    source_outline = 2 if source_in_bar else 4
    bridge_outline = 2 if bridge_in_bar else 5
    bridge_end = source_duration + bridge_duration
    first_bridge_end = source_duration + bridge_duration * 0.60
    events = []
    if show_source_caption and evidence_text:
        events.append(
            f"Dialogue: 0,{_srt_time(0)},{_srt_time(source_duration)},Source,,0,0,0,,{_ass_escape(evidence_text[:82])}"
        )
    if bridge_duration > 0.0:
        events.append(
            f"Dialogue: 0,{_srt_time(source_duration + 0.10)},{_srt_time(first_bridge_end)},Bridge,,0,0,0,,{_ass_escape(bridge_text)}"
        )
        events.append(
            f"Dialogue: 0,{_srt_time(first_bridge_end)},{_srt_time(bridge_end)},Bridge,,0,0,0,,{_ass_escape(return_text)}"
        )
    ass = f"""[Script Info]
ScriptType: v4.00+
ScaledBorderAndShadow: yes
PlayResX: {width}
PlayResY: {height}

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Source,Hiragino Sans GB,{source_font},&H00FFFFFF,&H000000FF,&H00000000,&H90000000,1,0,0,0,100,100,0,0,1,{source_outline},1,2,90,90,{source_margin_v},1
Style: Bridge,Hiragino Sans GB,{bridge_font},&H00FFFFFF,&H000000FF,&H00000000,&HA0000000,1,0,0,0,100,100,0,0,1,{bridge_outline},1,2,120,120,{bridge_margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
{os.linesep.join(events)}
"""
    path.write_text(ass, encoding="utf-8")


def _synthesize_bridge(text: str, out_path: Path, state: PipiState) -> float:
    try:
        from expression.voice.single import synth_single

        return synth_single(text, str(out_path), state)
    except Exception as exc:
        state.add_error(agent="film_teaser_hook", severity="warning", message=f"teaser TTS failed, using silence: {exc}")
        duration = max(3.2, min(8.0, len(text) / 5.0))
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "anullsrc=channel_layout=mono:sample_rate=44100",
                "-t",
                f"{duration:.3f}",
                str(out_path),
            ],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
        return duration


def render_teaser_opening(
    state: PipiState,
    *,
    out_path: str | Path | None = None,
    include_bridge_voice: bool = True,
) -> Path:
    """Render only the selected teaser opening: source audio, then narration bridge."""
    report = select_teaser_hook(state)
    if not report.selected:
        raise RuntimeError("no teaser hook candidate available")
    index = _index_from_state(state)
    if not index:
        raise RuntimeError("film_index missing")
    candidate = report.selected
    run_dir = _run_dir(state)
    work_dir = run_dir / "teaser_opening_work"
    work_dir.mkdir(parents=True, exist_ok=True)
    out = Path(out_path).expanduser().resolve() if out_path else run_dir / "teaser_opening.mp4"
    width, height = _render_resolution(state, index)
    film_cfg = _film_cfg(state)
    teaser_cfg = dict(film_cfg.get("teaser_hook") or {})
    fps = int(film_cfg.get("fps", 24))
    source = Path(candidate.source_path or index.source.path).expanduser().resolve()
    duration = max(0.5, candidate.duration)
    preserve_source_subtitles = bool(teaser_cfg.get("preserve_source_subtitles", True))
    source_vf = _base_video_filter(
        width=width,
        height=height,
        fps=fps,
        hide_burned_subtitles=False if preserve_source_subtitles else bool(teaser_cfg.get("hide_burned_source_subtitles", True)),
    )
    bridge_vf = _base_video_filter(
        width=width,
        height=height,
        fps=fps,
        hide_burned_subtitles=bool(teaser_cfg.get("hide_burned_bridge_subtitles", True)),
    )
    fade_seconds = max(0.06, min(0.20, duration / 7))
    fade_start = max(0.0, duration - fade_seconds)

    source_clip = work_dir / "source_hook.mp4"
    cmd = [
        "ffmpeg",
        "-y",
        "-ss",
        f"{candidate.start:.3f}",
        "-i",
        str(source),
        "-t",
        f"{duration:.3f}",
        "-map",
        "0:v:0",
        "-map",
        "0:a:0?",
        "-vf",
        f"{source_vf},fade=t=out:st={fade_start:.3f}:d={fade_seconds:.3f}",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
    ]
    if index.source.has_audio:
        cmd.extend(
            [
                "-af",
                f"afade=t=out:st={fade_start:.3f}:d={fade_seconds:.3f}",
                "-c:a",
                "aac",
                "-b:a",
                "160k",
                "-shortest",
            ]
        )
    else:
        cmd.append("-an")
    cmd.append(str(source_clip))
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if proc.returncode != 0:
        raise RuntimeError(f"teaser source cut failed: {proc.stderr[:500]}")

    source_duration = _media_duration(source_clip) or duration
    bridge_text = candidate.bridge_text
    return_text = candidate.return_text or RETURN_TEXT
    bridge_clip = work_dir / "bridge.mp4"
    bridge_duration = 0.0
    if include_bridge_voice:
        frame = work_dir / "bridge_frame.jpg"
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-ss",
                f"{min(index.source.duration, candidate.end):.3f}",
                "-i",
                str(source),
                "-frames:v",
                "1",
                str(frame),
            ],
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        )
        voice = work_dir / "bridge_voice.wav"
        bridge_duration = _synthesize_bridge(f"{bridge_text} {return_text}", voice, state)
        cmd = [
            "ffmpeg",
            "-y",
            "-loop",
            "1",
            "-i",
            str(frame),
            "-i",
            str(voice),
            "-t",
            f"{bridge_duration:.3f}",
            "-vf",
            f"{bridge_vf},eq=brightness=-0.16:saturation=0.82,fade=t=in:st=0:d={min(0.28, bridge_duration / 5):.3f}",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            "-af",
            f"afade=t=in:st=0:d={min(0.20, bridge_duration / 5):.3f}",
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            "-shortest",
            str(bridge_clip),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        if proc.returncode != 0:
            raise RuntimeError(f"teaser bridge render failed: {proc.stderr[:500]}")

    concat_video = work_dir / "teaser_concat.mp4"
    if include_bridge_voice:
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(source_clip),
            "-i",
            str(bridge_clip),
            "-filter_complex",
            "[0:v][0:a][1:v][1:a]concat=n=2:v=1:a=1[v][a]",
            "-map",
            "[v]",
            "-map",
            "[a]",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            str(concat_video),
        ]
    else:
        cmd = ["cp", str(source_clip), str(concat_video)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=240)
    if proc.returncode != 0:
        raise RuntimeError(f"teaser concat failed: {proc.stderr[:500]}")

    ass = work_dir / "teaser.ass"
    _write_teaser_ass(
        ass,
        width=width,
        height=height,
        source_duration=source_duration,
        bridge_duration=bridge_duration,
        evidence_text=candidate.evidence_text,
        bridge_text=bridge_text,
        return_text=return_text,
        show_source_caption=bool(teaser_cfg.get("show_source_caption", False)),
        source_caption_position=str(teaser_cfg.get("source_caption_position") or "lower_black_bar"),
        bridge_caption_position=str(teaser_cfg.get("bridge_caption_position") or "lower_black_bar"),
    )
    ff = _ffmpeg_with_libass()
    rel_video = os.path.relpath(concat_video, work_dir)
    rel_ass = os.path.relpath(ass, work_dir)
    rel_out = os.path.relpath(out, work_dir)
    cmd = [
        ff,
        "-y",
        "-i",
        rel_video,
        "-vf",
        f"subtitles={rel_ass}",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-b:v",
        str((state.config.get("output") or {}).get("default_bitrate") or "6M"),
        "-c:a",
        "copy",
        rel_out,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=240, cwd=str(work_dir))
    if proc.returncode != 0:
        raise RuntimeError(f"teaser subtitle burn failed: {proc.stderr[:500]}")
    return out


def run(state: PipiState) -> PipiState:
    report = select_teaser_hook(state)
    run_dir = _run_dir(state)
    candidates_path = run_dir / "teaser_hook_candidates.json"
    selected_path = run_dir / "teaser_hook.json"
    payload = [row.model_dump() for row in report.candidates]
    candidates_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    selected_payload = report.selected.model_dump() if report.selected else None
    selected_path.write_text(json.dumps(selected_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    state.story_package = dict(state.story_package or {})
    state.story_package["film_teaser_hook_candidates"] = payload
    state.story_package["film_teaser_hook"] = selected_payload
    state.story_package["film_teaser_hook_candidates_path"] = str(candidates_path)
    state.story_package["film_teaser_hook_path"] = str(selected_path)
    state.add_decision(
        agent="film_teaser_hook",
        decision_type="film_teaser_hook_selected",
        chosen={
            "selected": selected_payload,
            "candidates": len(report.candidates),
            "candidates_path": str(candidates_path),
            "selected_path": str(selected_path),
        },
        rationale="爆点开场优先使用可原声播放的强台词，再接中文观点桥和回到剧情开头。",
        confidence=0.86 if report.selected else 0.22,
    )
    return state
