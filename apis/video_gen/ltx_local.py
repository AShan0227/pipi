"""LTX-Video 本地 MLX 推理 (M-series Mac)

参考: https://github.com/james-see/ltx-video-mac
依赖: mlx-video 或 ltx-video-mac
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path


def generate(prompt: str, kwargs: dict) -> str:
    """通过子进程调用本地安装的 ltx-video-mac

    需要先 pip install mlx-video 并下载模型权重
    """
    out_path = kwargs["out_path"]
    duration = kwargs.get("duration", 5.0)
    aspect = kwargs.get("aspect", "portrait")
    width, height = (1080, 1920) if aspect == "portrait" else (1920, 1080)

    bin_path = shutil.which("ltx-video") or os.getenv("LTX_VIDEO_BIN")
    if not bin_path:
        raise RuntimeError(
            "ltx-video CLI 未找到，请安装: pip install mlx-video "
            "或设置 LTX_VIDEO_BIN 指向 ltx-video-mac 二进制"
        )

    cmd = [
        bin_path,
        "--prompt", prompt,
        "--width", str(width),
        "--height", str(height),
        "--duration", str(duration),
        "--out", out_path,
    ]
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    if proc.returncode != 0:
        raise RuntimeError(f"ltx-video 失败: {proc.stderr}")
    return out_path
