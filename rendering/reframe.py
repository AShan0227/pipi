"""横转竖 / 竖转横 - smart crop

简化版用 center crop + 保留高度。完整版可接 Google AutoFlip。
"""
from __future__ import annotations

import subprocess
from pathlib import Path


def reframe(in_path: str, out_path: str, *, target_aspect: str = "portrait",
            target_w: int = 1080, target_h: int = 1920) -> str:
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    if target_aspect == "portrait":
        w, h = target_w, target_h
    elif target_aspect == "landscape":
        w, h = target_h, target_w
    else:
        w, h = target_w, target_h

    cmd = [
        "ffmpeg", "-y",
        "-i", in_path,
        "-vf",
        f"scale={w}:{h}:force_original_aspect_ratio=increase,"
        f"crop={w}:{h},setsar=1",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "copy",
        out_path,
    ]
    subprocess.run(cmd, capture_output=True, text=True, timeout=180, check=True)
    return out_path
