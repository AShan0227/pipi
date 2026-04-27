"""把 ASS 字幕烧到视频上"""
from __future__ import annotations

import subprocess
from pathlib import Path


def burn(in_video: str, ass_file: str, out_video: str) -> str:
    Path(out_video).parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y",
        "-i", in_video,
        "-vf", f"ass={ass_file}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "copy",
        out_video,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if proc.returncode != 0:
        raise RuntimeError(f"caption burn failed: {proc.stderr[:500]}")
    return out_video
