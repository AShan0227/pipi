"""Plain black visual filler.

Used when narration has no trustworthy source material. A black hold is better
than inventing an abstract card that looks like evidence.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from core.state import PipiState, Shot


def render(shot: Shot, out_path: str, state: PipiState) -> str:
    sb = state.storyboard
    width, height = sb.resolution if sb else (1080, 1920)
    fps = int(sb.fps if sb else 30)
    duration = max(float(shot.duration or 0.5), 0.5)
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"color=c=0x000000:s={width}x{height}:r={fps}:d={duration:.3f}",
        "-t",
        f"{duration:.3f}",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-r",
        str(fps),
        out_path,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        raise RuntimeError(f"blank render failed: {proc.stderr[:300]}")
    return out_path
