"""信息源 → KB 摄入"""
from __future__ import annotations

import hashlib
from typing import Iterable

from core.state import SourceItem
from kb.store import RawArchive, get_store


def _hash(item: SourceItem) -> str:
    s = f"{item.url}::{item.title}::{(item.summary or '')[:200]}"
    return hashlib.md5(s.encode("utf-8")).hexdigest()


def ingest_items(items: Iterable[SourceItem]) -> dict:
    """把 SourceItem 列表灌进 KB

    Returns: stats {new, dup, total}
    """
    store = get_store()
    archive = RawArchive()

    new_count = 0
    dup_count = 0
    total = 0
    for it in items:
        total += 1
        h = _hash(it)
        raw_path = archive.append({
            **it.model_dump(mode="json"),
            "content_hash": h,
        })
        was_new = store.upsert_item({
            "item_id": it.item_id,
            "source": it.source,
            "source_category": it.source_category,
            "url": it.url,
            "title": it.title,
            "author": it.author,
            "summary": it.summary,
            "full_text": it.full_text,
            "published_at": it.published_at.isoformat() if it.published_at else None,
            "metrics_json": _json(it.metrics),
            "raw_path": raw_path,
            "content_hash": h,
        })
        if was_new:
            new_count += 1
        else:
            dup_count += 1
    return {"new": new_count, "dup": dup_count, "total": total}


def _json(obj):
    import json as _j
    return _j.dumps(obj, ensure_ascii=False, default=str)
