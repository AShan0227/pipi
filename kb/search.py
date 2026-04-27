"""三层检索 - keyword (FTS5) / entity / semantic (vector)"""
from __future__ import annotations

from kb.store import get_store
from kb.store.vector import VectorStore


class KBSearch:
    def __init__(self):
        self.store = get_store()
        self.vec = VectorStore()

    def keyword(self, query: str, limit: int = 20) -> list[dict]:
        """FTS5 全文检索"""
        return self.store.search_items(query, limit=limit)

    def by_entity(self, entity_name: str, depth: int = 1) -> dict:
        from kb.graph import context_for_entity
        return context_for_entity(entity_name, depth=depth)

    def semantic(self, query: str, limit: int = 10) -> list[dict]:
        """向量检索（如果 ChromaDB 装了）"""
        return self.vec.query(query, limit=limit)

    def for_topic(self, title: str, keywords: list[str], days: int = 30) -> dict:
        """编剧主调用：拉取一个选题的"全方位历史"

        - 关键词命中的旧 items
        - 涉及实体的关系网
        - 已经讲过的相同 keyword 的话题（去重提示）
        """
        # 关键词搜
        kw_query = " OR ".join(f'"{k}"' for k in keywords[:5]) or title
        items = self.keyword(kw_query, limit=15)

        # 已讲过的
        used = self.store.is_topic_recent(keywords, days=days)

        # 实体关系
        entity_contexts = []
        for k in keywords[:3]:
            ctx = self.by_entity(k, depth=1)
            if ctx.get("entity"):
                entity_contexts.append(ctx)

        return {
            "historical_items": items,
            "already_used_topics": used,
            "entity_contexts": entity_contexts,
            "active_narratives": self.store.active_narratives(limit=5),
        }
