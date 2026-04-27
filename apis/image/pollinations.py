"""Pollinations.ai - 完全免费图像生成（兜底）

无需 API key
"""
from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

import httpx


def generate(prompt: str, out_path: str, *, width: int = 1024, height: int = 1024) -> str:
    encoded = quote(prompt)
    url = f"https://image.pollinations.ai/prompt/{encoded}?width={width}&height={height}&nologo=true"
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=120) as client:
        r = client.get(url, follow_redirects=True)
        r.raise_for_status()
        out.write_bytes(r.content)
    return str(out)
