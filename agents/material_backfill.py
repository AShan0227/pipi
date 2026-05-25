"""Material Backfill - second-pass material collection from story_package gaps.

The first material_scout pass runs before the final script exists. Once
material_curator builds a story_package, we know which specific script segments
still lack visual proof. This agent uses those missing needs to do a focused
second pass, then refreshes indexing/curation before director runs.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import quote_plus

from agents.material_scout import (
    _dedupe_assets,
    _demote_screenshots_for_blocked_articles,
    _download_open_video_asset,
    _materialize_video_query_assets,
    _fetch_article_asset,
    _filter_video_query_candidates,
    _clean_media_query_for_search,
    _material_cache_root,
    _open_media_assets_with_runtime as _scout_open_media_assets,
    _query_specificity,
    _probe_video_query_with_runtime,
    _sync_research_pack,
    _warm_screenshot_asset,
)
from core.material_readiness import evaluate_material_gate
from core.material_source_router import route_material_assets
from core.news_filters import is_suspicious_url
from core.quality_guards import is_real_url
from core.story_package import build_story_package, save_story_package
from core.state import MaterialAsset, MaterialPack, PipiState


def _clean(text: object, limit: int = 120) -> str:
    return " ".join(str(text or "").split())[:limit]


_VISUAL_QUERY_NOISE = (
    "旁边出现",
    "然后出现",
    "出现一个",
    "出现",
    "动画",
    "仪表盘",
    "箭头",
    "镜头",
    "画面",
    "字幕",
    "卡片",
    "放大",
    "撕裂",
    "警告",
    "背景",
)

_GENERIC_BACKFILL_QUERIES = {
    "ai",
    "artificial intelligence",
    "machine learning",
    "neural network",
    "technology",
    "ai technology",
}


def _clean_backfill_query(text: object, limit: int = 90) -> str:
    """Keep material searches factual, not renderer/prompt descriptions."""
    raw = re.sub(r"\s+", " ", str(text or "")).strip()
    if not raw:
        return ""
    chunks = re.split(r"[\s，。！？!?；;、|/]+", raw)
    kept: list[str] = []
    for chunk in chunks:
        chunk = chunk.strip(" ：:,.，。")
        if not chunk or re.fullmatch(r"\d+(?:\.\d+)?", chunk):
            continue
        if any(noise in chunk for noise in _VISUAL_QUERY_NOISE):
            continue
        kept.append(chunk)
    candidate = " ".join(kept) if kept else raw
    q = _clean_media_query_for_search(candidate, limit)
    if any(noise in q for noise in _VISUAL_QUERY_NOISE):
        return ""
    if not _is_specific_backfill_query(q):
        return ""
    return q


def _is_specific_backfill_query(query: str) -> bool:
    q = re.sub(r"\s+", " ", str(query or "").strip())
    if not q:
        return False
    lower = q.lower()
    if lower in _GENERIC_BACKFILL_QUERIES:
        return False
    if any(marker in lower for marker in ("material id", "local path", "source url", "web screenshot")):
        return False
    alpha = re.findall(r"\b[A-Za-z][A-Za-z0-9.+-]{1,}\b", q)
    chinese = re.findall(r"[\u4e00-\u9fff]{2,}", q)
    has_named_shape = any(token.isupper() and len(token) >= 2 for token in alpha) or any(
        any(ch.isupper() for ch in token[1:]) or any(ch.isdigit() for ch in token)
        for token in alpha
    )
    if len(alpha) == 1 and not chinese and not has_named_shape:
        return False
    if _query_specificity(q) < 0.34 and not has_named_shape and len(chinese) < 2:
        return False
    return True


def _open_media_assets(query: str, count: int, **kwargs) -> list[MaterialAsset]:
    return _scout_open_media_assets(query, count, **kwargs)


def _existing_keys(state: PipiState) -> set[tuple[str, str, str]]:
    if not state.material_pack:
        return set()
    return {
        (asset.kind, (asset.source_url or "").lower(), (asset.title or "").lower())
        for asset in state.material_pack.assets
    }


def _merge_assets(state: PipiState, new_assets: list[MaterialAsset]) -> list[MaterialAsset]:
    if not state.material_pack:
        topic_id = state.selected_topic.topic_id if state.selected_topic else "unknown"
        state.material_pack = MaterialPack(topic_id=topic_id, assets=[])
    existing = _existing_keys(state)
    router_cfg = (
        ((state.config or {}).get("material_backfill") or {}).get("source_router")
        or ((state.config or {}).get("material_scout") or {}).get("source_router")
        or {}
    )
    routed_assets, _ = route_material_assets(_dedupe_assets(new_assets), router_cfg)
    merged: list[MaterialAsset] = []
    for asset in routed_assets:
        key = (asset.kind, (asset.source_url or "").lower(), (asset.title or "").lower())
        if key in existing:
            continue
        existing.add(key)
        merged.append(asset)
    state.material_pack.assets.extend(merged)
    state.material_pack.assets = _demote_screenshots_for_blocked_articles(state.material_pack.assets)
    return merged


def _source_rows(request: dict) -> list[dict]:
    rows = request.get("source_urls") or []
    out: list[dict] = []
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        url = str(row.get("url") or "").strip()
        if not is_real_url(url) or is_suspicious_url(url) or url.lower() in seen:
            continue
        seen.add(url.lower())
        out.append(row)
    return out


def _query_rows(request: dict) -> list[str]:
    queries = request.get("search_queries") or []
    out: list[str] = []
    seen: set[str] = set()
    for query in queries:
        q = _clean_backfill_query(query, 90)
        if not q or q.lower() in seen:
            continue
        seen.add(q.lower())
        out.append(q)
    return out


def _cache_runtime(state: PipiState, cfg: dict) -> tuple[Path | None, dict, int, int]:
    scout_cache = (((state.config or {}).get("material_scout", {}) or {}).get("cache", {}) or {})
    cache_cfg = {**scout_cache, **((cfg.get("cache", {}) or {}))}
    cache_dir = _material_cache_root(state, cache_cfg)
    return (
        cache_dir,
        cache_cfg,
        int(cache_cfg.get("open_media_ttl_seconds", 86400)),
        int(cache_cfg.get("video_query_ttl_seconds", 86400)),
    )


def _video_query_asset(
    query: str,
    purpose: str,
    *,
    timeout: int,
    max_results: int,
    cache_dir: Path | None = None,
    cache_ttl_seconds: int = 86400,
    rate_config: dict | None = None,
) -> MaterialAsset:
    precheck_status, candidates = _probe_video_query_with_runtime(
        query,
        timeout=timeout,
        max_results=max_results,
        cache_dir=cache_dir,
        cache_ttl_seconds=cache_ttl_seconds,
        rate_config=rate_config,
    )
    candidates = _filter_video_query_candidates(query, candidates)
    if precheck_status == "ready" and not candidates:
        precheck_status = "candidate"
    status = "candidate" if precheck_status in {"ready", "candidate"} else "failed"
    return MaterialAsset(
        kind="video_query",
        provider="yt-dlp:backfill-prechecked",
        source_url=f"https://www.youtube.com/results?search_query={quote_plus(query)}",
        title=query,
        description="二次补抓：已轻量预检公开视频候选；这是查询线索，不是本地 ready 视频。",
        purpose=purpose,
        status=status,
        metadata={
            "query": query,
            "candidates": candidates,
            "precheck_status": precheck_status,
            "backfill": True,
            "ready_material": False,
        },
    )


def _video_query_asset_with_runtime(
    query: str,
    purpose: str,
    *,
    timeout: int,
    max_results: int,
    cache_dir: Path | None = None,
    cache_ttl_seconds: int = 86400,
    rate_config: dict | None = None,
) -> MaterialAsset:
    try:
        return _video_query_asset(
            query,
            purpose,
            timeout=timeout,
            max_results=max_results,
            cache_dir=cache_dir,
            cache_ttl_seconds=cache_ttl_seconds,
            rate_config=rate_config,
        )
    except TypeError as exc:
        if "unexpected keyword" not in str(exc):
            raise
        return _video_query_asset(query, purpose, timeout=timeout, max_results=max_results)


def _gate_backfill_requests(state: PipiState, *, max_requests: int = 2) -> list[dict]:
    """Build focused requests when ready material is below the director gate."""
    source_rows: list[dict] = []
    seen_urls: set[str] = set()

    def add_url(url: str, purpose: str, title: str = "") -> None:
        url = (url or "").strip()
        if not is_real_url(url) or is_suspicious_url(url) or url.lower() in seen_urls:
            return
        seen_urls.add(url.lower())
        source_rows.append({"url": url, "purpose": _clean(purpose, 120), "title": _clean(title, 120)})

    topic = state.selected_topic
    if topic:
        for item in topic.source_items[:6]:
            add_url(item.url, item.title or item.summary or "主来源补抓", item.title)
    pack = state.research_pack
    if pack:
        for row in list(pack.screenshot_targets or [])[:6]:
            if isinstance(row, dict):
                add_url(
                    str(row.get("url") or ""),
                    str(row.get("purpose") or row.get("title") or "截图补抓"),
                    str(row.get("title") or ""),
                )

    queries: list[str] = []
    seen_queries: set[str] = set()

    def add_query(text: object) -> None:
        query = _clean_backfill_query(text, 90)
        if not query or query.lower() in seen_queries:
            return
        seen_queries.add(query.lower())
        queries.append(query)

    if topic:
        add_query(topic.title)
        add_query(" ".join([topic.title, topic.angle, " ".join(topic.keywords[:5])]))
    for plan in (state.story_package or {}).get("scene_material_plan") or []:
        if not isinstance(plan, dict):
            continue
        if not plan.get("real_material_required"):
            continue
        for query in plan.get("search_terms") or []:
            add_query(query)
        for row in plan.get("source_targets") or []:
            if isinstance(row, dict):
                add_url(
                    str(row.get("url") or ""),
                    str(row.get("purpose") or row.get("title") or "分段来源补抓"),
                    str(row.get("title") or ""),
                )
    if pack:
        for row in list(pack.clip_search_queries or [])[:6]:
            if isinstance(row, dict):
                add_query(row.get("query") or row.get("purpose"))
    if state.final_script:
        for seg in state.final_script.segments:
            if (seg.purpose or "").lower() in {"hook", "cta", "outro"}:
                continue
            add_query(" ".join([seg.visual_hint, seg.text]))

    if not source_rows and not queries:
        return []
    return [
        {
            "segment_id": "material_gate",
            "reason": "director 前 ready 素材不足，正式测试先补真实来源/公开视频/开放素材",
            "priority": 1.0,
            "source_urls": source_rows[:6],
            "search_queries": queries[:8],
            "preferred_asset_kinds": [
                "web_screenshot",
                "open_video",
                "semantic_clip",
                "video_clip",
                "open_image",
                "article",
            ],
        }
    ][:max_requests]


def _collect_for_request(
    state: PipiState,
    request: dict,
    *,
    articles_dir: Path,
    videos_dir: Path,
    cfg: dict,
    download_budget: dict[str, int],
    cache_dir: Path | None = None,
    cache_cfg: dict | None = None,
    open_media_ttl: int = 86400,
    video_query_ttl: int = 86400,
) -> list[MaterialAsset]:
    assets: list[MaterialAsset] = []
    purpose = _clean(request.get("reason") or "缺素材二次补抓", 120)
    preferred = set(request.get("preferred_asset_kinds") or [])
    source_rows = _source_rows(request)
    query_rows = _query_rows(request)

    if cfg.get("fetch_articles", True):
        for row in source_rows[: int(cfg.get("max_source_urls_per_request", 2))]:
            row_purpose = _clean(row.get("purpose") or purpose, 120)
            assets.append(_fetch_article_asset(str(row["url"]), row_purpose, articles_dir))

    if cfg.get("prefetch_screenshots", True) and {"web_screenshot", "article"} & preferred:
        for row in source_rows[: int(cfg.get("max_screenshots_per_request", 1))]:
            row_purpose = _clean(row.get("purpose") or purpose, 120)
            assets.append(_warm_screenshot_asset(str(row["url"]), row_purpose, state))

    if cfg.get("open_media", True) and {"open_video", "open_image", "semantic_clip", "video_clip"} & preferred:
        max_video_search_queries = max(0, int(cfg.get("max_wikimedia_video_search_queries_per_request", 1)))
        for query_idx, query in enumerate(query_rows[: int(cfg.get("max_open_queries_per_request", 2))]):
            from agents.material_scout import _query_specificity

            count = int(cfg.get("open_media_per_query", 2))
            query_cache_cfg = dict(cache_cfg or {})
            if query_idx >= max_video_search_queries:
                query_cache_cfg["wikimedia_video_candidates_per_query"] = 0
            try:
                open_assets = _open_media_assets(
                    query,
                    count,
                    cache_dir=cache_dir,
                    cache_ttl_seconds=open_media_ttl,
                    rate_config=query_cache_cfg,
                )
            except TypeError as exc:
                if "unexpected keyword" not in str(exc):
                    raise
                open_assets = _open_media_assets(query, count)
            for asset in open_assets:
                metadata = dict(asset.metadata or {})
                metadata.update(
                    {
                        "media_query": query,
                        "query_specificity": round(_query_specificity(query), 3),
                        "query_source": "material_backfill",
                    }
                )
                asset = asset.model_copy(update={"metadata": metadata})
                if (
                    asset.kind == "open_video"
                    and cfg.get("download_open_videos", True)
                    and download_budget["used"] < int(cfg.get("max_open_video_downloads", 1))
                ):
                    asset = _download_open_video_asset(
                        asset,
                        videos_dir,
                        max_mb=int(cfg.get("max_open_video_mb", 80)),
                    )
                    download_budget["used"] += 1
                assets.append(asset.model_copy(update={"purpose": purpose}))

    if cfg.get("video_query_search", True) and {"open_video", "semantic_clip", "video_clip"} & preferred:
        video_query_assets: list[MaterialAsset] = []
        for query in query_rows[: int(cfg.get("max_video_queries_per_request", 1))]:
            video_query_assets.append(
                _video_query_asset_with_runtime(
                    query,
                    purpose,
                    timeout=int(cfg.get("video_query_timeout_seconds", 15)),
                    max_results=int(cfg.get("video_query_max_results", 3)),
                    cache_dir=cache_dir,
                    cache_ttl_seconds=video_query_ttl,
                    rate_config=cache_cfg,
                )
            )
        assets.extend(video_query_assets)
        if cfg.get("download_video_query_candidates", True) and download_budget["used"] < int(cfg.get("max_video_query_downloads", 1)):
            remaining = int(cfg.get("max_video_query_downloads", 1)) - download_budget["used"]
            materialized = _materialize_video_query_assets(
                video_query_assets,
                videos_dir,
                max_downloads=remaining,
                max_mb=int(cfg.get("max_video_query_mb", cfg.get("max_open_video_mb", 120))),
                timeout=int(cfg.get("video_query_download_timeout_seconds", 240)),
            )
            download_budget["used"] += sum(1 for asset in materialized if asset.status == "ready")
            assets.extend(materialized)

    return assets


def run(state: PipiState) -> PipiState:
    cfg = state.config.get("material_backfill", {})
    if cfg.get("enabled", True) is False:
        return state
    if not state.final_script:
        return state

    if state.story_package is None:
        state.story_package = build_story_package(state)

    requests = list((state.story_package or {}).get("material_backfill_requests") or [])
    gate_before = evaluate_material_gate(state)
    emergency_requests: list[dict] = []
    if gate_before["enabled"] and not gate_before["ok"] and gate_before.get("backfill_on_fail", True):
        emergency_requests = _gate_backfill_requests(
            state,
            max_requests=int(cfg.get("max_gate_requests", 1)),
        )
        requests.extend(emergency_requests)
    if not requests:
        save_story_package(state)
        state.add_decision(
            agent="material_backfill",
            decision_type="backfill_skip",
            chosen={"requests": 0, "material_gate": gate_before},
            rationale="story_package 没有缺素材请求，且素材门槛不需要补抓，跳过二次补抓。",
            confidence=0.8,
        )
        return state

    requests.sort(key=lambda row: float(row.get("priority") or 0), reverse=True)
    max_requests = int(cfg.get("max_requests", 4))
    run_dir = state.to_run_dir(Path(state.config.get("data_dir", "./data")))
    materials_dir = run_dir / "materials"
    articles_dir = materials_dir / "backfill_articles"
    videos_dir = materials_dir / "videos"

    download_budget = {"used": 0}
    cache_dir, cache_cfg, open_media_ttl, video_query_ttl = _cache_runtime(state, cfg)
    new_assets: list[MaterialAsset] = []
    attempted = requests[:max_requests]
    for request in attempted:
        new_assets.extend(
            _collect_for_request(
                state,
                request,
                articles_dir=articles_dir,
                videos_dir=videos_dir,
                cfg=cfg,
                download_budget=download_budget,
                cache_dir=cache_dir,
                cache_cfg=cache_cfg,
                open_media_ttl=open_media_ttl,
                video_query_ttl=video_query_ttl,
            )
        )

    merged = _merge_assets(state, new_assets)
    if state.material_pack:
        _sync_research_pack(state, merged)
        materials_dir.mkdir(parents=True, exist_ok=True)
        (materials_dir / "material_pack.json").write_text(
            state.material_pack.model_dump_json(indent=2),
            encoding="utf-8",
        )

    # Refresh clip index and semantic matches after new open videos arrive.
    if merged:
        from agents import material_curator, material_indexer

        state = material_indexer.run(state)
        state = material_curator.run(state)
    else:
        state.story_package = build_story_package(state)

    run_summary = {
        "requests_seen": len(requests),
        "requests_attempted": len(attempted),
        "assets_collected": len(new_assets),
        "assets_added": len(merged),
        "ready_added": sum(1 for asset in merged if asset.status == "ready"),
        "by_kind": {},
    }
    for asset in merged:
        run_summary["by_kind"][asset.kind] = run_summary["by_kind"].get(asset.kind, 0) + 1

    if state.story_package is None:
        state.story_package = build_story_package(state)
    history = list((state.story_package or {}).get("material_backfill_runs") or [])
    history.append(run_summary)
    state.story_package["material_backfill_runs"] = history
    story_package_path = save_story_package(state)

    (materials_dir / "backfill_assets.json").write_text(
        json.dumps([asset.model_dump() for asset in merged], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    coverage = (state.story_package or {}).get("material_coverage", {})
    remaining = (state.story_package or {}).get("material_backfill_requests", [])
    gate_after = evaluate_material_gate(state)
    state.add_decision(
        agent="material_backfill",
        decision_type="backfill_material",
        chosen={
            **run_summary,
            "emergency_requests": len(emergency_requests),
            "material_gate_before": gate_before,
            "material_gate_after": gate_after,
            "coverage_after": coverage,
            "remaining_requests": len(remaining),
            "story_package": str(story_package_path),
        },
        rationale="按 story_package 的缺口做二次补抓，并刷新素材索引/语义匹配。",
        confidence=0.72 if merged else 0.35,
    )
    return state
