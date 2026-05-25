"""Schemas and small helpers for the film explainer side profile.

The profile is local-file only by design. It treats film/TV material as a
time-coded source that must be indexed and bound before PIPI can render it.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field


class FilmSource(BaseModel):
    source_id: str
    path: str
    title: str = ""
    duration: float = 0.0
    width: int = 0
    height: int = 0
    has_audio: bool = False
    subtitle_path: str | None = None
    rights_policy: str = "personal_review"


class FilmSubtitleCue(BaseModel):
    cue_id: str
    start: float
    end: float
    text: str
    speaker: str = ""


class FilmScene(BaseModel):
    scene_id: str
    start: float
    end: float
    detector: str = "fixed_window"
    subtitle_text: str = ""
    keywords: list[str] = Field(default_factory=list)


class FilmIndex(BaseModel):
    profile: str = "film_explainer"
    source: FilmSource
    scenes: list[FilmScene] = Field(default_factory=list)
    subtitles: list[FilmSubtitleCue] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class FilmBeat(BaseModel):
    beat_id: str
    order: int
    start: float
    end: float
    role: str = "setup"
    summary: str = ""
    evidence_text: str = ""
    keywords: list[str] = Field(default_factory=list)
    source_scene_ids: list[str] = Field(default_factory=list)


class FilmSceneVector(BaseModel):
    scene_id: str
    start: float
    end: float
    frame_paths: list[str] = Field(default_factory=list)
    visual_terms: list[str] = Field(default_factory=list)
    visual_profile: dict[str, Any] = Field(default_factory=dict)
    visual_vector: list[float] = Field(default_factory=list)
    clip_embedding: list[float] = Field(default_factory=list)
    motion_score: float = 0.0
    quality_score: float = 0.0
    index_text: str = ""


class FilmCharacterMention(BaseModel):
    character_id: str
    name: str
    scene_id: str = ""
    cue_id: str = ""
    start: float = 0.0
    end: float = 0.0
    text: str = ""
    role_hint: str = ""


class FilmCharacterProfile(BaseModel):
    character_id: str
    name: str
    mentions: int = 0
    first_seen: float = 0.0
    last_seen: float = 0.0
    role_hint: str = ""
    keywords: list[str] = Field(default_factory=list)


class FilmSemanticScene(BaseModel):
    scene_id: str
    start: float
    end: float
    role: str = "context"
    stage: str = "middle"
    summary: str = ""
    subtitle_text: str = ""
    characters: list[str] = Field(default_factory=list)
    actions: list[str] = Field(default_factory=list)
    emotions: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    visual_terms: list[str] = Field(default_factory=list)
    importance: float = 0.0
    hook_score: float = 0.0
    spoiler_level: str = "medium"


class FilmHookCandidate(BaseModel):
    hook_id: str
    scene_id: str
    start: float
    end: float
    score: float = 0.0
    reason: str = ""
    text: str = ""
    visual_terms: list[str] = Field(default_factory=list)


class FilmTeaserHookCandidate(BaseModel):
    teaser_id: str
    hook_type: str = "curiosity"
    hook_channel: str = "dialogue"
    source_path: str = ""
    source_scene_id: str = ""
    start: float
    end: float
    score: float = 0.0
    evidence_text: str = ""
    reason: str = ""
    bridge_text: str = ""
    return_text: str = ""
    risk_flags: list[str] = Field(default_factory=list)
    matched_terms: list[str] = Field(default_factory=list)
    visual_metrics: dict[str, Any] = Field(default_factory=dict)
    source_audio_policy: str = "feature"
    source_audio_db_below_voice: float | None = None

    @property
    def duration(self) -> float:
        return max(0.0, float(self.end) - float(self.start))


class FilmTeaserHookReport(BaseModel):
    selected: FilmTeaserHookCandidate | None = None
    candidates: list[FilmTeaserHookCandidate] = Field(default_factory=list)
    strategy: str = "subtitle_semantic_audio"


class FilmClipBinding(BaseModel):
    binding_id: str
    segment_id: str
    beat_id: str
    source_path: str
    start: float
    end: float
    reason: str = ""
    risk_flags: list[str] = Field(default_factory=list)
    source_scene_id: str = ""
    match_score: float = 0.0
    matched_terms: list[str] = Field(default_factory=list)
    source_audio_policy: str = ""
    source_audio_db_below_voice: float | None = None
    script_action_unit_id: str = ""
    script_action_unit_order: int = 0
    script_action_unit_text: str = ""
    script_action_unit_duration: float = 0.0
    visual_diversity_key: str = ""
    selection_pass: str = "semantic_scene"
    channel_scores: dict[str, float] = Field(default_factory=dict)
    required_channels: list[str] = Field(default_factory=list)
    failed_channels: list[str] = Field(default_factory=list)
    rhythm_notes: list[str] = Field(default_factory=list)

    @property
    def duration(self) -> float:
        return max(0.0, float(self.end) - float(self.start))


class FilmRightsReport(BaseModel):
    status: str = "review_required"
    rights_policy: str = "personal_review"
    total_source_seconds: float = 0.0
    max_single_clip_seconds: float = 0.0
    source_runtime_seconds: float = 0.0
    issues: list[dict[str, Any]] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)


_TAG_RE = re.compile(r"<[^>]+>|\{\\.*?\}")
_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9_+-]{1,}|[\u4e00-\u9fff]{2,}|\d+(?:\.\d+)?")


def clean_subtitle_text(text: str) -> str:
    text = str(text or "").replace("\\N", " ").replace("\\n", " ")
    text = _TAG_RE.sub("", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def compact_source_excerpt(text: str, limit: int = 18) -> str:
    clean = clean_subtitle_text(text)
    if len(clean) <= limit:
        return clean
    return clean[: max(1, limit - 1)] + "..."


def text_keywords(text: str, limit: int = 8) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for match in _WORD_RE.finditer(clean_subtitle_text(text)):
        token = match.group(0).lower()
        if len(token) <= 1 or token in seen:
            continue
        seen.add(token)
        out.append(token)
        if len(out) >= limit:
            break
    return out


def token_set(text: str) -> set[str]:
    return {token.lower() for token in text_keywords(text, limit=128)}


def overlap_score(left: str, right: str) -> tuple[float, list[str]]:
    left_tokens = token_set(left)
    right_tokens = token_set(right)
    if not left_tokens or not right_tokens:
        return 0.0, []
    matched = sorted(left_tokens & right_tokens)
    score = len(matched) / max(1.0, (len(left_tokens) * len(right_tokens)) ** 0.5)
    return round(min(1.0, score), 4), matched


def safe_film_slug(value: str | Path, fallback: str = "film") -> str:
    stem = Path(str(value)).stem if value else fallback
    slug = re.sub(r"[^A-Za-z0-9\u4e00-\u9fff_-]+", "_", stem).strip("_")
    return slug[:48] or fallback
