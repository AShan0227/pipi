"""Material source routing, publish eligibility, and lightweight quality gates.

This module keeps provider-specific crawling tools from leaking directly into
screenwriting and directing. Every material provider can return a MaterialAsset,
then this router annotates the asset with:

- source_type: where it came from in product terms
- publish_status: whether it is publishable, test-only, reference-only, etc.
- material_quality_score: a rough 0-1 quality score for downstream filtering

The original MaterialAsset.status stays compatible with the current pipeline.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from core.state import MaterialAsset


OFFICIAL = "official"
OPEN_LICENSE = "open_license"
STOCK = "stock"
PUBLIC_VIDEO_CANDIDATE = "public_video_candidate"
USER_AUTHORIZED = "user_authorized"
REFERENCE_ONLY = "reference_only"
INTERNAL = "internal"
UNKNOWN = "unknown"

READY_PUBLISH = "ready_publish"
READY_TEST = "ready_test"
CANDIDATE = "candidate"
BLOCKED = "blocked"
REFERENCE = "reference_only"

ROUTER_VERSION = "material_source_router.v1"

VISUAL_KINDS = {
    "web_screenshot",
    "open_image",
    "open_video",
    "stock_video",
    "video_clip",
    "semantic_clip",
    "screen_capture",
}

VIDEO_KINDS = {"open_video", "stock_video", "video_clip", "semantic_clip"}
SCREEN_KINDS = {"web_screenshot", "open_image", "screen_capture"}

PLATFORM_HOSTS = {
    "bilibili": ("bilibili.com", "b23.tv"),
    "douyin": ("douyin.com", "iesdouyin.com", "snssdk.com"),
}


def _host(url: str) -> str:
    return urlparse(str(url or "").strip()).netloc.lower().removeprefix("www.")


def _provider(asset: MaterialAsset) -> str:
    return str(asset.provider or "").lower()


def _metadata(asset: MaterialAsset) -> dict[str, Any]:
    return dict(asset.metadata or {})


def _is_ready_with_file(asset: MaterialAsset) -> bool:
    if asset.status != "ready":
        return False
    if asset.kind in VIDEO_KINDS | SCREEN_KINDS:
        return bool(asset.local_path and Path(asset.local_path).expanduser().exists())
    return asset.status == "ready"


def _is_youtube_url(url: str) -> bool:
    host = _host(url)
    return host in {"youtube.com", "youtu.be", "m.youtube.com"}


def _platform_name(url: str) -> str | None:
    host = _host(url)
    for platform, hosts in PLATFORM_HOSTS.items():
        if any(host == item or host.endswith(f".{item}") for item in hosts):
            return platform
    return None


def _license_text(asset: MaterialAsset) -> str:
    meta = _metadata(asset)
    return " ".join(
        str(value or "")
        for value in [
            asset.license,
            meta.get("license"),
            meta.get("youtube_license"),
            meta.get("rights_note"),
        ]
    ).lower()


def source_type_for(asset: MaterialAsset) -> str:
    meta = _metadata(asset)
    provider = _provider(asset)
    url = asset.source_url or ""
    platform = _platform_name(url)

    if meta.get("user_authorized") is True:
        return USER_AUTHORIZED
    if platform in {"bilibili", "douyin"}:
        return REFERENCE_ONLY
    if provider.startswith(("source", "trafilatura", "playwright", "browser-harness", "source_page", "http")):
        return OFFICIAL
    if "wikimedia" in provider or "openverse" in provider:
        return OPEN_LICENSE
    if "pexels" in provider or "pixabay" in provider:
        return STOCK
    if "youtube-data-api" in provider or "creativecommon" in _license_text(asset).replace(" ", ""):
        return OPEN_LICENSE
    if "yt-dlp" in provider or _is_youtube_url(url):
        return PUBLIC_VIDEO_CANDIDATE
    if provider.startswith(("material_memory", "local", "manual")):
        return INTERNAL
    return UNKNOWN


def publish_status_for(asset: MaterialAsset, source_type: str | None = None) -> str:
    meta = _metadata(asset)
    if asset.status in {"failed", "skipped"}:
        return BLOCKED
    if meta.get("blocked") or meta.get("copyright_blocked"):
        return BLOCKED
    source_type = source_type or source_type_for(asset)
    if source_type == REFERENCE_ONLY:
        return READY_TEST if meta.get("user_authorized") else REFERENCE
    if source_type == PUBLIC_VIDEO_CANDIDATE:
        return READY_TEST if asset.status == "ready" else CANDIDATE
    if source_type in {OPEN_LICENSE, STOCK, OFFICIAL, USER_AUTHORIZED, INTERNAL}:
        return READY_PUBLISH if asset.status == "ready" else CANDIDATE
    if asset.status == "ready" and _is_ready_with_file(asset):
        return READY_TEST
    return CANDIDATE


def _float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except Exception:
        return default


def material_quality_score(asset: MaterialAsset, source_type: str | None = None, publish_status: str | None = None) -> float:
    meta = _metadata(asset)
    source_type = source_type or source_type_for(asset)
    publish_status = publish_status or publish_status_for(asset, source_type)
    if publish_status == BLOCKED:
        return 0.0

    score = 0.18
    if asset.status == "ready":
        score += 0.22
    elif asset.status == "candidate":
        score += 0.06

    if asset.kind in VIDEO_KINDS:
        score += 0.16
    elif asset.kind in SCREEN_KINDS:
        score += 0.12
    elif asset.kind == "article":
        score += 0.08

    if _is_ready_with_file(asset):
        score += 0.15
    if source_type in {OPEN_LICENSE, STOCK, OFFICIAL, USER_AUTHORIZED}:
        score += 0.12
    elif source_type == PUBLIC_VIDEO_CANDIDATE:
        score -= 0.08
    elif source_type == REFERENCE_ONLY:
        score -= 0.18

    if meta.get("ready_material") is False:
        score -= 0.10
    if meta.get("local_video_probe", {}).get("ok"):
        score += 0.08
    if meta.get("screenshot_quality", {}).get("ok"):
        score += 0.08
    if meta.get("screenshot_rejected"):
        score -= 0.35
    if meta.get("download_error"):
        score -= 0.28

    score += min(0.15, max(0.0, _float(meta.get("clip_quality_score"))) * 0.15)
    score += min(0.12, max(0.0, _float(meta.get("relevance_score") or meta.get("open_media_relevance_score"))) * 0.12)

    duration = _float(meta.get("duration_seconds") or meta.get("duration") or meta.get("candidate", {}).get("duration"))
    if asset.kind in VIDEO_KINDS and duration:
        if 1.2 <= duration <= 180:
            score += 0.06
        elif duration > 900:
            score -= 0.10

    text = f"{asset.title} {asset.description} {asset.source_url}".lower()
    if re.search(r"\b(tutorial|how to|no yapping|reaction|compilation|reupload)\b", text):
        score -= 0.08

    return round(max(0.0, min(1.0, score)), 4)


def route_material_asset(asset: MaterialAsset, config: dict | None = None) -> MaterialAsset:
    cfg = config or {}
    min_script = float(cfg.get("min_script_quality", 0.35))
    min_director = float(cfg.get("min_director_quality", 0.45))
    stype = source_type_for(asset)
    pstatus = publish_status_for(asset, stype)
    qscore = material_quality_score(asset, stype, pstatus)
    meta = _metadata(asset)
    eligible_for_script = asset.kind in {"article", "web_screenshot", "open_image"} and pstatus in {READY_PUBLISH, READY_TEST} and qscore >= min_script
    eligible_for_director = asset.kind in VISUAL_KINDS and pstatus in {READY_PUBLISH, READY_TEST} and qscore >= min_director
    if asset.kind == "video_query":
        eligible_for_script = False
        eligible_for_director = False
    if pstatus in {REFERENCE, BLOCKED}:
        eligible_for_script = False
        eligible_for_director = False

    routed_meta = {
        **meta,
        "source_type": stype,
        "publish_status": pstatus,
        "material_quality_score": qscore,
        "eligible_for_script": eligible_for_script,
        "eligible_for_director": eligible_for_director,
        "source_router_version": ROUTER_VERSION,
    }
    if not eligible_for_director and asset.kind in VISUAL_KINDS:
        routed_meta.setdefault("quality_gate_reason", "below_router_threshold_or_not_publishable")
    return asset.model_copy(update={"metadata": routed_meta})


def route_material_assets(assets: list[MaterialAsset], config: dict | None = None) -> tuple[list[MaterialAsset], dict[str, Any]]:
    routed = [route_material_asset(asset, config) for asset in assets]
    counts: dict[str, int] = {}
    publish_counts: dict[str, int] = {}
    eligible_director = 0
    eligible_script = 0
    for asset in routed:
        meta = _metadata(asset)
        counts[str(meta.get("source_type") or UNKNOWN)] = counts.get(str(meta.get("source_type") or UNKNOWN), 0) + 1
        publish_counts[str(meta.get("publish_status") or CANDIDATE)] = publish_counts.get(str(meta.get("publish_status") or CANDIDATE), 0) + 1
        eligible_director += 1 if meta.get("eligible_for_director") else 0
        eligible_script += 1 if meta.get("eligible_for_script") else 0
    return routed, {
        "router_version": ROUTER_VERSION,
        "assets": len(routed),
        "source_types": counts,
        "publish_status": publish_counts,
        "eligible_for_director": eligible_director,
        "eligible_for_script": eligible_script,
    }


def is_director_eligible(asset: MaterialAsset, *, default: bool = True) -> bool:
    meta = _metadata(asset)
    if "eligible_for_director" not in meta:
        return default
    return bool(meta.get("eligible_for_director"))


def is_script_eligible(asset: MaterialAsset, *, default: bool = True) -> bool:
    meta = _metadata(asset)
    if "eligible_for_script" not in meta:
        return default
    return bool(meta.get("eligible_for_script"))
