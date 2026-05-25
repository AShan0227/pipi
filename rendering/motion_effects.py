"""Local FFmpeg overlay effects for real-source clips.

This module must never move or reframe the underlying source material. PIPI's
default source motion belongs in a separate overlay layer, so the evidence clip
itself stays stable, readable, and aligned with narration.
"""
from __future__ import annotations

import json
import re
from typing import Any

from core.state import PipiState, Shot


REAL_MATERIAL_ENGINES = {"broll", "clip_search", "screenshot", "screen_capture"}


def _ffmpeg_color(value: object, fallback: str) -> str:
    raw = str(value or fallback).strip()
    if raw.startswith("0x") and re.fullmatch(r"0x[0-9a-fA-F]{6}", raw):
        return raw
    raw = raw.lstrip("#")
    if not re.fullmatch(r"[0-9a-fA-F]{6}", raw):
        raw = fallback.lstrip("#").replace("0x", "")
    return f"0x{raw.upper()}"


def motion_effects_config(state: PipiState | None) -> dict[str, Any]:
    output_cfg = ((state.config or {}).get("output", {}) if state and state.config else {}) or {}
    cfg = dict(output_cfg.get("motion_effects") or {})
    montage_cfg = dict(output_cfg.get("montage") or {})
    for key in ("accent_color", "warm_color", "min_duration_seconds"):
        if key not in cfg and key in montage_cfg:
            cfg[key] = montage_cfg[key]
    return cfg


def is_motion_effects_enabled(state: PipiState | None) -> bool:
    cfg = motion_effects_config(state)
    return bool(cfg.get("enabled", False))


def _resolution(state: PipiState | None) -> tuple[int, int, int]:
    try:
        if state and state.storyboard:
            w, h = state.storyboard.resolution
            return int(w), int(h), int(state.storyboard.fps)
    except Exception:
        pass
    return 1080, 1920, 30


def _shot_payload(shot: Shot | None) -> dict[str, Any]:
    raw = str(getattr(shot, "visual_prompt", "") or "").strip()
    if not raw.startswith("{"):
        return {}
    try:
        payload = json.loads(raw)
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _shot_text(shot: Shot | None) -> str:
    payload = _shot_payload(shot)
    parts = [
        str(getattr(shot, "visual_engine", "") or ""),
        str(getattr(shot, "visual_prompt", "") or ""),
        str(payload.get("title") or ""),
        str(payload.get("description") or ""),
        str(payload.get("purpose") or ""),
        str(payload.get("query") or ""),
    ]
    return " ".join(parts).lower()


def _corner_callout_filters(*, color: str, enable: str, inset: int = 64, length: int = 128, thickness: int = 5) -> list[str]:
    x0 = inset
    y0 = inset
    return [
        f"drawbox=x={x0}:y={y0}:w={length}:h={thickness}:color={color}@0.86:t=fill:enable='{enable}'",
        f"drawbox=x={x0}:y={y0}:w={thickness}:h={length}:color={color}@0.86:t=fill:enable='{enable}'",
        f"drawbox=x=iw-{x0}-{length}:y={y0}:w={length}:h={thickness}:color={color}@0.72:t=fill:enable='{enable}'",
        f"drawbox=x=iw-{x0}-{thickness}:y={y0}:w={thickness}:h={length}:color={color}@0.72:t=fill:enable='{enable}'",
    ]


def _scan_reveal_filter(*, color: str, duration: float, alpha: float = 0.16) -> str:
    travel = max(duration, 0.5)
    return (
        f"drawbox=x=0:y='ih*(0.18+0.56*min(t/{travel:.3f}\\,1))':"
        f"w=iw:h=2:color={color}@{alpha:.2f}:t=fill"
    )


