"""Scout (侦察兵) - 抓所有启用的信息源 + 去重"""
from __future__ import annotations

import hashlib
from concurrent.futures import ThreadPoolExecutor, as_completed

from core.state import PipiState, SourceItem
from sources import REGISTRY


def _dedup_key(item: SourceItem) -> str:
    """以标题哈希 + URL 去重"""
    return hashlib.md5(
        (item.url + "::" + (item.title or "")).encode("utf-8")
    ).hexdigest()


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
                state.add_error(agent="scout", message=f"{name}: {e}", severity="warning")
                continue
            for it in items:
                k = _dedup_key(it)
                if k in seen_keys:
                    continue
                seen_keys.add(k)
                all_items.append(it)

    state.raw_items = all_items
    state.add_decision(
        agent="scout",
        decision_type="items_collected",
        chosen={"total": len(all_items)},
        rationale=f"从 {len(enabled)} 个源去重后",
    )
    return state
