"""Per-segment production contract for the Evidence-to-Clip pipeline.

The contract is the hand-off document between writing, material selection,
editing, voice, and subtitles. It is deliberately plain JSON so humans can
inspect it and future agents can score or repair it.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from core.footage_policy import (
    action_units_from_metadata,
    normalize_material_role,
    normalize_source_audio_policy,
    role_for_asset_kind,
    source_audio_policy_for_role,
)
from core.state import PipiState, Segment, Shot


_MATERIAL_ID_RE = re.compile(r"\b(?:material_id|asset_id)=([A-Za-z0-9_.:-]+)")


def _gap_seconds(state: PipiState) -> float:
    cfg = ((state.config or {}).get("output", {}) or {}).get("subtitles", {}) or {}
    try:
        return max(0.0, min(0.35, float(cfg.get("inter_segment_gap_seconds", 0.12))))
    except Exception:
        return 0.12


def _needs_by_segment(state: PipiState) -> dict[str, dict[str, Any]]:
    return {
        str(row.get("segment_id") or ""): row
        for row in ((state.story_package or {}).get("visual_needs") or [])
        if isinstance(row, dict)
    }


def _backfill_by_segment(state: PipiState) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for row in ((state.story_package or {}).get("material_backfill_requests") or []):
        if not isinstance(row, dict):
            continue
        seg_id = str(row.get("segment_id") or "")
        if not seg_id:
            continue
        out.setdefault(seg_id, []).append(row)
    return out


def _shots_by_segment(state: PipiState) -> dict[str, list[Shot]]:
    grouped: dict[str, list[Shot]] = {}
    for shot in sorted((state.storyboard.shots if state.storyboard else []), key=lambda item: item.order):
        grouped.setdefault(shot.segment_id, []).append(shot)
    return grouped


def _asset_lookup(state: PipiState) -> dict[str, dict[str, Any]]:
    lookup: dict[str, dict[str, Any]] = {}
    if not state.material_pack:
        return lookup
    for asset in state.material_pack.assets:
        lookup[asset.asset_id] = {
            "asset_id": asset.asset_id,
            "kind": asset.kind,
            "provider": asset.provider,
            "title": asset.title,
            "source_url": asset.source_url,
            "local_path": asset.local_path,
            "status": asset.status,
            "material_role": normalize_material_role(
                asset.metadata.get("material_role") if asset.metadata else None,
                default=role_for_asset_kind(asset.kind, purpose=asset.purpose),
            ),
            "source_audio_policy": normalize_source_audio_policy(
                (asset.metadata or {}).get("source_audio_policy") or (asset.metadata or {}).get("audio_policy"),
                default=source_audio_policy_for_role(
                    normalize_material_role(
                        (asset.metadata or {}).get("material_role"),
                        default=role_for_asset_kind(asset.kind, purpose=asset.purpose),
                    )
                ),
            ),
            "action_units": action_units_from_metadata(asset.metadata),
        }
    return lookup


def _ids_from_visual_prompt(prompt: str) -> list[str]:
    ids: list[str] = []
    for match in _MATERIAL_ID_RE.finditer(prompt or ""):
        ids.append(match.group(1))
    try:
        payload = json.loads(prompt)
    except Exception:
        payload = None
    if isinstance(payload, dict):
        for key in ("material_id", "asset_id", "source_asset_id"):
            value = payload.get(key)
            if value:
                ids.append(str(value))
        for key in ("material_ids", "asset_ids"):
            values = payload.get(key)
            if isinstance(values, list):
                ids.extend(str(value) for value in values if value)
    return list(dict.fromkeys(ids))


def _prompt_payload(prompt: str) -> dict[str, Any]:
    try:
        payload = json.loads(prompt or "")
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _shot_contract(shot: Shot, asset_lookup: dict[str, dict[str, Any]]) -> dict[str, Any]:
    material_ids = _ids_from_visual_prompt(shot.visual_prompt)
    payload = _prompt_payload(shot.visual_prompt)
    material_role = normalize_material_role(
        payload.get("material_role"),
        default=role_for_asset_kind(payload.get("kind") or shot.visual_engine),
    )
    audio_policy = normalize_source_audio_policy(
        payload.get("source_audio_policy") or payload.get("audio_policy"),
        default=source_audio_policy_for_role(material_role),
    )
    action_unit_id = str(payload.get("action_unit_id") or "")
    script_action_unit_id = str(getattr(shot, "action_unit_id", "") or payload.get("script_action_unit_id") or "")
    action_unit = None
    for material_id in material_ids:
        material = asset_lookup.get(material_id)
        if not material:
            continue
        units = material.get("action_units") or []
        if action_unit_id:
            action_unit = next((unit for unit in units if str(unit.get("unit_id") or "") == action_unit_id), None)
        if action_unit is None and units:
            action_unit = units[0]
        if action_unit is not None:
            break
    return {
        "shot_id": shot.shot_id,
        "order": shot.order,
        "duration_seconds": round(float(shot.duration or 0.0), 3),
        "visual_engine": shot.visual_engine,
        "asset_path": shot.asset_path,
        "asset_status": shot.asset_status,
        "transition_in": shot.transition_in,
        "transition_out": shot.transition_out,
        "material_role": material_role,
        "source_audio_policy": audio_policy,
        "action_unit_id": action_unit_id,
        "script_action_unit_id": script_action_unit_id,
        "action_unit": action_unit,
        "material_ids": material_ids,
        "materials": [asset_lookup[mid] for mid in material_ids if mid in asset_lookup],
    }


def _segment_contract(
    state: PipiState,
    segment: Segment,
    *,
    start_seconds: float,
    needs: dict[str, dict[str, Any]],
    backfill: dict[str, list[dict[str, Any]]],
    shots: dict[str, list[Shot]],
    asset_lookup: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    voice = next((clip for clip in state.voice_clips if clip.segment_id == segment.seg_id), None)
    lineage = segment.claim_lineage
    need = needs.get(segment.seg_id, {})
    segment_shots = shots.get(segment.seg_id, [])
    script_action_units = [
        unit.model_dump()
        for unit in getattr(state, "action_units", [])
        if unit.segment_id == segment.seg_id
    ]
    duration = float(voice.duration if voice else segment.estimated_duration or 0.0)
    requires_real_material = bool(need.get("real_material_required"))
    support_level = str(getattr(lineage, "support_level", "") or "")
    coverage_status = str(need.get("coverage_status") or "unknown")
    has_supported_fact = (
        not requires_real_material
        or support_level in {"source", "ambient", "commentary"}
        or coverage_status in {"covered", "covered_by_graphic"}
    )
    bound_assets = [asset_lookup[mid] for mid in segment.material_ids if mid in asset_lookup]
    return {
        "contract_version": "segment_contract_v1",
        "segment_id": segment.seg_id,
        "order": segment.order,
        "purpose": segment.purpose,
        "script_text": segment.text,
        "speaker": segment.speaker.value,
        "timeline": {
            "start_seconds": round(start_seconds, 3),
            "end_seconds": round(start_seconds + duration, 3),
            "duration_seconds": round(duration, 3),
            "inter_segment_gap_policy": "configured_after_segment_except_last",
        },
        "material_binding": {
            "requires_real_material": requires_real_material,
            "coverage_status": coverage_status,
            "matched_assets": need.get("matched_assets") or [],
            "evidence_ids": list(segment.evidence_ids),
            "material_ids": list(segment.material_ids),
            "source_urls": list(segment.source_urls),
            "claim_lineage": lineage.model_dump() if lineage else None,
            "backfill_requests": backfill.get(segment.seg_id, []),
            "bound_assets": bound_assets,
            "material_roles": list(dict.fromkeys(str(asset.get("material_role") or "") for asset in bound_assets if asset.get("material_role"))),
            "source_audio_policies": list(dict.fromkeys(str(asset.get("source_audio_policy") or "") for asset in bound_assets if asset.get("source_audio_policy"))),
        },
        "voice": {
            "has_voice": voice is not None,
            "audio_path": voice.audio_path if voice else "",
            "duration_seconds": round(float(voice.duration), 3) if voice else 0.0,
            "word_timestamp_count": len(voice.word_timestamps) if voice else 0,
            "word_timestamp_source": getattr(voice, "word_timestamp_source", "") if voice else "",
            "alignment_backend": getattr(voice, "alignment_backend", "") if voice else "",
        },
        "action_units": script_action_units,
        "visual": {
            "has_storyboard_shots": bool(segment_shots),
            "shots": [_shot_contract(shot, asset_lookup) for shot in segment_shots],
        },
        "subtitle": {
            "source": "voice_aligned_script_text",
            "text": segment.text,
            "position": "fixed_subtitle_band",
            "burned_after_clean_video": True,
        },
        "checks": {
            "has_voice": voice is not None,
            "has_visual": bool(segment_shots),
            "has_supported_fact": has_supported_fact,
            "needs_backfill": requires_real_material and coverage_status in {"missing", "partial"},
            "can_render_segment": bool(voice and segment_shots),
        },
    }


def build_segment_contracts(state: PipiState) -> list[dict[str, Any]]:
    if not state.final_script:
        return []
    needs = _needs_by_segment(state)
    backfill = _backfill_by_segment(state)
    shots = _shots_by_segment(state)
    asset_lookup = _asset_lookup(state)
    gap = _gap_seconds(state)
    cursor = 0.0
    rows: list[dict[str, Any]] = []
    segments = list(state.final_script.segments)
    for index, segment in enumerate(segments):
        row = _segment_contract(
            state,
            segment,
            start_seconds=cursor,
            needs=needs,
            backfill=backfill,
            shots=shots,
            asset_lookup=asset_lookup,
        )
        rows.append(row)
        duration = float(row["timeline"]["duration_seconds"] or 0.0)
        cursor += duration
        if index < len(segments) - 1:
            cursor += gap
    return rows


def refresh_segment_contracts(state: PipiState, *, stage: str = "pipeline") -> Path | None:
    contracts = build_segment_contracts(state)
    state.segment_contracts = contracts
    if state.story_package is not None:
        state.story_package["segment_contracts"] = contracts
        state.story_package["segment_contract_stage"] = stage
    if not contracts:
        return None
    run_dir = state.to_run_dir(Path((state.config or {}).get("data_dir", "./data")))
    path = run_dir / "segment_contracts.json"
    payload = {
        "run_id": state.run_id,
        "stage": stage,
        "contracts": contracts,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    stage_path = run_dir / f"segment_contracts_{stage}.json"
    stage_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path