def _boundary_pulse_filters(*, accent: str, warm: str, duration: float, flash: float) -> list[str]:
    flash = max(0.04, min(flash, duration / 4))
    out_start = max(0.0, duration - flash)
    return [
        f"drawbox=x=0:y=0:w=iw:h=5:color={warm}@0.78:t=fill:enable='between(t,0,{flash:.3f})'",
        f"drawbox=x=0:y=ih-6:w=iw:h=6:color={accent}@0.68:t=fill:enable='between(t,{out_start:.3f},{duration:.3f})'",
    ]


def _split_compare_filters(*, warm: str, accent: str, enable: str) -> list[str]:
    return [
        f"drawbox=x=iw/2-2:y=ih*0.14:w=4:h=ih*0.58:color={warm}@0.62:t=fill:enable='{enable}'",
        f"drawbox=x=iw*0.08:y=ih*0.18:w=iw*0.34:h=3:color={accent}@0.48:t=fill:enable='{enable}'",
        f"drawbox=x=iw*0.58:y=ih*0.18:w=iw*0.34:h=3:color={warm}@0.48:t=fill:enable='{enable}'",
    ]


def _effect_profile(shot: Shot | None) -> str:
    engine = str(getattr(shot, "visual_engine", "") or "")
    text = _shot_text(shot)
    if "compare" in text or "对比" in text or "vs" in text:
        return "split_compare"
    if engine in {"screenshot", "screen_capture"}:
        return "evidence_reveal"
    if engine in {"broll", "clip_search"}:
        if "freeze" in text or "标注" in text or "callout" in text:
            return "freeze_callout"
        return "source_broll"
    return "none"


def motion_effect_filter(
    base_filter: str,
    *,
    shot: Shot | None,
    state: PipiState | None,
    duration: float,
) -> str:
    """Append FFmpeg-only editorial effects without changing duration."""
    if not shot or not is_motion_effects_enabled(state):
        return base_filter
    engine = str(getattr(shot, "visual_engine", "") or "")
    if engine not in REAL_MATERIAL_ENGINES:
        return base_filter

    cfg = motion_effects_config(state)
    try:
        min_duration = float(cfg.get("min_duration_seconds", 0.8))
    except Exception:
        min_duration = 0.8
    if duration < min_duration:
        return base_filter

    accent = _ffmpeg_color(cfg.get("accent_color"), "6EE7D8")
    warm = _ffmpeg_color(cfg.get("warm_color"), "FFD60A")
    flash = float(cfg.get("boundary_flash_seconds", 0.14))
    profile = _effect_profile(shot)
    filters = [base_filter]

    if profile == "evidence_reveal":
        if cfg.get("evidence_highlight", True):
            filters.extend(_corner_callout_filters(color=warm, enable=f"between(t,0.12,{min(duration, 1.45):.3f})"))
        if cfg.get("scan_reveal", True):
            filters.append(_scan_reveal_filter(color=accent, duration=duration))
    elif profile == "split_compare":
        filters.extend(_split_compare_filters(warm=warm, accent=accent, enable=f"between(t,0.08,{duration:.3f})"))
    elif profile in {"source_broll", "freeze_callout"}:
        if cfg.get("callout_arrows", True):
            enable = f"between(t,0.10,{min(duration, 1.25):.3f})"
            filters.append(
                f"drawbox=x='iw*0.09':y='ih*0.16':w='iw*0.28':h=4:"
                f"color={warm}@0.72:t=fill:enable='{enable}'"
            )
            filters.append(
                f"drawbox=x='iw*0.09':y='ih*0.16':w=4:h='ih*0.10':"
                f"color={warm}@0.72:t=fill:enable='{enable}'"
            )
        if profile == "freeze_callout":
            filters.extend(_corner_callout_filters(color=accent, enable=f"between(t,0.0,{min(duration, 1.0):.3f})", inset=48, length=96))
        if cfg.get("scan_reveal", True):
            filters.append(_scan_reveal_filter(color=accent, duration=duration, alpha=0.10))

    if cfg.get("boundary_pulse", False):
        filters.extend(_boundary_pulse_filters(accent=accent, warm=warm, duration=duration, flash=flash))
    return ",".join(filters)
