"""Scout (侦察兵) - 抓所有启用的信息源 + 去重"""
from __future__ import annotations

import hashlib
import re
from concurrent.futures import ThreadPoolExecutor, as_completed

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

    with ThreadPoolExecutor(max_workers=min(8, len(enabled) or 1)) as pool:
        futures = {pool.submit(src.fetch): name for name, src in enabled}
        for fut in as_completed(futures):
            name = futures[fut]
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
            for it in items:
                k = _dedup_key(it)
                if k in seen_keys:
                    continue
                seen_keys.add(k)
                all_items.append(it)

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
