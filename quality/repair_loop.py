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


def _no_fallback_mode(state: PipiState) -> bool:
    return bool(((state.config or {}).get("pipeline", {}) or {}).get("no_fallback_mode", False))


def _missing_visual_fill_cfg(state: PipiState) -> dict[str, Any]:
    cfg = dict(_cfg(state).get("missing_visual_fill") or {})
    cfg.setdefault("enabled", True)
    cfg.setdefault("ai_gen_enabled", True)
    cfg.setdefault("advanced_animation_enabled", True)
    cfg.setdefault("ai_gen_engine", "ai_gen")
    cfg.setdefault("advanced_animation_engine", "vibe_motion")
    cfg.setdefault("prefer_ai_for_evidence", True)
    try:
        default_budget = int(
            (((state.config or {}).get("director") or {}).get("ai_gen_policy") or {}).get("max_shots_per_video", 0)
            or ((state.config or {}).get("video_gen_pool") or {}).get("max_calls_per_run", 0)
            or 4
        )
    except Exception:
        default_budget = 4
    cfg.setdefault("max_ai_gen_shots", max(1, default_budget))
    return cfg


def _generated_visual_counts(state: PipiState) -> dict[str, int]:
    counts = {"ai_gen": 0, "vibe_motion": 0}
    if not state.storyboard:
        return counts
    for shot in state.storyboard.shots:
        if shot.visual_engine in counts:
            counts[shot.visual_engine] += 1
    return counts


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


def _range_key(prefix: str, path_or_url: Any, start: Any, end: Any) -> str | None:
    if not path_or_url:
        return None
    if start in (None, "") or end in (None, ""):
        return None
    try:
        start_f = float(start)
        end_f = float(end)
    except Exception:
        return None
    return f"{prefix}:{path_or_url}:{start_f:.2f}:{end_f:.2f}"


def _stable_identity_key(prefix: str, value: Any) -> str | None:
    cleaned = str(value or "").strip()
    if not cleaned:
        return None
    return f"{prefix}:{cleaned.lower()}"


def _asset_usage_keys(asset: MaterialAsset) -> set[str]:
    metadata = dict(asset.metadata or {})
    keys = {str(asset.asset_id)} if asset.asset_id else set()
    for key in ("clip_key", "source_scene_key", "parent_key", "parent_asset_id"):
        value = metadata.get(key)
        if value:
            keys.add(str(value))
    for prefix, value in (
        ("source_url", asset.source_url),
        ("local_path", asset.local_path),
        ("parent", metadata.get("parent_key") or metadata.get("parent_asset_id")),
    ):
        if key := _stable_identity_key(prefix, value):
            keys.add(key)
    range_key = _range_key(
        "range",
        asset.source_url or asset.local_path,
        metadata.get("start_seconds"),
        metadata.get("end_seconds"),
    )
    if range_key:
        keys.add(range_key)
    return keys


def _prompt_usage_keys(prompt: str | None) -> set[str]:
    try:
        payload = json.loads((prompt or "").strip())
    except Exception:
        return set()
    if not isinstance(payload, dict):
        return set()
    keys: set[str] = set()
    for key in ("asset_id", "clip_key", "source_scene_key", "parent_key", "parent_asset_id"):
        value = payload.get(key)
        if value:
            keys.add(str(value))
    for prefix, value in (
        ("source_url", payload.get("source_url") or payload.get("url")),
        ("local_path", payload.get("local_path")),
        ("parent", payload.get("parent_key") or payload.get("parent_asset_id")),
    ):
        if key := _stable_identity_key(prefix, value):
            keys.add(key)
    range_key = _range_key(
        "range",
        payload.get("source_url") or payload.get("url") or payload.get("local_path"),
        payload.get("start_seconds"),
        payload.get("end_seconds"),
    )
    if range_key:
        keys.add(range_key)
    return keys


