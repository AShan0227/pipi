"""Local FFmpeg motion effects for real-source clips.

The presets here are intentionally boring in the best way: no generated images,
no second subtitle layer, no fake source cards. They add short-video editorial
motion to real screenshots and b-roll while preserving the clip duration, so
voice and captions stay locked.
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


def _smooth_punch_filter(width: int, height: int, *, scale: float, seconds: float) -> str:
    scale = max(1.0, min(scale, 1.09))
    seconds = max(0.2, min(seconds, 1.4))
    delta = scale - 1.0
    # Use scale/crop with eval=frame instead of zoompan to avoid the visible
    # micro-jitter that zoompan can introduce on text-heavy evidence shots.
    ease = f"(1+{delta:.4f}*(1-pow(max(0\\,1-min(t/{seconds:.3f}\\,1))\\,3)))"
    return (
        f"scale=w='trunc({width}*{ease}/2)*2':"
        f"h='trunc({height}*{ease}/2)*2':eval=frame,"
        f"crop={width}:{height}:x='(iw-{width})/2':y='(ih-{height})/2',setsar=1"
    )


def _kinetic_drift_filter(
    width: int,
    height: int,
    *,
    scale: float,
    seconds: float,
    x_amp: int = 12,
    y_amp: int = 18,
    tilt_degrees: float = 0.0,
) -> str:
    """Slow pan/tilt motion for real material.

    This is deliberately closer to editorial b-roll handling than a shaky
    camera effect: one slow ease across the shot, no random jitter.
    """
    scale = max(1.0, min(scale, 1.10))
    seconds = max(0.6, min(seconds, 5.0))
    x_amp = max(0, min(x_amp, int(width * (scale - 1.0) * 0.38)))
    y_amp = max(0, min(y_amp, int(height * (scale - 1.0) * 0.34)))
    x_expr = (
        f"max(0\\,min(iw-{width}\\,(iw-{width})/2+"
        f"{x_amp}*sin(2*PI*t/{seconds:.3f})))"
    )
    y_expr = (
        f"max(0\\,min(ih-{height}\\,(ih-{height})/2+"
        f"{y_amp}*(1-cos(2*PI*t/{seconds:.3f}))/2))"
    )
    filters = [
        f"scale=w='trunc({width}*{scale:.4f}/2)*2':h='trunc({height}*{scale:.4f}/2)*2':eval=frame"
    ]
    if abs(tilt_degrees) >= 0.05:
        radians = tilt_degrees * 0.0174533
        filters.append(
            f"rotate='{radians:.5f}*sin(PI*t/{seconds:.3f})':ow=iw:oh=ih:c=0x08090D"
        )
    filters.append(f"crop={width}:{height}:x='{x_expr}':y='{y_expr}',setsar=1")
    return ",".join(filters)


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
        f"drawbox=x=0:y=0:w=iw:h=ih:color={accent}@0.038:t=fill:enable='between(t,0,{flash:.3f})'",
        f"drawbox=x=0:y=0:w=iw:h=5:color={warm}@0.78:t=fill:enable='between(t,0,{flash:.3f})'",
        f"drawbox=x=0:y=ih-6:w=iw:h=6:color={accent}@0.68:t=fill:enable='between(t,{out_start:.3f},{duration:.3f})'",
    ]


def _split_compare_filters(*, warm: str, accent: str, enable: str) -> list[str]:
    return [
        f"drawbox=x=iw/2-2:y=ih*0.14:w=4:h=ih*0.58:color={warm}@0.62:t=fill:enable='{enable}'",
        f"drawbox=x=iw*0.08:y=ih*0.18:w=iw*0.34:h=3:color={accent}@0.48:t=fill:enable='{enable}'",
        f"drawbox=x=iw*0.58:y=ih*0.18:w=iw*0.34:h=3:color={warm}@0.48:t=fill:enable='{enable}'",
    ]


def _source_fade_filters(duration: float) -> list[str]:
    if duration < 1.0:
        return []
    fade = min(0.22, duration / 5)
    return [
        f"fade=t=in:st=0:d={fade:.3f}:alpha=0",
        f"fade=t=out:st={max(0, duration - fade):.3f}:d={fade:.3f}:alpha=0",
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

    width, height, _fps = _resolution(state)
    accent = _ffmpeg_color(cfg.get("accent_color"), "6EE7D8")
    warm = _ffmpeg_color(cfg.get("warm_color"), "FFD60A")
    flash = float(cfg.get("boundary_flash_seconds", 0.14))
    screenshot_scale = float(cfg.get("screenshot_punch_scale", 1.035))
    video_scale = float(cfg.get("video_punch_scale", 1.022))
    screenshot_tilt = float(cfg.get("screenshot_tilt_degrees", 0.45))
    video_tilt = float(cfg.get("video_tilt_degrees", 0.20))
    profile = _effect_profile(shot)
    filters = [base_filter]

    if profile == "evidence_reveal":
        filters.append("eq=contrast=1.035:saturation=1.01")
        if cfg.get("tilt_scroll", True):
            filters.append(
                _kinetic_drift_filter(
                    width,
                    height,
                    scale=max(screenshot_scale, 1.052),
                    seconds=duration,
                    x_amp=16,
                    y_amp=26,
                    tilt_degrees=screenshot_tilt,
                )
            )
        elif cfg.get("punch_in", True):
            filters.append(_smooth_punch_filter(width, height, scale=screenshot_scale, seconds=0.62))
        if cfg.get("evidence_highlight", True):
            filters.extend(_corner_callout_filters(color=warm, enable=f"between(t,0.12,{min(duration, 1.45):.3f})"))
        if cfg.get("scan_reveal", True):
            filters.append(_scan_reveal_filter(color=accent, duration=duration))
    elif profile == "split_compare":
        filters.append("eq=contrast=1.03:saturation=1.025")
        if cfg.get("punch_in", True):
            filters.append(_smooth_punch_filter(width, height, scale=1.018, seconds=0.50))
        filters.extend(_split_compare_filters(warm=warm, accent=accent, enable=f"between(t,0.08,{duration:.3f})"))
    elif profile in {"source_broll", "freeze_callout"}:
        filters.append("eq=contrast=1.025:saturation=1.045")
        filters.append("unsharp=3:3:0.12:3:3:0.0")
        if cfg.get("video_drift", True):
            filters.append(
                _kinetic_drift_filter(
                    width,
                    height,
                    scale=max(video_scale, 1.032),
                    seconds=duration,
                    x_amp=10,
                    y_amp=14,
                    tilt_degrees=video_tilt,
                )
            )
        elif cfg.get("punch_in", True):
            filters.append(_smooth_punch_filter(width, height, scale=video_scale, seconds=0.55))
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

    if cfg.get("source_fade", True):
        filters.extend(_source_fade_filters(duration))
    if cfg.get("boundary_pulse", True):
        filters.extend(_boundary_pulse_filters(accent=accent, warm=warm, duration=duration, flash=flash))
    return ",".join(filters)
