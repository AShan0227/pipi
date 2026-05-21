"""B-roll - 从 Pexels/Pixabay 检索免费视频"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from apis.stock import pexels_search, pixabay_search
from apis.stock.pexels import download as pexels_download
from core.footage_policy import normalize_source_audio_policy, source_audio_policy_for_role
from core.state import PipiState, Shot
from expression.visual import image_motion


def _fallback_no_text_image_motion(shot: Shot, out_path: str, state: PipiState) -> str:
    shot.visual_prompt = (
        "AI news documentary b-roll, product interface and newsroom workflow context, "
        "stable vertical frame, no readable text, no watermark"
    )
    shot.caption_overlay = ""
    shot.asset_status = "ready_fallback_image_motion"
    return image_motion.render(shot, out_path, state)


def _prompt_payload(prompt: str) -> dict:
    raw = (prompt or "").strip()
    if not raw.startswith("{"):
        return {}
    try:
        payload = json.loads(raw)
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _resolve_local_video(prompt: str, state: PipiState) -> Path | None:
    raw = (prompt or "").strip()
    if not raw:
        return None

    candidates: list[str] = []
    payload = _prompt_payload(raw)
    if payload:
        candidates.extend(
            str(payload.get(key) or "").strip()
            for key in ("local_path", "path", "video_path")
        )
    else:
        candidates.append(raw)

    base_dirs = [
        Path.cwd(),
        Path(state.config.get("data_dir", "./data")).expanduser(),
        Path(state.config.get("cache_dir", "./data/cache")).expanduser(),
    ]
    for candidate in candidates:
        if not candidate:
            continue
        path = Path(candidate).expanduser()
        if path.is_absolute() and path.exists():
            return path
        if path.exists():
            return path
        for base in base_dirs:
            combined = base / path
            if combined.exists():
                return combined
    return None


def _local_video_start_offset(prompt: str, state: PipiState) -> float:
    default_offset = float(
        state.config.get("expression", {}).get("local_broll_start_offset_seconds", 2.0)
    )
    payload = _prompt_payload(prompt)
    if not payload:
        return default_offset
    value = payload.get("start_seconds", payload.get("start", default_offset))
    try:
        return max(0.0, float(value))
    except Exception:
        return default_offset


def _local_video_clip_duration(prompt: str) -> float | None:
    payload = _prompt_payload(prompt)
    if not payload:
        return None
    start = payload.get("start_seconds", payload.get("start"))
    end = payload.get("end_seconds", payload.get("end"))
    try:
        if start is None or end is None:
            return None
        duration = float(end) - float(start)
    except Exception:
        return None
    return duration if duration > 0.2 else None


def _source_audio_cfg(state: PipiState) -> dict:
    expr_cfg = state.config.get("expression", {}) if state.config else {}
    cfg = expr_cfg.get("source_audio", {}) or {}
    return cfg if isinstance(cfg, dict) else {}


def _source_audio_policy(shot: Shot, state: PipiState) -> str:
    cfg = _source_audio_cfg(state)
    payload = _prompt_payload(shot.visual_prompt)
    role_default = source_audio_policy_for_role(payload.get("material_role"), default=cfg.get("policy", "duck"))
    raw = payload.get("source_audio_policy", payload.get("audio_policy", role_default))
    return normalize_source_audio_policy(raw, default=normalize_source_audio_policy(cfg.get("policy", role_default)))


def _source_audio_db_below_voice(policy: str, cfg: dict) -> float:
    try:
        base = float(cfg.get("source_db_below_voice", 22))
    except Exception:
        base = 22.0
    policy = normalize_source_audio_policy(policy)
    key = {
        "duck": "duck_db_below_voice",
        "ambience_under": "ambience_db_below_voice",
        "nat_pop": "nat_pop_db_below_voice",
        "sot_quote": "sot_db_below_voice",
        "voice_under": "voice_under_db_below_voice",
        "feature": "feature_db_below_voice",
    }.get(policy)
    if key and key in cfg:
        try:
            return max(0.0, float(cfg.get(key)))
        except Exception:
            pass
    if policy == "ambience_under":
        return max(base, 26.0)
    if policy == "nat_pop":
        return max(10.0, base - 8.0)
    if policy == "sot_quote":
        return max(6.0, base - 14.0)
    if policy in {"voice_under", "feature"}:
        return max(12.0, base - 6.0)
    return base


def _has_audio_stream(path: Path) -> bool:
    try:
        raw = subprocess.check_output(
            [
                "ffprobe",
                "-v", "error",
                "-select_streams", "a:0",
                "-show_entries", "stream=codec_type",
                "-of", "csv=p=0",
                str(path),
            ],
            text=True,
            timeout=8,
        ).strip()
    except Exception:
        return False
    return bool(raw)


def _source_audio_sidecar_path(out_path: str) -> Path:
    path = Path(out_path)
    return path.with_name(f"{path.stem}.source.m4a")


def attach_source_audio(
    raw_path: Path,
    shot: Shot,
    out_path: str,
    state: PipiState,
    *,
    start_offset: float = 0.0,
    duration: float | None = None,
) -> None:
    """Extract a low-priority original-audio stem for timeline mixing.

    The rendered visual clip stays silent for concat stability; the editor later
    aligns this sidecar under the voice track at a much lower level.
    """
    cfg = _source_audio_cfg(state)
    if cfg.get("enabled", False) is not True:
        return
    policy = _source_audio_policy(shot, state)
    if policy in {"mute", "replace_foley"} or not _has_audio_stream(raw_path):
        return

    target_dur = max(float(duration or shot.duration or 0.5), 0.5)
    audio_path = _source_audio_sidecar_path(out_path)
    fade = min(0.35, target_dur / 4)
    seek_args = ["-ss", f"{start_offset:.2f}"] if start_offset > 0 else []
    cmd = [
        "ffmpeg", "-y",
        "-stream_loop", "-1",
        *seek_args,
        "-i", str(raw_path),
        "-t", f"{target_dur:.2f}",
        "-vn",
        "-af",
        (
            "aresample=44100,"
            f"afade=t=in:d={fade:.2f},"
            f"afade=t=out:st={max(target_dur - fade, 0):.2f}:d={fade:.2f}"
        ),
        "-c:a", "aac",
        "-b:a", "128k",
        str(audio_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
    if proc.returncode != 0 or not audio_path.exists():
        if hasattr(state, "add_error"):
            state.add_error(
                agent="visual",
                severity="warning",
                message=f"source audio extract skipped: {proc.stderr[:180] if proc.stderr else raw_path}",
            )
        return

    db_below = _source_audio_db_below_voice(policy, cfg)
    payload = _prompt_payload(shot.visual_prompt)
    shot.sfx_overlay.append(json.dumps({
        "kind": "source_audio",
        "path": str(audio_path),
        "policy": policy,
        "db_below_voice": db_below,
        "material_role": payload.get("material_role"),
        "action_unit_id": payload.get("action_unit_id"),
        "complete_action": payload.get("complete_action"),
        "action_unit_boundary_source": payload.get("action_unit_boundary_source"),
        "mix_mode": "per_shot_leveled",
    }, ensure_ascii=False))


def _video_aspect_ratio(path: Path) -> float | None:
    try:
        raw = subprocess.check_output(
            [
                "ffprobe",
                "-v", "error",
                "-select_streams", "v:0",
                "-show_entries", "stream=width,height",
                "-of", "csv=s=x:p=0",
                str(path),
            ],
            text=True,
            timeout=8,
        ).strip()
    except Exception:
        return None
    try:
        w, h = [float(part) for part in raw.split("x", 1)]
    except Exception:
        return None
    if w <= 0 or h <= 0:
        return None
    return w / h


def _local_broll_fit_mode(path: Path, state: PipiState) -> str:
    expr_cfg = state.config.get("expression", {}) if state.config else {}
    mode = str(expr_cfg.get("local_broll_fit_mode") or "contain").lower()
    if mode in {"contain", "cover"}:
        return mode
    aspect = _video_aspect_ratio(path)
    if aspect is None:
        return "contain"
    # Square/portrait-ish clips look tiny inside the PIPI shell if we preserve
    # every pixel. Landscape web/UI footage still stays in contain mode so side
    # content is not chopped off.
    return "cover" if aspect <= 1.55 else "contain"


def _layout_safe_fit_size(state: PipiState, width: int, height: int, inset: int) -> tuple[int, int]:
    fit_w = max(320, width - inset * 2)
    fit_h = max(320, height - inset * 2)
    layout_cfg = state.config.get("output", {}).get("layout", {}) if state.config else {}
    expr_cfg = state.config.get("expression", {}) if state.config else {}
    if not layout_cfg.get("enabled") or state.target_aspect != "portrait":
        return fit_w, fit_h
    try:
        main_x = int(layout_cfg.get("main_x", 46))
        main_w = int(layout_cfg.get("main_width", width - main_x * 2))
        main_h = int(layout_cfg.get("main_height", 1060))
    except Exception:
        return fit_w, fit_h

    # The fixed PIPI shell scales the full 9:16 render into a shorter show
    # window and crops vertically. Keep real source footage inside that visible
    # center area before the layout pass gets it.
    visible_source_h = int(main_h * width / max(1, main_w))
    try:
        stage_scale = float(expr_cfg.get("material_stage_scale", layout_cfg.get("material_stage_scale", 1.0)))
    except Exception:
        stage_scale = 1.0
    try:
        visible_margin = int(expr_cfg.get("material_stage_visible_margin", 48))
    except Exception:
        visible_margin = 48
    visible_source_h = max(640, visible_source_h - visible_margin * 2)
    safe_h = max(560, min(fit_h, int(visible_source_h * stage_scale)))
    safe_w = max(560, min(fit_w, int((width - visible_margin * 2) * stage_scale)))
    return safe_w, safe_h


def _preserve_material_filter(
    width: int,
    height: int,
    fps: int,
    *,
    inset: int = 24,
    fit_w: int | None = None,
    fit_h: int | None = None,
    fit_mode: str = "contain",
) -> str:
    """Fit source media without cutting off horizontal UI/webpage content.

    The foreground becomes a framed "screen stage" over a blurred copy of the
    same material. This reads better inside the fixed PIPI show frame than a
    small raw landscape clip floating in the middle.
    """
    fit_w = int(fit_w or max(320, width - inset * 2))
    fit_h = int(fit_h or max(320, height - inset * 2))
    if fit_mode == "cover":
        fg_filter = (
            f"scale={fit_w}:{fit_h}:force_original_aspect_ratio=increase,"
            f"crop={fit_w}:{fit_h},setsar=1"
        )
    else:
        fg_filter = f"scale={fit_w}:{fit_h}:force_original_aspect_ratio=decrease,setsar=1"
    return (
        f"[0:v]split=2[bgsrc][fgsrc];"
        f"[bgsrc]scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},boxblur=28:2,eq=brightness=-0.13:saturation=0.68[bg];"
        f"[fgsrc]{fg_filter}[fg];"
        f"[fg]pad=iw+20:ih+20:10:10:color=0x0B1118,"
        f"drawbox=x=0:y=0:w=iw:h=ih:color=0x6EE7D8@0.42:t=3,"
        f"drawbox=x=18:y=18:w=150:h=5:color=0xFFD60A@0.72:t=fill,"
        f"drawbox=x=iw-168:y=ih-23:w=150:h=5:color=0x6EE7D8@0.52:t=fill[panel];"
        f"[bg][panel]overlay=(W-w)/2:(H-h)/2,setsar=1,fps={fps}[v]"
    )


def _render_local_video(
    raw_path: Path,
    shot: Shot,
    out_path: str,
    state: PipiState,
    *,
    start_offset: float = 0.0,
) -> str:
    width, height = state.storyboard.resolution if state.storyboard else (1080, 1920)
    fps = state.storyboard.fps if state.storyboard else 30
    fit_w, fit_h = _layout_safe_fit_size(state, width, height, inset=24)
    fit_mode = _local_broll_fit_mode(raw_path, state)
    target_dur = max(shot.duration, 0.5)
    payload = _prompt_payload(shot.visual_prompt)
    is_indexed_clip = payload.get("kind") in {"semantic_clip", "video_clip"}
    respect_clip_end = bool(state.config.get("expression", {}).get("respect_semantic_clip_end", True))
    if (is_indexed_clip or respect_clip_end) and (clip_duration := _local_video_clip_duration(shot.visual_prompt)):
        target_dur = max(0.5, min(target_dur, clip_duration))
    seek_args = ["-ss", f"{start_offset:.2f}"] if start_offset > 0 else []

    cmd = [
        "ffmpeg", "-y",
        "-stream_loop", "-1",
        *seek_args,
        "-i", str(raw_path),
        "-t", f"{target_dur:.2f}",
        "-filter_complex", _preserve_material_filter(width, height, fps, fit_w=fit_w, fit_h=fit_h, fit_mode=fit_mode),
        "-map", "[v]",
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-an",
        "-movflags", "+faststart",
        out_path,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(f"local broll ffmpeg failed: {proc.stderr[:500]}")
    shot.asset_status = "ready_local_video"
    attach_source_audio(raw_path, shot, out_path, state, start_offset=start_offset, duration=target_dur)
    return out_path


def render(shot: Shot, out_path: str, state: PipiState) -> str:
    aspect = "portrait" if state.target_aspect == "portrait" else "landscape"
    query = shot.visual_prompt or "technology"

    local_video = _resolve_local_video(query, state)
    if local_video:
        return _render_local_video(
            local_video,
            shot,
            out_path,
            state,
            start_offset=_local_video_start_offset(query, state),
        )

    candidates = pexels_search(query, count=5, orientation=aspect)
    if not candidates:
        candidates = pixabay_search(query, count=5)

    if not candidates:
        return _fallback_no_text_image_motion(shot, out_path, state)

    # 选最长的
    chosen = sorted(candidates, key=lambda v: v.get("duration", 0) or 0, reverse=True)[0]

    cache_dir = Path(state.config.get("cache_dir", "./data/cache")) / "broll"
    raw_path = cache_dir / f"pexels_{chosen['id']}.mp4"
    if not raw_path.exists():
        try:
            pexels_download(chosen["url"], raw_path)
        except Exception:
            return _fallback_no_text_image_motion(shot, out_path, state)

    # 裁剪到目标时长 + 适配宽高比
    width, height = state.storyboard.resolution if state.storyboard else (1080, 1920)
    target_dur = max(shot.duration, 0.5)
    fit_w, fit_h = _layout_safe_fit_size(state, width, height, inset=24)
    fit_mode = _local_broll_fit_mode(raw_path, state)

    cmd = [
        "ffmpeg", "-y",
        "-i", str(raw_path),
        "-t", f"{target_dur:.2f}",
        "-filter_complex", _preserve_material_filter(
            width,
            height,
            state.storyboard.fps if state.storyboard else 30,
            fit_w=fit_w,
            fit_h=fit_h,
            fit_mode=fit_mode,
        ),
        "-map", "[v]",
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-an",                                  # 不要原音
        out_path,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(f"broll ffmpeg failed: {proc.stderr[:500]}")

    return out_path