def _asset_is_used(asset: MaterialAsset, used: set[str]) -> bool:
    return bool(_asset_usage_keys(asset) & used)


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
        if asset and not _asset_is_used(asset, used) and _asset_ready(asset) and _engine_for_asset(asset):
            candidates.append(asset)
    if candidates:
        return candidates
    if not state.material_pack:
        return []
    # Last resort: same-source URL binding from claim_lineage.
    urls = set(segment.source_urls or [])
    for asset in state.material_pack.assets:
        if _asset_is_used(asset, used) or not _asset_ready(asset) or not _engine_for_asset(asset):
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


def _segment_for_shot(state: PipiState, shot: Shot) -> Segment | None:
    return _segment_map(state.final_script).get(shot.segment_id)


def _generated_prompt(shot: Shot, segment: Segment | None, *, reason: str) -> str:
    parts = [
        getattr(segment, "visual_hint", "") if segment else "",
        getattr(segment, "text", "") if segment else "",
        shot.caption_overlay or "",
        shot.visual_prompt or "",
    ]
    text = re.sub(r"\s+", " ", " ".join(str(part or "") for part in parts)).strip()
    if len(text) > 320:
        text = text[:320]
    purpose = (getattr(segment, "purpose", "") or "").lower() if segment else ""
    if purpose in FACT_PURPOSES:
        suffix = (
            "conceptual non-evidence visual bridge for a factual AI news segment, "
            "do not imitate a screenshot or news source, realistic editorial B-roll, "
            "no readable text, no subtitles, no logos, no watermark"
        )
    else:
        suffix = (
            "cinematic AI news podcast bridge shot, premium editorial style, "
            "subtle motion, no readable text, no subtitles, no logos, no watermark"
        )
    return f"{text or 'AI news visual bridge'}; missing_visual_reason={reason}; {suffix}"


def _vibe_motion_prompt(shot: Shot, segment: Segment | None, *, reason: str) -> str:
    spec = parse_visual_spec(shot.visual_prompt)
    title = ""
    if spec:
        title = spec.title or spec.subtitle or spec.kicker
    title = title or (getattr(segment, "visual_hint", "") if segment else "") or (getattr(segment, "text", "") if segment else "") or "结构动画"
    text = " ".join(
        str(part or "")
        for part in [
            title,
            getattr(segment, "text", "") if segment else "",
            shot.visual_prompt,
        ]
    )
    tokens = re.findall(r"[A-Za-z][A-Za-z0-9.+#/-]{1,24}|[\u4e00-\u9fff]{2,8}|\d[\d,.]*(?:%|％|万|亿|倍|个|家|次)?", text)
    steps: list[str] = []
    for token in tokens:
        if token not in steps:
            steps.append(token)
        if len(steps) >= 4:
            break
    while len(steps) < 4:
        steps.append(["来源", "判断", "影响", "结论"][len(steps)])
    payload = {
        "title": str(title)[:18],
        "steps": steps[:4],
        "keywords": steps[:3],
        "reason": reason,
    }
    return json.dumps(payload, ensure_ascii=False)


def _prefers_advanced_animation(shot: Shot, segment: Segment | None) -> bool:
    purpose = (getattr(segment, "purpose", "") or "").lower() if segment else ""
    spec = parse_visual_spec(shot.visual_prompt)
    if purpose in {"data", "number", "metric"}:
        return True
    if spec and spec.component in DATA_CARD_COMPONENTS:
        return True
    return False


def _set_generated_fill(
    state: PipiState,
    shot: Shot,
    report: dict[str, Any],
    *,
    segment: Segment | None,
    reason: str,
    prefer_animation: bool = False,
) -> bool:
    cfg = _missing_visual_fill_cfg(state)
    if not cfg.get("enabled", True) or _no_fallback_mode(state):
        return False
    counts = _generated_visual_counts(state)
    ai_budget = int(cfg.get("max_ai_gen_shots") or 0)

    def use_ai_gen() -> bool:
        if not cfg.get("ai_gen_enabled", True):
            return False
        if counts["ai_gen"] >= ai_budget:
            return False
        shot.visual_engine = str(cfg.get("ai_gen_engine") or "ai_gen")
        shot.visual_prompt = _generated_prompt(shot, segment, reason=reason)
        shot.caption_overlay = ""
        shot.asset_path = ""
        shot.asset_status = "planned"
        report["missing_visual_ai_gen"] = int(report.get("missing_visual_ai_gen", 0)) + 1
        return True

    def use_vibe_motion() -> bool:
        if not cfg.get("advanced_animation_enabled", True):
            return False
        shot.visual_engine = str(cfg.get("advanced_animation_engine") or "vibe_motion")
        shot.visual_prompt = _vibe_motion_prompt(shot, segment, reason=reason)
        shot.caption_overlay = ""
        shot.asset_path = ""
        shot.asset_status = "planned"
        report["missing_visual_vibe_motion"] = int(report.get("missing_visual_vibe_motion", 0)) + 1
        return True

    if prefer_animation:
        return use_vibe_motion() or use_ai_gen()
    return use_ai_gen() or use_vibe_motion()


