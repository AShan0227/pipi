"""Motion designer - write executable motion specs before rendering.

This agent does not invent visual evidence. It translates the storyboard's
already-selected material into a small, renderer-neutral MotionSpec contract so
Remotion/Revideo/Motion Canvas/FFmpeg can apply camera moves, callouts, and
transitions without reading narration text as a design prompt.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from core.state import PipiState, Segment, Shot
from core.visual_spec import (
    MotionSpec,
    compact_text,
    sanitize_public_text,
)


REAL_MATERIAL_ENGINES = {"broll", "clip_search", "screenshot", "screen_capture"}
GENERATED_MOTION_ENGINES = {"code_video", "image_motion", "freeze_frame", "reaction"}
MOTION_ELIGIBLE_ENGINES = REAL_MATERIAL_ENGINES | GENERATED_MOTION_ENGINES
_URL_RE = re.compile(r"https?://[^\s)]+")
_PUNCT_SPLIT_RE = re.compile(r"[，。！？!?；;、：:\s]+")


def _config(state: PipiState) -> dict[str, Any]:
    cfg = ((state.config or {}).get("motion_designer", {}) or {}).copy()
    cfg.setdefault("enabled", True)
    cfg.setdefault("apply_to_engines", sorted(MOTION_ELIGIBLE_ENGINES))
    cfg.setdefault("max_screen_text_chars", 8)
    cfg.setdefault("subtitle_safe", True)
    cfg.setdefault("write_report", True)
    return cfg


def _segment_by_id(state: PipiState) -> dict[str, Segment]:
    if not state.final_script:
        return {}
    return {segment.seg_id: segment for segment in state.final_script.segments}


def _json_prompt(prompt: str | None) -> dict[str, Any]:
    raw = (prompt or "").strip()
    if not raw.startswith("{"):
        return {}
    try:
        payload = json.loads(raw)
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _first_url(text: str | None) -> str:
    match = _URL_RE.search(text or "")
    return match.group(0).rstrip("),.;，。") if match else ""


def _local_path_from_payload(payload: dict[str, Any]) -> str:
    for key in ("local_path", "path", "file", "video_path", "image_path"):
        value = str(payload.get(key) or "").strip()
        if value:
            return value
    metadata = payload.get("metadata")
    if isinstance(metadata, dict):
        return _local_path_from_payload(metadata)
    return ""


def _title_from_payload(payload: dict[str, Any], shot: Shot, segment: Segment | None) -> str:
    for key in ("title", "source_title", "description", "query", "purpose"):
        value = sanitize_public_text(payload.get(key) or "")
        if value:
            return compact_text(value, 36)
    metadata = payload.get("metadata")
    if isinstance(metadata, dict):
        for key in ("title", "source_title", "description", "query", "purpose"):
            value = sanitize_public_text(metadata.get(key) or "")
            if value:
                return compact_text(value, 36)
    if segment and segment.visual_hint:
        return compact_text(sanitize_public_text(segment.visual_hint), 36)
    return compact_text(sanitize_public_text(shot.caption_overlay or ""), 36)


def _source_kind(shot: Shot, payload: dict[str, Any]) -> str:
    if shot.visual_engine in {"broll", "clip_search"}:
        kind = str(payload.get("kind") or "").strip()
        if kind in {"open_image", "local_image"}:
            return "open_image"
        return "open_video" if payload.get("source_url") or payload.get("url") else "local_video"
    if shot.visual_engine == "screenshot":
        if _local_path_from_payload(payload):
            return "web_screenshot"
        if _first_url(shot.visual_prompt):
            return "web_screenshot"
    if shot.visual_engine == "screen_capture":
        return "screen_capture"
    return "none"


def _source_asset_for_shot(shot: Shot, segment: Segment | None) -> dict[str, Any]:
    payload = _json_prompt(shot.visual_prompt)
    source_url = str(payload.get("source_url") or payload.get("url") or "").strip()
    if not source_url:
        source_url = _first_url(shot.visual_prompt)
    return {
        "kind": _source_kind(shot, payload),
        "asset_id": str(payload.get("asset_id") or payload.get("material_id") or ""),
        "path": _local_path_from_payload(payload),
        "url": source_url,
        "title": _title_from_payload(payload, shot, segment),
        "attribution": sanitize_public_text(payload.get("attribution") or ""),
        "mime_type": str(payload.get("mime_type") or ""),
    }


def _safe_label(segment: Segment | None, shot: Shot, *, limit: int) -> str:
    candidates = [
        shot.caption_overlay or "",
        segment.visual_hint if segment else "",
        segment.purpose if segment else "",
        segment.text if segment else "",
    ]
    forbidden = sanitize_public_text(segment.text if segment else "")
    for candidate in candidates:
        clean = sanitize_public_text(candidate)
        clean = _URL_RE.sub("", clean)
        clean = re.sub(r"\s+", " ", clean).strip(" ，。！？!?:：;；、")
        if not clean or clean == forbidden:
            continue
        parts = [p for p in _PUNCT_SPLIT_RE.split(clean) if p]
        if parts:
            clean = min(parts, key=lambda part: abs(len(part) - min(limit, 6)))
        if 2 <= len(clean) <= limit:
            return clean
    return ""


def _has_number_signal(text: str) -> bool:
    return bool(re.search(r"\d[\d,.]*(?:%|％|万|亿|美元|家|个|次|倍|K|M|B)?", text or "", re.I))


def _motion_plan(shot: Shot) -> dict[str, Any]:
    plan = getattr(shot, "motion_prompt_plan", None)
    return plan if isinstance(plan, dict) and plan.get("schema") == "pipi.motion_prompt.v1" else {}


def _clamp_text(text: object, limit: int) -> str:
    clean = sanitize_public_text(text or "")
    clean = _URL_RE.sub("", clean)
    clean = re.sub(r"\s+", " ", clean).strip(" ，。！？!?:：;；、")
    return compact_text(clean, max(1, limit)) if clean else ""


def _motion_spec_from_plan(
    shot: Shot,
    segment: Segment | None,
    *,
    index: int,
    previous: Shot | None,
    max_text: int,
) -> MotionSpec | None:
    plan = _motion_plan(shot)
    draft = plan.get("motion_spec_draft")
    if not isinstance(draft, dict):
        return None

    payload = dict(draft)
    payload["visual_spec"] = "pipi.motion.v1"
    payload["source_asset"] = _source_asset_for_shot(shot, segment)
    payload["duration"] = max(float(shot.duration or payload.get("duration") or 0.5), 0.5)

    if "transition_in" not in payload or "transition_out" not in payload:
        payload["transition_in"], payload["transition_out"] = _transition_for(index, shot, previous)

    safe_callouts: list[dict[str, Any]] = []
    for callout in payload.get("callouts") or []:
        if not isinstance(callout, dict):
            continue
        item = dict(callout)
        label = _clamp_text(item.get("label") or item.get("text"), max_text)
        if not label:
            continue
        item["label"] = label
        item["text"] = ""
        safe_callouts.append(item)
    constraints = plan.get("constraints")
    max_callouts = (constraints if isinstance(constraints, dict) else {}).get("max_callouts", 2)
    payload["callouts"] = safe_callouts[: max(0, int(max_callouts))]

    safe_beats: list[dict[str, Any]] = []
    for beat in payload.get("beats") or []:
        if not isinstance(beat, dict):
            continue
        item = dict(beat)
        if item.get("text"):
            item["text"] = _clamp_text(item.get("text"), max_text)
        safe_beats.append(item)
    payload["beats"] = safe_beats

    try:
        return MotionSpec.model_validate(payload)
    except Exception:
        return None


def _motion_role(shot: Shot, segment: Segment | None) -> tuple[str, str]:
    text = " ".join([segment.text if segment else "", segment.visual_hint if segment else "", shot.visual_prompt or ""])
    purpose = str(segment.purpose if segment else "").lower()
    if purpose == "hook":
        return "brand_asset_scene", "brand_cover_collision"
    if shot.visual_engine == "screenshot":
        return "source_stage", "source_stage_highlight"
    if shot.visual_engine in {"broll", "clip_search", "screen_capture"}:
        return "asset_focus", "slow_push"
    if purpose in {"data", "metric", "number"} or (shot.visual_engine == "code_video" and _has_number_signal(text)):
        return "metric_pop", "metric_icon_hit"
    if purpose in {"counter", "reveal", "turn", "opinion_turn"}:
        return "transition_bridge", "glitch_turn_cut"
    if purpose in {"outro", "takeaway", "punchline", "opinion"}:
        return "takeaway_pulse", "takeaway_asset_stack"
    return "asset_focus", "evidence_focus"


def _beats_for(shot: Shot, component: str, label: str) -> list[dict[str, Any]]:
    duration = max(float(shot.duration or 0.5), 0.5)
    if component in {"source_zoom", "source_stage"}:
        beats = [
            {"at": 0.0, "duration": min(0.35, duration), "action": "hold", "target": "source"},
            {"at": min(0.45, duration * 0.25), "duration": min(1.0, duration * 0.45), "action": "zoom", "target": "evidence"},
        ]
        if label:
            beats.append({"at": min(duration * 0.55, max(0.6, duration - 0.7)), "duration": 0.65, "action": "callout", "target": "evidence", "text": label})
        return beats
    if component == "metric_pop":
        return [
            {"at": 0.0, "duration": min(0.45, duration), "action": "reveal", "target": "metric"},
            {"at": min(0.65, duration * 0.45), "duration": 0.7, "action": "accent", "target": "number", "text": label},
        ]
    if component in {"transition_bridge", "brand_asset_scene", "brand_compare"}:
        return [
            {"at": 0.0, "duration": min(0.22, duration), "action": "cut", "target": "bridge"},
            {"at": min(0.18, duration * 0.22), "duration": min(0.52, duration * 0.35), "action": "reveal", "target": "keyword", "text": label},
            {"at": min(0.55, duration * 0.58), "duration": min(0.42, duration * 0.25), "action": "pulse", "target": "keyword", "text": label},
        ]
    if component == "takeaway_pulse":
        return [
            {"at": 0.0, "duration": min(0.42, duration), "action": "reveal", "target": "takeaway", "text": label},
            {"at": min(0.7, duration * 0.48), "duration": min(0.52, duration * 0.30), "action": "pulse", "target": "keyword", "text": label},
        ]
    return [
        {"at": 0.0, "duration": min(0.35, duration), "action": "hold", "target": "asset"},
        {"at": min(0.5, duration * 0.28), "duration": min(1.4, duration * 0.55), "action": "pan", "target": "asset"},
    ]


def _transition_for(index: int, shot: Shot, previous: Shot | None) -> tuple[str, str]:
    if index == 0:
        return "cut", "cut"
    if not previous:
        return "cut", "cut"
    if previous.visual_engine == shot.visual_engine and shot.visual_engine in REAL_MATERIAL_ENGINES:
        return "match_cut", "cut"
    if shot.visual_engine == "screenshot":
        return "fade", "cut"
    if shot.visual_engine in {"broll", "clip_search", "screen_capture"}:
        return "cut", "fade"
    return "cut", "cut"


def _build_motion_spec(shot: Shot, segment: Segment | None, *, index: int, previous: Shot | None, max_text: int) -> MotionSpec:
    planned = _motion_spec_from_plan(shot, segment, index=index, previous=previous, max_text=max_text)
    if planned is not None:
        return planned

    component, preset = _motion_role(shot, segment)
    label = _safe_label(segment, shot, limit=max_text)
    transition_in, transition_out = _transition_for(index, shot, previous)
    callouts = []
    if label and shot.visual_engine in {"screenshot", "code_video"}:
        callouts.append({"label": label, "style": "underline" if shot.visual_engine == "screenshot" else "corner", "at": 0.55, "duration": 0.7})
    return MotionSpec.model_validate(
        {
            "visual_spec": "pipi.motion.v1",
            "component": component,
            "preset": preset,
            "source_asset": _source_asset_for_shot(shot, segment),
            "focus_rect": {"x": 0.04, "y": 0.05, "w": 0.92, "h": 0.78},
            "callouts": callouts,
            "transition_in": transition_in,
            "transition_out": transition_out,
            "beats": _beats_for(shot, component, label),
            "duration": max(float(shot.duration or 0.5), 0.5),
        }
    )


def _write_report(state: PipiState, specs: list[dict[str, Any]]) -> None:
    data_dir = Path(state.config.get("data_dir", "./data") if isinstance(state.config, dict) else "./data")
    run_dir = state.to_run_dir(data_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "motion_design_specs.json").write_text(
        json.dumps(specs, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def run(state: PipiState) -> PipiState:
    if not state.storyboard:
        return state

    cfg = _config(state)
    if not cfg.get("enabled", True):
        state.add_decision(
            agent="motion_designer",
            decision_type="motion_design_skipped",
            chosen={"reason": "disabled"},
            confidence=0.8,
        )
        return state

    eligible = {str(item) for item in cfg.get("apply_to_engines") or []}
    max_text = max(0, int(cfg.get("max_screen_text_chars", 8)))
    segments = _segment_by_id(state)
    specs: list[dict[str, Any]] = []
    previous: Shot | None = None
    designed = 0

    for index, shot in enumerate(sorted(state.storyboard.shots, key=lambda item: item.order)):
        if shot.visual_engine not in eligible:
            previous = shot
            continue
        segment = segments.get(shot.segment_id)
        try:
            spec = _build_motion_spec(shot, segment, index=index, previous=previous, max_text=max_text)
        except Exception as exc:
            state.add_error(
                agent="motion_designer",
                severity="warning",
                message=f"shot {shot.shot_id} motion spec failed: {exc}",
            )
            previous = shot
            continue
        shot.motion_spec = spec.model_dump(mode="json")
        shot.transition_in = spec.transition_in
        shot.transition_out = spec.transition_out
        if bool(cfg.get("subtitle_safe", True)) and shot.visual_engine in REAL_MATERIAL_ENGINES:
            shot.caption_overlay = ""
        specs.append(
            {
                "shot_id": shot.shot_id,
                "segment_id": shot.segment_id,
                "visual_engine": shot.visual_engine,
                "motion_spec": shot.motion_spec,
                "motion_prompt_plan": shot.motion_prompt_plan,
            }
        )
        designed += 1
        previous = shot

    if bool(cfg.get("write_report", True)):
        try:
            _write_report(state, specs)
        except Exception as exc:
            state.add_error(agent="motion_designer", severity="warning", message=f"motion design report failed: {exc}")

    state.add_decision(
        agent="motion_designer",
        decision_type="motion_specs",
        chosen={
            "designed": designed,
            "total_shots": len(state.storyboard.shots),
            "eligible_engines": sorted(eligible),
            "report": "motion_design_specs.json" if cfg.get("write_report", True) else "",
        },
        rationale="把已选真实素材/数据镜头翻译成结构化 MotionSpec，供 Remotion/Revideo/Motion Canvas/FFmpeg 执行，避免文本直接驱动丑卡片。",
        confidence=0.78,
    )
    return state
