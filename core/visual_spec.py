"""Structured visual instructions for deterministic card-like shots.

VisualSpec intentionally travels through ``Shot.visual_prompt`` as JSON so the
existing state schema stays stable. Renderers that understand it can draw richer
components; older renderers still see a normal prompt string.
"""
from __future__ import annotations

import json
import re
from typing import Any, Literal

from pydantic import BaseModel, Field


VisualComponent = Literal[
    "source_card",
    "data_card",
    "compare_card",
    "quote_card",
    "takeaway_card",
    "reaction_card",
    "timeline_card",
    "transition_card",
    "process_card",
    "material_gap_card",
]

MotionComponent = Literal[
    "asset_focus",
    "source_zoom",
    "callout_overlay",
    "metric_pop",
    "compare_slide",
    "timeline_beat",
    "process_reveal",
    "transition_bridge",
    "takeaway_pulse",
    "brand_asset_scene",
    "source_stage",
    "brand_compare",
    "editorial_collage",
    "tech_hud",
]

MotionPreset = Literal[
    "evidence_focus",
    "slow_push",
    "scan_reveal",
    "callout_pop",
    "split_compare",
    "timeline_snap",
    "process_steps",
    "bridge_pulse",
    "takeaway_hit",
    "cold_open_flash",
    "number_hit",
    "source_scan",
    "opinion_whip",
    "takeaway_pulse",
    "brand_cover_collision",
    "hero_logo_stage",
    "mascot_bubble_commentary",
    "source_stage_highlight",
    "brand_compare_board",
    "metric_icon_hit",
    "glitch_turn_cut",
    "terminal_type_run",
    "takeaway_asset_stack",
]

MotionTransition = Literal[
    "none",
    "cut",
    "fade",
    "slide",
    "wipe",
    "zoom",
    "match_cut",
]

MotionBeatAction = Literal[
    "hold",
    "pan",
    "zoom",
    "reveal",
    "callout",
    "accent",
    "pulse",
    "freeze",
    "cut",
]

MotionCalloutStyle = Literal[
    "label",
    "arrow",
    "corner",
    "underline",
    "spotlight",
]

MotionSourceKind = Literal[
    "none",
    "web_screenshot",
    "open_video",
    "open_image",
    "local_video",
    "local_image",
    "screen_capture",
    "animation_data",
]

MotionFitMode = Literal[
    "cover",
    "contain",
    "contain_blur",
    "cinematic_contain",
]

MotionLook = Literal[
    "neutral",
    "news_clean",
    "source_contrast",
    "cinematic_soft",
]

MotionCamera = Literal[
    "none",
    "slow_push",
    "slow_pull",
    "drift_left",
    "drift_right",
    "handheld_soft",
]


class VisualSpec(BaseModel):
    visual_spec: Literal["pipi.v1"] = "pipi.v1"
    component: VisualComponent = "takeaway_card"
    kicker: str = ""
    title: str = ""
    subtitle: str = ""
    body: str = ""
    source_name: str = ""
    source_url: str = ""
    metrics: dict[str, Any] = Field(default_factory=dict)
    items: list[Any] = Field(default_factory=list)
    accent: str = ""


class MotionRect(BaseModel):
    """Normalised rectangle in source coordinates, 0..1."""

    x: float = Field(default=0.0, ge=0.0, le=1.0)
    y: float = Field(default=0.0, ge=0.0, le=1.0)
    w: float = Field(default=1.0, ge=0.01, le=1.0)
    h: float = Field(default=1.0, ge=0.01, le=1.0)


class MotionSourceAsset(BaseModel):
    kind: MotionSourceKind = "none"
    asset_id: str = ""
    path: str = ""
    url: str = ""
    title: str = ""
    attribution: str = ""
    mime_type: str = ""


class MotionCallout(BaseModel):
    label: str = ""
    text: str = ""
    target_rect: MotionRect | None = None
    at: float = Field(default=0.0, ge=0.0)
    duration: float = Field(default=0.8, ge=0.0, le=20.0)
    style: MotionCalloutStyle = "label"


class MotionBeat(BaseModel):
    at: float = Field(default=0.0, ge=0.0)
    duration: float = Field(default=0.0, ge=0.0, le=60.0)
    action: MotionBeatAction = "hold"
    target: str = ""
    value: Any = None
    text: str = ""


