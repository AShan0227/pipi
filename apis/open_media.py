"""Open-license media search helpers.

These calls do not require an API key. They return candidates with license and
attribution metadata so the material scout can keep provenance attached.
"""
from __future__ import annotations

import os
from typing import Any

import httpx

UA = "PipiMaterialScout/0.1 (local video research tool; contact: local)"


def _clean(text: Any) -> str:
    return str(text or "").strip()


def search_wikimedia(query: str, count: int = 5) -> list[dict]:
    """Search Wikimedia Commons files via the public MediaWiki API."""
    query = _clean(query)
    if not query:
        return []

    params = {
        "action": "query",
        "format": "json",
        "generator": "search",
        "gsrnamespace": 6,
        "gsrsearch": query,
        "gsrlimit": max(1, min(count, 20)),
        "prop": "imageinfo",
        "iiprop": "url|mime|extmetadata",
    }
    try:
        with httpx.Client(timeout=20) as client:
            r = client.get(
                "https://commons.wikimedia.org/w/api.php",
                params=params,
                headers={"User-Agent": UA},
            )
            r.raise_for_status()
            pages = r.json().get("query", {}).get("pages", {})
    except Exception:
        return []

    out: list[dict] = []
    for page in pages.values():
        info = (page.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata") or {}
        mime = _clean(info.get("mime"))
        if not (mime.startswith("image/") or mime.startswith("video/")):
            continue
        out.append(
            {
                "provider": "wikimedia",
                "title": _clean(page.get("title")).removeprefix("File:"),
                "url": _clean(info.get("url")),
                "mime_type": mime,
                "license": _clean((meta.get("LicenseShortName") or {}).get("value")),
                "attribution": _clean(
                    (meta.get("Artist") or {}).get("value")
                    or (meta.get("Credit") or {}).get("value")
                ),
                "metadata": {
                    "pageid": page.get("pageid"),
                    "usage_terms": _clean((meta.get("UsageTerms") or {}).get("value")),
                },
            }
        )
    return [row for row in out if row.get("url")][:count]


def search_openverse(query: str, count: int = 5, media_type: str = "images") -> list[dict]:
    """Search Openverse image/audio candidates through its public API."""
    query = _clean(query)
    if not query:
        return []
    media_type = media_type.strip("/").lower() or "images"
    base = os.getenv("OPENVERSE_BASE_URL", "https://api.openverse.org/v1").rstrip("/")
    try:
        with httpx.Client(timeout=20) as client:
            r = client.get(
                f"{base}/{media_type}/",
                params={"q": query, "page_size": max(1, min(count, 20))},
                headers={"User-Agent": UA},
            )
            r.raise_for_status()
            results = r.json().get("results", [])
    except Exception:
        return []

    out: list[dict] = []
    for row in results:
        url = _clean(row.get("url") or row.get("foreign_landing_url"))
        if not url:
            continue
        out.append(
            {
                "provider": "openverse",
                "title": _clean(row.get("title")),
                "url": url,
                "mime_type": _clean(row.get("mature") and "" or row.get("filetype")),
                "license": _clean(row.get("license")),
                "attribution": _clean(row.get("creator") or row.get("source")),
                "metadata": {
                    "foreign_landing_url": row.get("foreign_landing_url"),
                    "source": row.get("source"),
                    "license_url": row.get("license_url"),
                },
            }
        )
    return out[:count]
