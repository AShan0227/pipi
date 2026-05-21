"""Scout (侦察兵) - 抓所有启用的信息源 + 去重"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from core.news_filters import filter_and_rank_source_items
from core.quality_guards import clean_source_items
from core.state import PipiState, SourceItem
from sources import REGISTRY


def _dedup_key(item: SourceItem) -> str:
    """以标题哈希 + URL 去重"""
    return hashlib.md5(
        (item.url + "::" + (item.title or "")).encode("utf-8")
    ).hexdigest()


def _is_soft_source_error(name: str, error: Exception) -> bool:
    """Some upstream feeds are optional and rate-limit often.

    A temporary arXiv 429 should be visible in decisions, but it should not make
    a successful multi-source production run look failed.
    """
    text = str(error)
    if name == "arxiv" and re.search(r"\b429\b|Too Many Requests", text, flags=re.I):
        return True
    return False


def _source_cache_settings(state: PipiState) -> tuple[bool, int, Path]:
    cfg = state.config.get("source_cache", {}) if state.config else {}
    enabled = bool(cfg.get("enabled", True)) and os.getenv("PIPI_DISABLE_SOURCE_CACHE", "0") != "1"
    ttl = int(cfg.get("ttl_seconds", 900))
    cache_dir = Path(state.config.get("cache_dir", "./data/cache")) / "sources"
    return enabled, max(0, ttl), cache_dir


def _source_cache_path(cache_dir: Path, name: str) -> Path:
    safe = re.sub(r"[^a-zA-Z0-9_.-]+", "_", name)
    return cache_dir / f"{safe}.json"


def _read_source_cache(path: Path, ttl_seconds: int) -> list[SourceItem] | None:
    if ttl_seconds <= 0 or not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if time.time() - float(payload.get("cached_at", 0)) > ttl_seconds:
            return None
        rows = payload.get("items") or []
        return [SourceItem.model_validate(row) for row in rows if isinstance(row, dict)]
    except Exception:
        return None


def _write_source_cache(path: Path, items: list[SourceItem]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "cached_at": time.time(),
                    "items": [item.model_dump(mode="json") for item in items],
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    except Exception:
        return


def run(state: PipiState) -> PipiState:
    sources_cfg = state.config.get("sources", {})
    enabled = []

    for name, cls in REGISTRY.items():
        cfg = sources_cfg.get(name, {})
        if cfg.get("enabled", False):
            enabled.append((name, cls(config=cfg)))

    state.add_decision(
        agent="scout",
        decision_type="enabled_sources",
        chosen=[n for n, _ in enabled],
    )

    all_items: list[SourceItem] = []
    seen_keys: set[str] = set()
    cache_enabled, cache_ttl, cache_dir = _source_cache_settings(state)
    cached_sources: list[str] = []
    pending = []
    for name, src in enabled:
        cached = _read_source_cache(_source_cache_path(cache_dir, name), cache_ttl) if cache_enabled else None
        if cached is None:
            pending.append((name, src))
            continue
        cached_sources.append(name)
        for it in cached:
            k = _dedup_key(it)
            if k in seen_keys:
                continue
            seen_keys.add(k)
            all_items.append(it)

    with ThreadPoolExecutor(max_workers=min(8, len(pending) or 1)) as pool:
        futures = {pool.submit(src.fetch): (name, src) for name, src in pending}
        for fut in as_completed(futures):
            name, _src = futures[fut]
            try:
                items = fut.result(timeout=120)
            except Exception as e:
                if _is_soft_source_error(name, e):
                    state.add_decision(
                        agent="scout",
                        decision_type="source_fetch_skipped",
                        chosen={"source": name, "reason": str(e)[:220]},
                        rationale="上游限流，保留其他来源继续完整链路；不计入 state.errors。",
                        confidence=0.82,
                    )
                    continue
                state.add_error(agent="scout", message=f"{name}: {e}", severity="warning")
                continue
            if cache_enabled:
                _write_source_cache(_source_cache_path(cache_dir, name), items)
            for it in items:
                k = _dedup_key(it)
                if k in seen_keys:
                    continue
                seen_keys.add(k)
                all_items.append(it)

    if cached_sources:
        state.add_decision(
            agent="scout",
            decision_type="source_cache_hit",
            chosen={"sources": cached_sources, "ttl_seconds": cache_ttl},
            rationale="短 TTL 缓存用于批量全链路压测和同日重复生成，避免重复打外部源。",
            confidence=0.9,
        )

    all_items = clean_source_items(all_items)
    window_days = int(state.config.get("selection", {}).get("date_window_days", 0))
    keep_undated = bool(state.config.get("selection", {}).get("keep_undated_items", True))
    all_items, filter_stats = filter_and_rank_source_items(
        all_items,
        user_brief=state.user_brief,
        window_days=window_days,
        keep_undated=keep_undated,
    )
    state.add_decision(
        agent="scout",
        decision_type="source_filter_rank",
        chosen=filter_stats,
        rationale="按日期、AI 相关性、来源权威性和异常 URL 清洗后排序。",
    )

    if not all_items:
        fallback_title = state.user_brief or "今日 AI 大事：从最新热点里挑一个可讲的行业信号"
        all_items.append(SourceItem(
            source="fallback",
            source_category="diagnostic",
            url="about:pipi-fallback",
            title=fallback_title,
            summary="信息源没有返回可用内容，使用用户 brief 或诊断选题继续跑完整产片链路。",
            metrics={"fallback": True},
        ))
        state.add_error(
            agent="scout",
            severity="warning",
            message="所有信息源均未返回可用内容，使用 fallback item 继续 pipeline",
        )

    all_items = clean_source_items(all_items)
    state.raw_items = all_items
    state.add_decision(
        agent="scout",
        decision_type="items_collected",
        chosen={"total": len(all_items)},
        rationale=f"从 {len(enabled)} 个源去重后",
    )
    return state