class MotionAssetLayer(BaseModel):
    """Renderer-neutral layer for icon-led editorial motion scenes."""

    id: str = ""
    type: str = "headline"  # brand_icon/speech_bubble/headline/source_window/metric_bar/hud/texture
    asset_id: str = ""
    path: str = ""
    text: str = ""
    x: float = Field(default=0.5, ge=-0.25, le=1.25)
    y: float = Field(default=0.5, ge=-0.25, le=1.25)
    scale: float = Field(default=1.0, ge=0.05, le=3.0)
    z: int = 0
    enter: str = "pop"
    exit: str = "fade"
    license_status: str = ""
    usage_scope: list[str] = Field(default_factory=list)


class MotionSpec(BaseModel):
    """Structured motion instructions for Revideo/Motion Canvas style renderers."""

    visual_spec: Literal["pipi.motion.v1"] = "pipi.motion.v1"
    component: MotionComponent = "asset_focus"
    preset: MotionPreset = "evidence_focus"
    source_asset: MotionSourceAsset = Field(default_factory=MotionSourceAsset)
    focus_rect: MotionRect = Field(default_factory=MotionRect)
    callouts: list[MotionCallout] = Field(default_factory=list)
    transition_in: MotionTransition = "cut"
    transition_out: MotionTransition = "cut"
    beats: list[MotionBeat] = Field(default_factory=list)
    accent: str = ""
    duration: float = Field(default=0.0, ge=0.0, le=120.0)
    fit_mode: MotionFitMode = "cover"
    look: MotionLook = "neutral"
    camera_motion: MotionCamera = "none"
    style_package: str = "frontier_editorial"
    asset_layers: list[MotionAssetLayer] = Field(default_factory=list)


INTERNAL_SCREEN_TEXT_REPLACEMENTS = {
    "Pipi 自动资料补位": "Pipi 背景补充",
    "真实素材缺口": "信息补充",
    "素材缺口": "信息补充",
    "缺素材": "信息补充",
    "资料缺口": "背景信息",
    "二次补抓": "更多证据",
    "导演重排": "关键影响",
    "转场补位": "信息补充",
    "素材补位": "背景补充",
    "资料补位": "背景补充",
    "不可访问来源": "来源核验",
    "减少来源卡重复": "换个角度看",
    "正文太短，保留为截图候选": "来源页面可截图展示",
    "正文太短保留为截图候选": "来源页面可截图展示",
    "保留为截图候选": "来源页面可截图展示",
}

INTERNAL_ERROR_TEXT_PATTERNS = (
    r"Client error '[^']+' for url '[^']+'",
    r"Server error '[^']+' for url '[^']+'",
    r"HTTPStatusError\([^)]*\)",
    r"\bHTTP\s*(?:Error)?\s*(?:401|403|404|408|409|429|500|502|503|504)\b[^，。；;\n]*",
    r"\b(?:ReadTimeout|ConnectTimeout|TimeoutError|Traceback|authentication_error|API Error)\b[^，。；;\n]*",
)


def sanitize_public_text(text: object) -> str:
    """Remove internal production wording before text reaches the viewer."""
    out = str(text or "")
    for old, new in INTERNAL_SCREEN_TEXT_REPLACEMENTS.items():
        out = out.replace(old, new)
    for pattern in INTERNAL_ERROR_TEXT_PATTERNS:
        out = re.sub(pattern, "", out, flags=re.I)
    out = re.sub(r"\b(?:material_gap|backfill|fallback|placeholder)\b", "", out, flags=re.I)
    return re.sub(r"\s+", " ", out).strip()


def sanitize_public_value(value: Any) -> Any:
    if isinstance(value, str):
        return sanitize_public_text(value)
    if isinstance(value, list):
        return [sanitize_public_value(item) for item in value]
    if isinstance(value, tuple):
        return [sanitize_public_value(item) for item in value]
    if isinstance(value, dict):
        return {
            sanitize_public_text(key): sanitize_public_value(item)
            for key, item in value.items()
        }
    return value


