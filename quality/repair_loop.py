"""Deterministic quality repair loop for storyboard-level issues.

The scorecard should not only complain after a render. This module applies a
small set of conservative repairs before voice/visual rendering starts, so bad
cards, overlong shots, and obvious material mismatches are reduced early.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from core.state import MaterialAsset, PipiState, Script, Segment, Shot
from core.visual_spec import parse_visual_spec
from quality.scorecard import score_state


REAL_VIDEO_KINDS = {"semantic_clip", "video_clip", "open_video", "stock_video"}
REAL_SCREEN_KINDS = {"web_screenshot", "open_image"}
FACT_PURPOSES = {"hook", "setup", "reveal", "evidence", "main_info", "data", "counter"}
PLACEHOLDER_PURPOSES = FACT_PURPOSES | {"opinion", "utility", "outro", "cta", "punchline"}
TEXT_CARD_ENGINES = {"code_video", "html_anim", "motion_spec"}
BLOCKED_TEXT_CARD_COMPONENTS = {
    "source_card",
    "quote_card",
    "reaction_card",
    "takeaway_card",
    "transition_card",
    "process_card",
    "material_gap_card",
}
DATA_CARD_COMPONENTS = {"data_card", "timeline_card"}
GENERIC_TEXT_CARD_MARKERS = (
    "背景补充",
    "信息补充",
    "Pipi 背景",
    "最后记住",
    "我的判断",
    "关键背景",
    "关键信息",
    "这一句的重点",
    "听起来很高级",
)


def _cfg(state: PipiState) -> dict[str, Any]:
    return dict(((state.config or {}).get("quality_repair") or {}))


def _enabled(state: PipiState) -> bool:
    return bool(_cfg(state).get("enabled", True))


def _segment_map(script: Script | None) -> dict[str, Segment]:
    if not script:
        return {}
    return {segment.seg_id: segment for segment in script.segments}


def _asset_by_id(state: PipiState) -> dict[str, MaterialAsset]:
    if not state.material_pack:
        return {}
    return {asset.asset_id: asset for asset in state.material_pack.assets}


def _asset_ready(asset: MaterialAsset) -> bool:
    if asset.status != "ready":
        return False
    if asset.kind in REAL_VIDEO_KINDS | REAL_SCREEN_KINDS:
        return bool(asset.local_path and Path(asset.local_path).expanduser().exists())
    return asset.kind == "animation_data"


def _asset_prompt(asset: MaterialAsset) -> str:
    metadata = dict(asset.metadata or {})
    payload = {
        "kind": asset.kind,
        "asset_id": asset.asset_id,
        "title": asset.title,
        "description": asset.description,
        "purpose": asset.purpose,
        "source_url": asset.source_url,
        "local_path": asset.local_path,
        "license": asset.license,
        "attribution": asset.attribution,
        "start_seconds": metadata.get("start_seconds"),
        "end_seconds": metadata.get("end_seconds"),
        "clip_key": metadata.get("clip_key"),
        "parent_key": metadata.get("parent_key") or metadata.get("parent_asset_id"),
        "source_scene_key": metadata.get("source_scene_key"),
        "source_audio_policy": metadata.get("source_audio_policy") or "duck",
    }
    return json.dumps({k: v for k, v in payload.items() if v not in (None, "")}, ensure_ascii=False)


def _engine_for_asset(asset: MaterialAsset) -> str | None:
    if asset.kind in REAL_VIDEO_KINDS:
        return "broll"
    if asset.kind in REAL_SCREEN_KINDS:
        return "screenshot"
    return None


def _candidate_assets_for_segment(state: PipiState, segment: Segment, used: set[str]) -> list[MaterialAsset]:
    assets = _asset_by_id(state)
    candidates: list[MaterialAsset] = []
    for material_id in segment.material_ids:
        asset = assets.get(material_id)
        if asset and asset.asset_id not in used and _asset_ready(asset) and _engine_for_asset(asset):
            candidates.append(asset)
    if candidates:
        return candidates
    if not state.material_pack:
        return []
    # Last resort: same-source URL binding from claim_lineage.
    urls = set(segment.source_urls or [])
    for asset in state.material_pack.assets:
        if asset.asset_id in used or not _asset_ready(asset) or not _engine_for_asset(asset):
            continue
        if urls and asset.source_url in urls:
            candidates.append(asset)
    return candidates


def _replace_with_asset(shot: Shot, asset: MaterialAsset) -> None:
    engine = _engine_for_asset(asset)
    if not engine:
        return
    shot.visual_engine = engine
    shot.visual_prompt = _asset_prompt(asset)
    shot.asset_status = "pending"
    shot.caption_overlay = ""


def _repair_overlong_shots(state: PipiState, report: dict[str, Any]) -> None:
    if not state.storyboard:
        return
    cfg = _cfg(state)
    max_generic = float(cfg.get("max_single_shot_seconds", 6.5))
    max_source = float(cfg.get("max_source_shot_seconds", 3.5))
    repaired = 0
    for shot in state.storyboard.shots:
        limit = max_source if shot.visual_engine in {"screenshot", "screen_capture"} else max_generic
        if shot.duration > limit:
            shot.duration = round(limit, 2)
            repaired += 1
    if repaired:
        report["duration_caps"] = repaired


def _indexed_broll_clip_duration(shot: Shot) -> float | None:
    if shot.visual_engine != "broll":
        return None
    try:
        payload = json.loads((shot.visual_prompt or "").strip())
    except Exception:
        return None
    if not isinstance(payload, dict) or payload.get("kind") not in {"semantic_clip", "video_clip"}:
        return None
    try:
        start = float(payload.get("start_seconds"))
        end = float(payload.get("end_seconds"))
    except Exception:
        return None
    duration = end - start
    return duration if duration > 0.25 else None


def _repair_overlong_action_unit_broll(state: PipiState, report: dict[str, Any]) -> None:
    if not state.storyboard:
        return
    out: list[Shot] = []
    capped = 0
    blank_fillers = 0
    for shot in sorted(state.storyboard.shots, key=lambda item: item.order):
        clip_duration = _indexed_broll_clip_duration(shot)
        if clip_duration is None or float(shot.duration or 0.0) <= clip_duration + 0.35:
            out.append(shot)
            continue
        original = float(shot.duration or 0.0)
        shot.duration = round(max(0.5, clip_duration), 3)
        out.append(shot)
        capped += 1
        remaining = original - shot.duration
        index = 1
        while remaining > 0.3:
            fill = min(5.2, remaining)
            out.append(
                Shot(
                    shot_id=f"{shot.shot_id}_quality_blank_{index}",
                    segment_id=shot.segment_id,
                    order=shot.order,
                    duration=round(fill, 3),
                    visual_engine="blank",
                    visual_prompt="quality_repair_no_loop_blank",
                    caption_overlay="",
                    transition_in="cut",
                    transition_out=shot.transition_out or "cut",
                    asset_status="pending",
                )
            )
            blank_fillers += 1
            remaining -= fill
            index += 1
    if capped:
        for order, shot in enumerate(out, start=1):
            shot.order = order
        state.storyboard.shots = out
        report["action_unit_overlong_capped"] = capped
        report["action_unit_blank_fillers"] = blank_fillers


def _repair_gap_cards_and_text_fallbacks(state: PipiState, report: dict[str, Any]) -> None:
    if not state.storyboard:
        return
    repaired = 0
    for shot in state.storyboard.shots:
        spec = parse_visual_spec(shot.visual_prompt)
        internal_gap = bool(spec and spec.component == "material_gap_card")
        text_fallback = shot.visual_engine == "code_video" and internal_gap
        if not text_fallback:
            continue
        shot.visual_engine = "blank"
        shot.visual_prompt = "material_gap_hidden_no_real_source"
        shot.caption_overlay = ""
        shot.asset_status = "pending"
        repaired += 1
    if repaired:
        report["removed_gap_cards"] = repaired


def _has_number_signal(text: str) -> bool:
    return bool(re.search(r"\d|%|％|倍|亿|万|美元|元|TOP|top|vs|VS", text or ""))


def _is_allowed_code_visual(shot: Shot) -> bool:
    spec = parse_visual_spec(shot.visual_prompt)
    visible = " ".join(
        str(part or "")
        for part in [
            shot.caption_overlay,
            shot.visual_prompt,
            spec.title if spec else "",
            spec.subtitle if spec else "",
            spec.body if spec else "",
            " ".join(f"{k} {v}" for k, v in ((spec.metrics or {}) if spec else {}).items()),
            " ".join(str(item or "") for item in ((spec.items or []) if spec else [])),
        ]
    )
    if spec:
        if spec.component in BLOCKED_TEXT_CARD_COMPONENTS:
            return False
        return spec.component in DATA_CARD_COMPONENTS and _has_number_signal(visible)
    return shot.visual_engine == "code_video" and _has_number_signal(visible)


def _repair_text_cards_to_blank(state: PipiState, report: dict[str, Any]) -> None:
    if not state.storyboard:
        return
    blanked = 0
    for shot in state.storyboard.shots:
        if shot.visual_engine not in TEXT_CARD_ENGINES:
            continue
        haystack = f"{shot.caption_overlay or ''} {shot.visual_prompt or ''}"
        marker_card = any(marker in haystack for marker in GENERIC_TEXT_CARD_MARKERS)
        if not marker_card and _is_allowed_code_visual(shot):
            continue
        shot.visual_engine = "blank"
        shot.visual_prompt = "text_card_generation_disabled"
        shot.caption_overlay = ""
        shot.asset_status = "pending"
        blanked += 1
    if blanked:
        report["text_cards_blanked"] = blanked


def _repair_image_motion_with_real_assets(state: PipiState, report: dict[str, Any]) -> None:
    if not state.storyboard or not state.final_script:
        return
    segments = _segment_map(state.final_script)
    used_assets: set[str] = set()
    for shot in state.storyboard.shots:
        try:
            payload = json.loads((shot.visual_prompt or "").strip())
        except Exception:
            payload = {}
        if isinstance(payload, dict) and payload.get("asset_id"):
            used_assets.add(str(payload.get("asset_id")))

    replaced = 0
    for shot in state.storyboard.shots:
        if shot.visual_engine != "image_motion":
            continue
        segment = segments.get(shot.segment_id)
        if not segment or (segment.purpose or "").lower() not in FACT_PURPOSES:
            continue
        for asset in _candidate_assets_for_segment(state, segment, used_assets):
            _replace_with_asset(shot, asset)
            used_assets.add(asset.asset_id)
            replaced += 1
            break
    if replaced:
        report["image_motion_replaced_with_real_assets"] = replaced


def _repair_unbacked_fact_motion_to_blank(state: PipiState, report: dict[str, Any]) -> None:
    if not state.storyboard or not state.final_script:
        return
    segments = _segment_map(state.final_script)
    blanked = 0
    for shot in state.storyboard.shots:
        if shot.visual_engine != "image_motion":
            continue
        segment = segments.get(shot.segment_id)
        if not segment or (segment.purpose or "").lower() not in FACT_PURPOSES:
            continue
        if _candidate_assets_for_segment(state, segment, used=set()):
            continue
        shot.visual_engine = "blank"
        shot.visual_prompt = "unbacked_fact_motion_hidden"
        shot.caption_overlay = ""
        shot.asset_status = "pending"
        blanked += 1
    if blanked:
        report["unbacked_fact_motion_blanked"] = blanked


def _segment_has_real_visual(state: PipiState, shot: Shot) -> bool:
    if not state.storyboard:
        return False
    for other in state.storyboard.shots:
        if other is shot or other.segment_id != shot.segment_id:
            continue
        if other.visual_engine in {"broll", "clip_search", "screenshot", "screen_capture"}:
            return True
    return False


def _repair_decorative_image_motion_placeholders(state: PipiState, report: dict[str, Any]) -> None:
    if not state.storyboard or not state.final_script:
        return
    segments = _segment_map(state.final_script)
    blanked = 0
    placeholder_markers = (
        "abstract newsroom",
        "abstract source",
        "workflow background",
        "real-material bridge",
        "no readable text",
        "no title card",
        "image_motion local",
    )
    for shot in state.storyboard.shots:
        if shot.visual_engine != "image_motion":
            continue
        segment = segments.get(shot.segment_id)
        purpose = (segment.purpose or "").lower() if segment else ""
        prompt = str(shot.visual_prompt or "").lower()
        looks_like_placeholder = any(marker in prompt for marker in placeholder_markers)
        if not looks_like_placeholder:
            continue
        if purpose not in PLACEHOLDER_PURPOSES and not _segment_has_real_visual(state, shot):
            continue
        shot.visual_engine = "blank"
        shot.visual_prompt = "decorative_image_motion_hidden"
        shot.caption_overlay = ""
        shot.asset_status = "pending"
        blanked += 1
    if blanked:
        report["decorative_image_motion_blanked"] = blanked


def repair_state(state: PipiState) -> tuple[PipiState, dict[str, Any]]:
    """Apply pre-render repairs and return a machine-readable report."""
    before = score_state(state)
    report: dict[str, Any] = {
        "enabled": _enabled(state),
        "before_score": before.get("score"),
        "before_issues": before.get("issues", []),
    }
    if not _enabled(state) or not state.storyboard:
        return state, report

    _repair_overlong_shots(state, report)
    _repair_overlong_action_unit_broll(state, report)
    _repair_gap_cards_and_text_fallbacks(state, report)
    _repair_text_cards_to_blank(state, report)
    _repair_image_motion_with_real_assets(state, report)
    _repair_unbacked_fact_motion_to_blank(state, report)
    _repair_decorative_image_motion_placeholders(state, report)

    after = score_state(state)
    report["after_score"] = after.get("score")
    report["after_issues"] = after.get("issues", [])
    report["actions"] = {
        key: value
        for key, value in report.items()
        if key in {
            "duration_caps",
            "action_unit_overlong_capped",
            "action_unit_blank_fillers",
            "removed_gap_cards",
            "text_cards_blanked",
            "image_motion_replaced_with_real_assets",
            "unbacked_fact_motion_blanked",
            "decorative_image_motion_blanked",
        }
    }
    return state, report
