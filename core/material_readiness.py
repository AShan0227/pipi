"""Shared material readiness checks for factual video generation."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from core.material_source_router import is_director_eligible
from core.state import MaterialAsset, PipiState


READY_VIDEO_KINDS = {"open_video", "video_clip", "semantic_clip"}
READY_SCREENSHOT_KINDS = {"web_screenshot"}
READY_VISUAL_KINDS = READY_VIDEO_KINDS | READY_SCREENSHOT_KINDS


def _local_file_ready(asset: MaterialAsset) -> bool:
    if not asset.local_path:
        return False
    try:
        return Path(asset.local_path).expanduser().exists()
    except Exception:
        return False


def ready_visual_assets(state: PipiState) -> list[MaterialAsset]:
    """Return material that can be placed on the timeline immediately.

    A video search query is deliberately not counted here. It is only a query
    candidate for later clip_search, not a downloaded or verified visual file.
    """
    pack = state.material_pack
    if not pack:
        return []
    return [
        asset
        for asset in pack.assets
        if asset.kind in READY_VISUAL_KINDS
        and asset.status == "ready"
        and _local_file_ready(asset)
        and is_director_eligible(asset, default=True)
    ]


def _video_parent_key(asset: MaterialAsset) -> str:
    meta = asset.metadata or {}
    return str(
        meta.get("parent_asset_id")
        or meta.get("source_video_id")
        or asset.source_url
        or asset.local_path
        or asset.asset_id
    ).strip().lower()


def summarize_material_readiness(state: PipiState) -> dict[str, Any]:
    pack = state.material_pack
    assets = list(pack.assets if pack else [])
    visual_assets = ready_visual_assets(state)
    animations = list((state.research_pack.animation_data if state.research_pack else []) or [])
    ready_articles = [
        asset for asset in assets if asset.kind == "article" and asset.status == "ready" and _local_file_ready(asset)
    ]
    candidate_queries = [
        asset
        for asset in assets
        if asset.kind == "video_query"
        and asset.status in {"candidate", "ready"}
        and any(
            isinstance(row, dict) and str(row.get("url") or "").strip()
            for row in ((asset.metadata or {}).get("candidates") or [])
        )
    ]
    by_kind: dict[str, int] = {}
    for asset in visual_assets:
        by_kind[asset.kind] = by_kind.get(asset.kind, 0) + 1
    ready_source_urls = {
        asset.source_url.strip().lower()
        for asset in visual_assets
        if asset.source_url and asset.source_url.strip()
    }
    ready_videos = [asset for asset in visual_assets if asset.kind in READY_VIDEO_KINDS]
    ready_screenshots = [asset for asset in visual_assets if asset.kind in READY_SCREENSHOT_KINDS]
    unique_video_parents = {
        key for asset in ready_videos
        if (key := _video_parent_key(asset))
    }
    return {
        "ready_visual_assets": len(visual_assets),
        "ready_gate_assets": len(visual_assets),
        "ready_videos": len(ready_videos),
        "ready_screenshots": len(ready_screenshots),
        "ready_semantic_clips": sum(1 for asset in ready_videos if asset.kind == "semantic_clip"),
        "unique_video_parents": len(unique_video_parents),
        "ready_sources": len(ready_source_urls),
        "ready_articles": len(ready_articles),
        "animation_data": len(animations),
        "candidate_video_queries": len(candidate_queries),
        "by_ready_visual_kind": by_kind,
        "total_assets": len(assets),
    }


def evaluate_material_gate(state: PipiState) -> dict[str, Any]:
    cfg = ((state.config or {}).get("material_gate", {}) or {})
    enabled = bool(cfg.get("enabled", True))
    summary = summarize_material_readiness(state)
    min_ready_assets = int(cfg.get("min_ready_assets", 2))
    min_ready_videos = int(cfg.get("min_ready_videos", 0))
    min_ready_sources = int(cfg.get("min_ready_sources", 1))
    min_ready_screenshots = int(cfg.get("min_ready_screenshots", 0))
    min_unique_video_parents = int(cfg.get("min_unique_video_parents", 0))
    min_semantic_clips = int(cfg.get("min_semantic_clips", 0))
    reasons: list[str] = []
    if summary["ready_gate_assets"] < min_ready_assets:
        reasons.append(f"ready_gate_assets<{min_ready_assets}")
    if summary["ready_videos"] < min_ready_videos:
        reasons.append(f"ready_videos<{min_ready_videos}")
    if summary["ready_screenshots"] < min_ready_screenshots:
        reasons.append(f"ready_screenshots<{min_ready_screenshots}")
    if summary["unique_video_parents"] < min_unique_video_parents:
        reasons.append(f"unique_video_parents<{min_unique_video_parents}")
    if summary["ready_semantic_clips"] < min_semantic_clips:
        reasons.append(f"ready_semantic_clips<{min_semantic_clips}")
    if summary["ready_sources"] < min_ready_sources:
        reasons.append(f"ready_sources<{min_ready_sources}")
    return {
        "enabled": enabled,
        "ok": (not enabled) or not reasons,
        "reasons": reasons,
        "thresholds": {
            "min_ready_assets": min_ready_assets,
            "min_ready_videos": min_ready_videos,
            "min_ready_screenshots": min_ready_screenshots,
            "min_unique_video_parents": min_unique_video_parents,
            "min_semantic_clips": min_semantic_clips,
            "min_ready_sources": min_ready_sources,
        },
        "summary": summary,
        "block_on_fail": bool(cfg.get("block_on_fail", False)),
        "backfill_on_fail": bool(cfg.get("backfill_on_fail", True)),
    }