def public_visual_spec(spec: VisualSpec) -> VisualSpec:
    """Return a viewer-safe spec for renderers.

    ``material_gap_card`` is an internal routing state. Public renderers should
    show it as a normal bridge card with content wording, not pipeline wording.
    """
    payload = sanitize_public_value(spec.model_dump())
    if isinstance(payload, dict) and payload.get("component") == "material_gap_card":
        payload["component"] = "transition_card"
        payload["kicker"] = payload.get("kicker") or "信息补充"
    return VisualSpec.model_validate(payload)


def _public_motion_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Sanitize public text without breaking renderer-facing asset references."""
    out = sanitize_public_value(payload)
    if not isinstance(out, dict):
        return payload

    source = payload.get("source_asset")
    if isinstance(source, MotionSourceAsset):
        source = source.model_dump()
    if isinstance(source, dict):
        public_source = dict(out.get("source_asset") or {})
        for key in ("kind", "asset_id", "path", "url", "mime_type"):
            if key in source:
                public_source[key] = str(source.get(key) or "")
        for key in ("title", "attribution"):
            public_source[key] = sanitize_public_text(source.get(key) or "")
        out["source_asset"] = public_source
    return out


def public_motion_spec(spec: MotionSpec) -> MotionSpec:
    """Return a viewer-safe MotionSpec while preserving local renderer inputs."""
    payload = _public_motion_payload(spec.model_dump())
    return MotionSpec.model_validate(payload)


def parse_visual_spec(text: str | None) -> VisualSpec | None:
    """Parse a VisualSpec JSON prompt, returning None for plain text prompts."""
    raw = (text or "").strip()
    if not raw.startswith("{"):
        return None
    try:
        payload = json.loads(raw)
    except Exception:
        return None
    if not isinstance(payload, dict):
        return None
    if payload.get("visual_spec") != "pipi.v1":
        return None
    try:
        return VisualSpec.model_validate(payload)
    except Exception:
        return None


def parse_motion_spec(text: str | None) -> MotionSpec | None:
    """Parse a MotionSpec JSON prompt, returning None for plain text prompts."""
    raw = (text or "").strip()
    if not raw.startswith("{"):
        return None
    try:
        payload = json.loads(raw)
    except Exception:
        return None
    if not isinstance(payload, dict):
        return None
    if payload.get("visual_spec") != "pipi.motion.v1":
        return None
    try:
        return MotionSpec.model_validate(payload)
    except Exception:
        return None


def dump_visual_spec(
    component: VisualComponent,
    *,
    title: str,
    kicker: str = "",
    subtitle: str = "",
    body: str = "",
    source_name: str = "",
    source_url: str = "",
    metrics: dict[str, Any] | None = None,
    items: list[Any] | None = None,
    accent: str = "",
) -> str:
    spec = VisualSpec(
        component=component,
        kicker=sanitize_public_text(kicker),
        title=sanitize_public_text(title),
        subtitle=sanitize_public_text(subtitle),
        body=sanitize_public_text(body),
        source_name=sanitize_public_text(source_name),
        source_url=sanitize_public_text(source_url),
        metrics=sanitize_public_value(metrics or {}),
        items=sanitize_public_value(items or []),
        accent=accent,
    )
    return spec.model_dump_json(exclude_none=True)


def dump_motion_spec(
    component: MotionComponent,
    *,
    preset: MotionPreset = "evidence_focus",
    source_asset: dict[str, Any] | MotionSourceAsset | None = None,
    focus_rect: dict[str, Any] | MotionRect | None = None,
    callouts: list[Any] | None = None,
    transition_in: MotionTransition = "cut",
    transition_out: MotionTransition = "cut",
    beats: list[Any] | None = None,
    accent: str = "",
    duration: float = 0.0,
    fit_mode: MotionFitMode = "cover",
    look: MotionLook = "neutral",
    camera_motion: MotionCamera = "none",
) -> str:
    spec = MotionSpec(
        component=component,
        preset=preset,
        source_asset=source_asset or {},
        focus_rect=focus_rect or {},
        callouts=callouts or [],
        transition_in=transition_in,
        transition_out=transition_out,
        beats=beats or [],
        accent=sanitize_public_text(accent),
        duration=duration,
        fit_mode=fit_mode,
        look=look,
        camera_motion=camera_motion,
    )
    return public_motion_spec(spec).model_dump_json(exclude_none=True)


def compact_text(text: str, limit: int = 120) -> str:
    cleaned = " ".join((text or "").split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: max(0, limit - 1)].rstrip("，。,:： ") + "…"
