"""FLUX.1 (本地 MLX 或 fal.ai)"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path


def generate(prompt: str, out_path: str, *, width: int = 1024, height: int = 1024) -> str:
    """优先本地 mflux，没有就回落 fal.ai 或 pollinations"""
    bin_path = shutil.which("mflux-generate")
    if bin_path:
        cmd = [
            bin_path,
            "--prompt", prompt,
            "--model", "schnell",
            "--width", str(width),
            "--height", str(height),
            "--steps", "4",
            "--output", out_path,
        ]
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if proc.returncode == 0:
            return out_path

    # fal.ai 回落
    fal_key = os.getenv("FAL_KEY")
    if fal_key:
        import httpx
        r = httpx.post(
            "https://fal.run/fal-ai/flux/schnell",
            headers={"Authorization": f"Key {fal_key}"},
            json={"prompt": prompt, "image_size": {"width": width, "height": height}},
            timeout=120,
        )
        r.raise_for_status()
        url = r.json()["images"][0]["url"]
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        with httpx.Client(timeout=120) as c:
            v = c.get(url)
            v.raise_for_status()
            Path(out_path).write_bytes(v.content)
        return out_path

    # 最后兜底
    from apis.image.pollinations import generate as poll
    return poll(prompt, out_path, width=width, height=height)
