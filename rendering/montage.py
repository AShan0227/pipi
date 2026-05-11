"""Montage polish for PIPI's mixed real-source timeline.

The goal is not flashy transitions. We keep every clip's duration unchanged so
voice/subtitle timing stays locked, then add subtle cut markers and source
emphasis directly on the prepared visual stem.
"""
from __future__ import annotations

import re
from typing import Any

from core.state import PipiState, Shot


DEFAULT_REAL_MATERIAL_ENGINES = {"broll", "clip_search", "screenshot", "screen_capture"}


def montage_config(state: PipiState | None) -> dict[str, Any]:
    cfg: dict[str, Any] = {}
    if state and state.config:
        output_cfg = state.config.get("output", {}) or {}
        cfg = dict(output_cfg.get("montage") or {})
    return cfg


def is_montage_enabled(state: PipiState | None) -> bool:
    cfg = montage_config(state)
    return bool(cfg.get("enabled", True))


def _ffmpeg_color(value: object, fallback: str) -> str:
    raw = str(value or fallback).strip()
    if raw.startswith("0x") and re.fullmatch(r"0x[0-9a-fA-F]{6}", raw):
        return raw
    raw = raw.lstrip("#")
    if not re.fullmatch(r"[0-9a-fA-F]{6}", raw):
        raw = fallback.lstrip("#").replace("0x", "")
    return f"0x{raw.upper()}"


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
    cfg = montage_config(state)
    try:
        min_duration = float(cfg.get("min_duration_seconds", 0.8))
    except Exception:
        min_duration = 0.8
    if duration < min_duration:
        return base_filter

    try:
        flash = float(cfg.get("boundary_flash_seconds", 0.16))
    except Exception:
        flash = 0.16
    flash = max(0.04, min(flash, duration / 4))
    out_start = max(0.0, duration - flash)
    accent = _ffmpeg_color(cfg.get("accent_color"), "6EE7D8")
    warm = _ffmpeg_color(cfg.get("warm_color"), "FFD60A")
    engine = str(getattr(shot, "visual_engine", "") or "")

    filters = [base_filter]
    if engine in {"broll", "clip_search"}:
        filters.append("eq=contrast=1.025:saturation=1.045")
        filters.append("unsharp=3:3:0.14:3:3:0.0")
    elif engine in {"screenshot", "screen_capture"}:
        filters.append("eq=contrast=1.035:saturation=1.01")

    # A short color pulse reads as a deliberate cut while preserving timing.
    filters.extend([
        f"drawbox=x=0:y=0:w=iw:h=ih:color={accent}@0.045:t=fill:enable='between(t,0,{flash:.3f})'",
        f"drawbox=x=0:y=0:w=iw:h=7:color={warm}@0.88:t=fill:enable='between(t,0,{flash:.3f})'",
        f"drawbox=x=0:y=ih-8:w=iw:h=8:color={accent}@0.78:t=fill:enable='between(t,{out_start:.3f},{duration:.3f})'",
    ])
    if engine in {"broll", "clip_search"}:
        filters.append(
            f"drawbox=x=iw-12:y=0:w=12:h=ih:color={accent}@0.28:t=fill:enable='between(t,0,{flash:.3f})'"
        )
    return ",".join(filters)
