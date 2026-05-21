"""Shared policy vocabulary for real-footage editing.

These helpers keep the writing, director, b-roll renderer and segment contract
speaking the same small language: what role a material asset plays, and how its
original audio may be used under the PIPI voiceover.
"""
from __future__ import annotations

from typing import Any


MATERIAL_ROLES = {
    "evidence_primary",
    "context_broll",
    "opening_hook",
    "data_source",
    "bridge",
    "commentary_texture",
    "fallback_candidate",
    "action_demo",
    "detail",
}

SOURCE_AUDIO_POLICIES = {
    "mute",
    "duck",
    "ambience_under",
    "nat_pop",
    "sot_quote",
    "voice_under",
    "feature",
    "replace_foley",
}


def normalize_material_role(value: object, *, default: str = "context_broll") -> str:
    role = str(value or "").strip().lower()
    return role if role in MATERIAL_ROLES else default


def normalize_source_audio_policy(value: object, *, default: str = "duck") -> str:
    policy = str(value or "").strip().lower()
    aliases = {
        "ambience": "ambience_under",
        "ambient": "ambience_under",
        "nat": "nat_pop",
        "natural_pop": "nat_pop",
        "sot": "sot_quote",
        "quote": "sot_quote",
        "under": "voice_under",
        "silence": "mute",
        "silent": "mute",
    }
    policy = aliases.get(policy, policy)
    return policy if policy in SOURCE_AUDIO_POLICIES else default


def role_for_asset_kind(kind: object, *, purpose: object = "", default: str = "context_broll") -> str:
    kind_text = str(kind or "").strip().lower()
    purpose_text = str(purpose or "").strip().lower()
    if purpose_text == "hook":
        return "opening_hook"
    if kind_text == "animation_data":
        return "data_source"
    if kind_text in {"web_screenshot", "open_image", "article"}:
        return "evidence_primary"
    if kind_text in {"semantic_clip", "video_clip", "open_video", "stock_video"}:
        if purpose_text in {"setup", "evidence", "reveal", "main_info"}:
            return "action_demo"
        return "context_broll"
    return normalize_material_role(default)


def source_audio_policy_for_role(role: object, *, default: str = "duck") -> str:
    normalized = normalize_material_role(role)
    if normalized in {"evidence_primary", "data_source", "fallback_candidate", "bridge"}:
        return "mute"
    if normalized == "opening_hook":
        return "nat_pop"
    if normalized in {"action_demo", "detail"}:
        return "duck"
    if normalized == "commentary_texture":
        return "ambience_under"
    return normalize_source_audio_policy(default)


def action_units_from_metadata(metadata: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Return explicit or synthesized action units from material metadata."""
    meta = metadata or {}
    raw_units = meta.get("action_units")
    if isinstance(raw_units, list):
        units = [unit for unit in raw_units if isinstance(unit, dict)]
        if units:
            return units
    start = meta.get("start_seconds")
    end = meta.get("end_seconds")
    if start is None or end is None:
        return []
    try:
        start_f = max(0.0, float(start))
        end_f = float(end)
    except Exception:
        return []
    if end_f <= start_f:
        return []
    unit_id = str(meta.get("source_scene_key") or meta.get("clip_key") or f"au_{start_f:g}_{end_f:g}")
    return [
        {
            "unit_id": unit_id,
            "start_seconds": round(start_f, 3),
            "end_seconds": round(end_f, 3),
            "summary": str(meta.get("scene_summary") or meta.get("visual_summary") or ""),
            "visual_terms": list(meta.get("visual_terms") or []),
            "motion_score": meta.get("motion_score"),
            "audio_presence": str(meta.get("audio_presence") or "unknown"),
            "recommended_use": str(meta.get("material_role") or meta.get("recommended_use") or "context_broll"),
        }
    ]


def preferred_action_unit(metadata: dict[str, Any] | None) -> dict[str, Any] | None:
    units = action_units_from_metadata(metadata)
    if not units:
        return None
    preferred_id = str((metadata or {}).get("action_unit_id") or "")
    if preferred_id:
        for unit in units:
            if str(unit.get("unit_id") or "") == preferred_id:
                return unit
    return units[0]
