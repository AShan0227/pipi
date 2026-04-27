"""Pixabay 视频/音乐 API - 免费"""
from __future__ import annotations

import os

import httpx


def search(query: str, count: int = 5, video_type: str = "all") -> list[dict]:
    api_key = os.getenv("PIXABAY_API_KEY")
    if not api_key:
        return []

    params = {
        "key": api_key,
        "q": query,
        "per_page": count,
        "video_type": video_type,
    }
    with httpx.Client(timeout=30) as client:
        r = client.get("https://pixabay.com/api/videos/", params=params)
        r.raise_for_status()
        data = r.json()

    out = []
    for v in data.get("hits", []):
        videos = v.get("videos", {})
        chosen = videos.get("medium") or videos.get("large") or videos.get("small")
        if not chosen:
            continue
        out.append({
            "id": v["id"],
            "url": chosen["url"],
            "width": chosen.get("width"),
            "height": chosen.get("height"),
            "duration": v.get("duration"),
            "preview": v.get("picture_id"),
            "user": v.get("user"),
        })
    return out


def search_music(query: str, count: int = 5) -> list[dict]:
    """Pixabay Music API"""
    api_key = os.getenv("PIXABAY_API_KEY")
    if not api_key:
        return []
    # Pixabay Music endpoint (使用类似的接口)
    return []  # 占位 - 实际可走 freemusicarchive 或 ccMixter
