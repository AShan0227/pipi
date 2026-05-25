"""YouTube Data API adapter for Creative Commons video candidates."""
from __future__ import annotations

import os
from typing import Any

import httpx


YOUTUBE_SEARCH_URL = "https://www.googleapis.com/youtube/v3/search"


def search_creative_commons_videos(
    query: str,
    *,
    count: int = 3,
    api_key: str | None = None,
    timeout: int = 20,
) -> list[dict[str, Any]]:
    """Search CC/embeddable/HD/short videos.

    The result is only a candidate list. Download and local verification still
    happen through yt-dlp so PIPI keeps one materialization path.
    """
    key = api_key or os.getenv("YOUTUBE_API_KEY")
    if not key or not query.strip():
        return []
    params = {
        "key": key,
        "part": "snippet",
        "q": query,
        "type": "video",
        "maxResults": max(1, min(int(count), 10)),
        "videoLicense": "creativeCommon",
        "videoEmbeddable": "true",
        "videoDefinition": "high",
        "videoDuration": "short",
        "safeSearch": "moderate",
    }
    with httpx.Client(timeout=timeout) as client:
        response = client.get(YOUTUBE_SEARCH_URL, params=params)
        response.raise_for_status()
        payload = response.json()

    rows: list[dict[str, Any]] = []
    for item in payload.get("items") or []:
        if not isinstance(item, dict):
            continue
        video_id = ((item.get("id") or {}).get("videoId") or "").strip()
        snippet = item.get("snippet") or {}
        if not video_id:
            continue
        rows.append(
            {
                "title": snippet.get("title") or video_id,
                "url": f"https://www.youtube.com/watch?v={video_id}",
                "channel": snippet.get("channelTitle") or "",
                "published_at": snippet.get("publishedAt") or "",
                "description": snippet.get("description") or "",
                "license": "creativeCommon",
                "embeddable": True,
                "definition": "high",
                "duration_class": "short",
                "provider": "youtube_data_api",
            }
        )
    return rows
