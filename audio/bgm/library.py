"""BGM 库 - 从本地 data/library/bgm/ 选一首

新建项目还没素材时，使用 ffmpeg 生成简易电子节拍占位
"""
from __future__ import annotations

import random
import subprocess
from pathlib import Path

from core.state import PipiState


def pick_bgm(state: PipiState) -> str | None:
    """选一首 BGM，返回文件路径"""
    output_cfg = dict(((state.config or {}).get("output") or {}))
    for key in ("bgm_path", "music_path"):
        configured = str(output_cfg.get(key) or "").strip()
        if configured and Path(configured).expanduser().exists():
            return str(Path(configured).expanduser().resolve())

    lib_dir = Path(state.config.get("data_dir", "./data")) / "library" / "bgm"
    candidates = []
    if lib_dir.exists():
        for ext in ("*.mp3", "*.m4a", "*.wav"):
            candidates.extend(lib_dir.rglob(ext))

    if candidates:
        return str(random.choice(candidates))

    # 没有素材，生成一个占位 - 简易电子节拍
    placeholder = lib_dir / "_placeholder_beat.mp3"
    placeholder.parent.mkdir(parents=True, exist_ok=True)
    if not placeholder.exists():
        try:
            _generate_placeholder(placeholder, duration=200)
        except Exception:
            return None
    return str(placeholder)


def _generate_placeholder(out_path: Path, duration: int = 180) -> None:
    """ffmpeg 合成简单 sine 波节拍 - 仅占位"""
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi",
        "-i", f"sine=frequency=80:duration={duration}",
        "-f", "lavfi",
        "-i", f"sine=frequency=240:duration={duration}",
        "-filter_complex",
        "[0]volume=0.3[bass];"
        "[1]volume=0.05[hi];"
        "[bass][hi]amix=inputs=2,tremolo=f=2:d=0.4",
        "-c:a", "libmp3lame", "-b:a", "192k",
        str(out_path),
    ]
    subprocess.run(cmd, capture_output=True, check=True, timeout=120)
