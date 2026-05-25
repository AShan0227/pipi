"""Scout (侦察兵) - 抓所有启用的信息源 + 去重"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError, as_completed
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


def _read_source_cache(path: Path, ttl_seconds: int, *, allow_stale: bool = False) -> list[SourceItem] | None:
    if not path.exists() or (ttl_seconds <= 0 and not allow_stale):
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not allow_stale and time.time() - float(payload.get("cached_at", 0)) > ttl_seconds:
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


def _source_fetch_timeout_seconds(state: PipiState) -> int:
    cfg = state.config.get("source_fetch", {}) if state.config else {}
    raw = os.getenv("PIPI_SOURCE_FETCH_TIMEOUT_SECONDS") or cfg.get("timeout_seconds", 45)
    try:
        return max(5, int(raw))
    except Exception:
        return 45


def _append_unique_items(items: list[SourceItem], all_items: list[SourceItem], seen_keys: set[str]) -> int:
    added = 0
    for it in items:
        k = _dedup_key(it)
        if k in seen_keys:
            continue
        seen_keys.add(k)
        all_items.append(it)
        added += 1
    return added


def _stale_cache_items(cache_dir: Path, name: str, ttl_seconds: int) -> list[SourceItem]:
    return _read_source_cache(_source_cache_path(cache_dir, name), ttl_seconds, allow_stale=True) or []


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
        _append_unique_items(cached, all_items, seen_keys)

    fetch_timeout = _source_fetch_timeout_seconds(state)
    pool = ThreadPoolExecutor(max_workers=min(8, len(pending) or 1))
    try:
        futures = {pool.submit(src.fetch): (name, src) for name, src in pending}
        try:
            completed = as_completed(futures, timeout=fetch_timeout + 5)
            for fut in completed:
                name, _src = futures[fut]
                try:
                    items = fut.result(timeout=1)
                except Exception as e:
                    stale = _stale_cache_items(cache_dir, name, cache_ttl) if cache_enabled else []
                    if stale:
                        added = _append_unique_items(stale, all_items, seen_keys)
                        state.add_decision(
                            agent="scout",
                            decision_type="source_cache_stale_used",
                            chosen={"source": name, "items_added": added, "reason": str(e)[:180]},
                            rationale="上游临时失败时复用本地真实缓存，避免把源抓取失败伪装成 about:pipi fallback。",
                            confidence=0.82,
                        )
                        continue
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
                _append_unique_items(items, all_items, seen_keys)
        except TimeoutError:
            stalled = [name for fut, (name, _src) in futures.items() if not fut.done()]
            if stalled:
                stale_added: dict[str, int] = {}
                if cache_enabled:
                    for name in stalled:
                        stale = _stale_cache_items(cache_dir, name, cache_ttl)
                        if stale:
                            stale_added[name] = _append_unique_items(stale, all_items, seen_keys)
                state.add_decision(
                    agent="scout",
                    decision_type="source_fetch_timeout",
                    chosen={"sources": stalled, "timeout_seconds": fetch_timeout, "stale_cache_added": stale_added},
                    rationale="个别上游源长时间无响应；优先复用本地真实缓存，再继续完整链路。",
                    confidence=0.86,
                )
                for name in stalled:
                    state.add_error(agent="scout", message=f"{name}: fetch timed out after {fetch_timeout}s", severity="warning")
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    if cached_sources:
        state.add_decision(
            agent="scout",
            decision_type="source_cache_hit",
            chosen={"sources": cached_sources, "ttl_seconds": cache_ttl},
            rationale="短 TTL 缓存用于批量全链路压测和同日重复生成，避免重复打外部源。",
            confidence=0.9,
        )

    all_items = clean_source_items(all_items)
    raw_items_before_filter = list(all_items)
    selection_cfg = state.config.get("selection", {}) or {}
    window_days = int(selection_cfg.get("date_window_days", 0))
    keep_undated = bool(selection_cfg.get("keep_undated_items", True))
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

    if (
        not all_items
        and raw_items_before_filter
        and filter_stats.get("target_date")
    ):
        relaxed_window = max(window_days + 1, int(selection_cfg.get("date_relax_window_days", 2)))
        relaxed_items, relaxed_stats = filter_and_rank_source_items(
            raw_items_before_filter,
            user_brief=state.user_brief,
            window_days=relaxed_window,
            keep_undated=True,
        )
        if relaxed_items:
            all_items = relaxed_items
            state.add_decision(
                agent="scout",
                decision_type="source_date_filter_relaxed",
                chosen={
                    "from_window_days": window_days,
                    "to_window_days": relaxed_window,
                    "before": filter_stats,
                    "after": relaxed_stats,
                },
                rationale="用户指定历史日期时，上游源常按时区或发布日期延迟；严格当天为空则放宽窗口，但仍只保留真实 URL。",
                confidence=0.78,
            )

    if not all_items:
        allow_source_fallback = bool(selection_cfg.get("allow_source_fallback", False))
        no_fallback_mode = bool((state.config.get("pipeline", {}) or {}).get("no_fallback_mode", False))
        if not allow_source_fallback or no_fallback_mode:
            state.add_error(
                agent="scout",
                severity="critical",
                message=(
                    "没有抓到可用真实信息源，已阻止 about:pipi fallback。"
                    f" filter_stats={filter_stats}"
                ),
            )
            state.raw_items = []
            return state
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
