"""B-roll - 从 Pexels/Pixabay 检索免费视频"""
from __future__ import annotations

import subprocess
from pathlib import Path

from apis.stock import pexels_search, pixabay_search
from apis.stock.pexels import download as pexels_download
from core.state import PipiState, Shot


def render(shot: Shot, out_path: str, state: PipiState) -> str:
    aspect = "portrait" if state.target_aspect == "portrait" else "landscape"
    query = shot.visual_prompt or "technology"

    candidates = pexels_search(query, count=5, orientation=aspect)
    if not candidates:
        candidates = pixabay_search(query, count=5)

    if not candidates:
        # 没结果，回落 code_video
        from expression.visual.code_video import render as cv
        return cv(shot, out_path, state)

    # 选最长的
    chosen = sorted(candidates, key=lambda v: v.get("duration", 0) or 0, reverse=True)[0]

    cache_dir = Path(state.config.get("cache_dir", "./data/cache")) / "broll"
    raw_path = cache_dir / f"pexels_{chosen['id']}.mp4"
    if not raw_path.exists():
        try:
            pexels_download(chosen["url"], raw_path)
        except Exception:
            from expression.visual.code_video import render as cv
            return cv(shot, out_path, state)

    # 裁剪到目标时长 + 适配宽高比
    width, height = state.storyboard.resolution if state.storyboard else (1080, 1920)
    target_dur = max(shot.duration, 0.5)

    cmd = [
        "ffmpeg", "-y",
        "-i", str(raw_path),
        "-t", f"{target_dur:.2f}",
        "-vf",
        # 缩放裁剪到目标长宽比，center crop
        f"scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},setsar=1",
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-an",                                  # 不要原音
        out_path,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(f"broll ffmpeg failed: {proc.stderr[:500]}")

    return out_path
