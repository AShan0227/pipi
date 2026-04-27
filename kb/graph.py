"""关系图查询"""
from __future__ import annotations

from kb.store import get_store


def context_for_entity(name: str, kind: str | None = None, depth: int = 1) -> dict:
    """给定一个实体名，拉它的邻居（用于编剧"背景人物"）"""
    store = get_store()
    ent = None
    for k in ([kind] if kind else ["person", "company", "product", "concept", "event"]):
        ent = store.find_entity(k, name)
        if ent:
            break
    if not ent:
        return {"entity": None, "neighbors": []}
    neighbors = store.neighbors(ent["entity_id"], max_depth=depth)
    return {"entity": ent, "neighbors": neighbors}


def hot_today(days: int = 1, limit: int = 20) -> dict:
    store = get_store()
    return {
        "people": store.hot_entities("person", days=days, limit=limit),
        "companies": store.hot_entities("company", days=days, limit=limit),
        "products": store.hot_entities("product", days=days, limit=limit),
    }