def _replace_with_real_or_generated_fill(
    state: PipiState,
    shot: Shot,
    report: dict[str, Any],
    *,
    segment: Segment | None,
    reason: str,
    prefer_animation: bool = False,
) -> bool:
    used = _used_asset_ids(state)
    asset = _next_real_fill_asset(state, segment, used)
    if asset:
        _replace_with_asset(shot, asset)
        report["missing_visual_real_material"] = int(report.get("missing_visual_real_material", 0)) + 1
        return True
    return _set_generated_fill(
        state,
        shot,
        report,
        segment=segment,
        reason=reason,
        prefer_animation=prefer_animation,
    )


def _used_asset_ids(state: PipiState) -> set[str]:
    used: set[str] = set()
    if not state.storyboard:
        return used
    for shot in state.storyboard.shots:
        used.update(_prompt_usage_keys(shot.visual_prompt))
    return used


def _next_real_fill_asset(state: PipiState, segment: Segment | None, used: set[str]) -> MaterialAsset | None:
    if segment:
        candidates = _candidate_assets_for_segment(state, segment, used)
        if candidates:
            return candidates[0]
    if not state.material_pack:
        return None
    ready_assets = [
        asset
        for asset in state.material_pack.assets
        if _asset_ready(asset) and _engine_for_asset(asset)
    ]
    ready_assets.sort(
        key=lambda asset: (
            0 if asset.kind in REAL_VIDEO_KINDS else 1,
            -float(asset.metadata.get("clip_quality_score", 0) or 0) if isinstance(asset.metadata, dict) else 0,
        )
    )
    for asset in ready_assets:
        if not _asset_is_used(asset, used):
            return asset
    return None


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
    material_fillers = 0
    segments = _segment_map(state.final_script)
    used_assets = _used_asset_ids(state)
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
            segment = segments.get(shot.segment_id)
            asset = _next_real_fill_asset(state, segment, used_assets)
            if asset:
                out.append(
                    Shot(
                        shot_id=f"{shot.shot_id}_quality_material_{index}",
                        segment_id=shot.segment_id,
                        order=shot.order,
                        duration=round(fill, 3),
                        visual_engine=_engine_for_asset(asset) or "screenshot",
                        visual_prompt=_asset_prompt(asset),
                        caption_overlay="",
                        transition_in="cut",
                        transition_out=shot.transition_out or "cut",
                        asset_status="pending",
                    )
                )
                used_assets.update(_asset_usage_keys(asset))
                material_fillers += 1
                remaining -= fill
                index += 1
                continue
            filler = Shot(
                shot_id=f"{shot.shot_id}_quality_fill_{index}",
                segment_id=shot.segment_id,
                order=shot.order,
                duration=round(fill, 3),
                visual_engine="blank",
                visual_prompt="quality_repair_no_loop_fill",
                caption_overlay="",
                transition_in="cut",
                transition_out=shot.transition_out or "cut",
                asset_status="pending",
            )
            if _set_generated_fill(
                state,
                filler,
                report,
                segment=segment,
                reason="overlong_action_unit_tail",
                prefer_animation=False,
            ):
                material_fillers += 1
            else:
                blank_fillers += 1
            out.append(filler)
            remaining -= fill
            index += 1
    if capped:
        for order, shot in enumerate(out, start=1):
            shot.order = order
        state.storyboard.shots = out
        report["action_unit_overlong_capped"] = capped
        if blank_fillers:
            report["action_unit_blank_fillers"] = blank_fillers
        if material_fillers:
            report["action_unit_material_fillers"] = material_fillers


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
        segment = _segment_for_shot(state, shot)
        if not _replace_with_real_or_generated_fill(
            state,
            shot,
            report,
            segment=segment,
            reason="material_gap_card",
            prefer_animation=_prefers_advanced_animation(shot, segment),
        ):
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


