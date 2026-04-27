"""Pexels API - 免费 B-roll 检索"""
from __future__ import annotations

import os
from pathlib import Path

import httpx


def search(query: str, count: int = 5, orientation: str = "portrait") -> list[dict]:
    """搜视频，返回 list[{id, url, width, height, duration, preview}]"""
    api_key = os.getenv("PEXELS_API_KEY")
    if not api_key:
        return []

    headers = {"Authorization": api_key}
    params = {
        "query": query,
        "per_page": count,
        "orientation": orientation,
        "size": "medium",
    }
    with httpx.Client(timeout=30) as client:
        r = client.get("https://api.pexels.com/videos/search", params=params, headers=headers)
        r.raise_for_status()
        data = r.json()

    results = []
    for v in data.get("videos", []):
        # 选 HD/SD 版本
        files = sorted(v["video_files"], key=lambda f: f.get("height", 0), reverse=True)
        chosen = next(
            (f for f in files if 600 <= f.get("height", 0) <= 1920),
            files[0] if files else None,
        )
        if not chosen:
            continue
        results.append({
            "id": v["id"],
            "url": chosen["link"],
            "width": chosen.get("width"),
            "height": chosen.get("height"),
            "duration": v.get("duration"),
            "preview": v.get("image"),
            "user": v.get("user", {}).get("name"),
        })
    return results


def download(video_url: str, out_path: str | Path) -> Path:
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=120) as client:
        r = client.get(video_url, follow_redirects=True)
        r.raise_for_status()
        out.write_bytes(r.content)
    return out
