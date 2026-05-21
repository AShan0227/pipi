"""Montage polish for PIPI's mixed real-source timeline.

The goal is not flashy transitions. We keep every clip's duration unchanged so
voice/subtitle timing stays locked, then add subtle cut markers and source
emphasis directly on the prepared visual stem.
"""
from __future__ import annotations

from typing import Any

from core.state import PipiState, Shot
from rendering.motion_effects import REAL_MATERIAL_ENGINES, motion_effect_filter


DEFAULT_REAL_MATERIAL_ENGINES = REAL_MATERIAL_ENGINES


def montage_config(state: PipiState | None) -> dict[str, Any]:
    cfg: dict[str, Any] = {}
    if state and state.config:
        output_cfg = state.config.get("output", {}) or {}
        cfg = dict(output_cfg.get("montage") or {})
    return cfg


def is_montage_enabled(state: PipiState | None) -> bool:
    cfg = montage_config(state)
    return bool(cfg.get("enabled", False))


def _engine_set(value: object) -> set[str]:
    if isinstance(value, (list, tuple, set)):
        return {str(item).strip() for item in value if str(item).strip()}
    if isinstance(value, str):
        return {item.strip() for item in value.split(",") if item.strip()}
    return set(DEFAULT_REAL_MATERIAL_ENGINES)


def should_polish_shot(shot: Shot | None, state: PipiState | None) -> bool:
    if not shot or not is_montage_enabled(state):
        return False
    cfg = montage_config(state)
    engines = _engine_set(cfg.get("apply_to_engines"))
    if str(shot.visual_engine or "") not in engines:
        return False
    # Avoid polishing synthetic information cards. They already have their own
    # animation language and extra frames make them feel like fake evidence.
    if str(shot.visual_engine or "") in {"code_video", "animation", "html_anim", "comfy_image"}:
        return False
    return True


def montage_video_filter(
    base_filter: str,
    *,
    shot: Shot | None,
    state: PipiState | None,
    duration: float,
) -> str:
    """Append non-destructive montage polish to an ffmpeg video filter chain."""
    if not should_polish_shot(shot, state):
        return base_filter
    return motion_effect_filter(base_filter, shot=shot, state=state, duration=duration)