def _legacy_numeric_cards_allowed(state: PipiState) -> bool:
    """Temporary escape hatch for old benchmark fixtures.

    Production should not keep code_video/text-card engines around just because
    they contain a number. Numeric facts now become overlays or real footage,
    not standalone generated cards.
    """
    return bool(_cfg(state).get("allow_legacy_numeric_code_video", False))


def _repair_text_cards_to_visual_fill(state: PipiState, report: dict[str, Any]) -> None:
    if not state.storyboard:
        return
    blanked = 0
    for shot in state.storyboard.shots:
        if shot.visual_engine not in TEXT_CARD_ENGINES:
            continue
        haystack = f"{shot.caption_overlay or ''} {shot.visual_prompt or ''}"
        marker_card = any(marker in haystack for marker in GENERIC_TEXT_CARD_MARKERS)
        segment = _segment_for_shot(state, shot)
        if (
            _legacy_numeric_cards_allowed(state)
            and not marker_card
            and not parse_visual_spec(shot.visual_prompt)
            and _is_allowed_code_visual(shot)
        ):
            continue
        if not _replace_with_real_or_generated_fill(
            state,
            shot,
            report,
            segment=segment,
            reason="legacy_text_card",
            prefer_animation=_prefers_advanced_animation(shot, segment),
        ):
            shot.visual_engine = "blank"
            shot.visual_prompt = "text_card_generation_disabled"
            shot.caption_overlay = ""
            shot.asset_status = "pending"
        blanked += 1
    if blanked:
        report["text_cards_replaced"] = blanked


def _repair_image_motion_with_real_assets(state: PipiState, report: dict[str, Any]) -> None:
    if not state.storyboard or not state.final_script:
        return
    segments = _segment_map(state.final_script)
    used_assets = _used_asset_ids(state)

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
        if not _replace_with_real_or_generated_fill(
            state,
            shot,
            report,
            segment=segment,
            reason="unbacked_fact_motion",
            prefer_animation=False,
        ):
            shot.visual_engine = "blank"
            shot.visual_prompt = "unbacked_fact_motion_hidden"
            shot.caption_overlay = ""
            shot.asset_status = "pending"
        blanked += 1
    if blanked:
        report["unbacked_fact_motion_replaced"] = blanked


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
        if not _replace_with_real_or_generated_fill(
            state,
            shot,
            report,
            segment=segment,
            reason="decorative_image_motion_placeholder",
            prefer_animation=False,
        ):
            shot.visual_engine = "blank"
            shot.visual_prompt = "decorative_image_motion_hidden"
            shot.caption_overlay = ""
            shot.asset_status = "pending"
        blanked += 1
    if blanked:
        report["decorative_image_motion_replaced"] = blanked


def _repair_blank_material_gaps(state: PipiState, report: dict[str, Any]) -> None:
    if not state.storyboard:
        return
    repaired = 0
    for shot in state.storyboard.shots:
        prompt = str(shot.visual_prompt or "")
        status = str(shot.asset_status or "")
        is_blank_gap = shot.visual_engine == "blank" or "blank" in status
        is_missing_visual = any(
            marker in prompt
            for marker in (
                "material_gap_hidden_no_real_source",
                "quality_repair_no_loop_fill",
                "text_card_generation_disabled",
                "unbacked_fact_motion_hidden",
                "decorative_image_motion_hidden",
            )
        )
        if not (is_blank_gap or is_missing_visual):
            continue
        segment = _segment_for_shot(state, shot)
        if _replace_with_real_or_generated_fill(
            state,
            shot,
            report,
            segment=segment,
            reason="blank_material_gap",
            prefer_animation=_prefers_advanced_animation(shot, segment),
        ):
            repaired += 1
    if repaired:
        report["blank_material_gaps_replaced"] = repaired


def _broll_reuse_keys(shot: Shot) -> set[str]:
    if shot.visual_engine not in {"broll", "clip_search"}:
        return set()
    keys = _prompt_usage_keys(shot.visual_prompt)
    if keys:
        return keys
    prompt = re.sub(r"\s+", " ", str(shot.visual_prompt or "")).strip().lower()
    return {f"prompt:{prompt[:240]}"} if prompt else set()


def _repair_repeated_broll_sources(state: PipiState, report: dict[str, Any]) -> None:
    """Replace repeated source clips before render.

    Director and curator may still hand the same source video to multiple
    segments when material is scarce. That produces the exact "后半段全是同一素材"
    failure the user keeps seeing. Keep the first use, then try another ready
    asset; if nothing exists, let the missing-visual fill policy expose or
    generate a replacement instead of looping the same clip.
    """
    if not state.storyboard:
        return
    seen: set[str] = set()
    replaced = 0
    quarantined = 0
    for shot in sorted(state.storyboard.shots, key=lambda item: item.order):
        keys = _broll_reuse_keys(shot)
        if not keys:
            continue
        if not (keys & seen):
            seen.update(keys)
            continue

        old_engine = shot.visual_engine
        old_prompt = shot.visual_prompt
        segment = _segment_for_shot(state, shot)
        shot.visual_engine = "blank"
        shot.visual_prompt = "repeated_broll_source_quarantined"
        shot.caption_overlay = ""
        shot.asset_status = "pending"
        quarantined += 1
        if _replace_with_real_or_generated_fill(
            state,
            shot,
            report,
            segment=segment,
            reason="repeated_broll_source",
            prefer_animation=False,
        ):
            replaced += 1
            seen.update(_broll_reuse_keys(shot))
        else:
            report.setdefault("repeated_broll_source_examples", []).append(
                {"shot_id": shot.shot_id, "engine": old_engine, "prompt": str(old_prompt or "")[:180]}
            )
    if quarantined:
        report["repeated_broll_sources_quarantined"] = quarantined
    if replaced:
        report["repeated_broll_sources_replaced"] = replaced


def _ensure_unique_shot_ids(state: PipiState, report: dict[str, Any]) -> None:
    if not state.storyboard:
        return
    seen: set[str] = set()
    renamed = 0
    for index, shot in enumerate(sorted(state.storyboard.shots, key=lambda item: item.order), start=1):
        base = str(shot.shot_id or f"shot_{index:03d}")
        candidate = base
        suffix = 2
        while candidate in seen:
            candidate = f"{base}_dup{suffix}"
            suffix += 1
        if candidate != shot.shot_id:
            shot.shot_id = candidate
            renamed += 1
        seen.add(candidate)
    if renamed:
        report["duplicate_shot_ids_renamed"] = renamed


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
    _repair_text_cards_to_visual_fill(state, report)
    _repair_image_motion_with_real_assets(state, report)
    _repair_unbacked_fact_motion_to_blank(state, report)
    _repair_decorative_image_motion_placeholders(state, report)
    _repair_blank_material_gaps(state, report)
    _repair_repeated_broll_sources(state, report)
    # A missing visual can be replaced with a short source clip after the first
    # duration pass, so run the clip-boundary repair once more.
    _repair_overlong_action_unit_broll(state, report)
    _ensure_unique_shot_ids(state, report)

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
            "action_unit_material_fillers",
            "removed_gap_cards",
            "text_cards_replaced",
            "image_motion_replaced_with_real_assets",
            "unbacked_fact_motion_replaced",
            "decorative_image_motion_replaced",
            "blank_material_gaps_replaced",
            "repeated_broll_sources_quarantined",
            "repeated_broll_sources_replaced",
            "duplicate_shot_ids_renamed",
            "missing_visual_real_material",
            "missing_visual_ai_gen",
            "missing_visual_vibe_motion",
        }
    }
    return state, report
