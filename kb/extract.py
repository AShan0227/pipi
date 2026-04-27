"""从原始 items 抽实体/关系/事件 - 用 Claude CLI"""
from __future__ import annotations

import json

from apis.llm import get_llm
from kb.store import get_store


EXTRACT_PROMPT = """你是 AI 圈情报员。从下面的内容中抽取**结构化情报**。

输出严格 JSON：
{
  "entities": [
    {"kind": "person|company|product|concept|event", "name": "权威名", "aliases": [], "description": "一句话"},
    ...
  ],
  "relations": [
    {"src": "实体名", "dst": "实体名", "type": "works_for|founded|launched|criticized|acquired|partnered_with|competes_with|backed_by|uses", "note": "证据/语境"},
    ...
  ],
  "events": [
    {"title": "短标题", "description": "1-2 句", "happened_at": "ISO 日期或 null", "importance": 0.0-1.0}
  ],
  "narrative_hints": ["可能属于的故事线名称（短）"]
}

只抽**AI 圈相关**的（人/公司/产品/事件），过滤掉无关内容。
保守抽取：宁少勿错。
"""


def extract_facts(items: list[dict], max_per_call: int = 5) -> dict:
    """对一批 items 抽信息，返回 {entities_added, relations_added, events_added}"""
    if not items:
        return {"entities_added": 0, "relations_added": 0, "events_added": 0}

    llm = get_llm("fast")  # haiku 够用，便宜
    store = get_store()

    stats = {"entities_added": 0, "relations_added": 0, "events_added": 0}

    # 分批
    for i in range(0, len(items), max_per_call):
        batch = items[i:i + max_per_call]
        content = "\n\n---\n\n".join(
            f"[{it.get('source', '?')}] {it.get('title', '')}\n"
            f"URL: {it.get('url', '')}\n"
            f"摘要: {(it.get('summary') or '')[:600]}"
            for it in batch
        )

        try:
            data, _ = llm.chat_json(
                messages=content,
                system=EXTRACT_PROMPT,
                temperature=0.2,
            )
        except Exception:
            continue

        item_ids = [it.get("item_id") for it in batch if it.get("item_id")]
        ent_id_map: dict[str, int] = {}

        for ent in data.get("entities", []):
            if not (ent.get("name") and ent.get("kind")):
                continue
            eid = store.upsert_entity(
                kind=ent["kind"],
                canonical_name=ent["name"],
                aliases=ent.get("aliases", []),
                description=ent.get("description", ""),
            )
            ent_id_map[ent["name"]] = eid
            stats["entities_added"] += 1

        for rel in data.get("relations", []):
            src_name = rel.get("src")
            dst_name = rel.get("dst")
            rtype = rel.get("type", "")
            if not (src_name and dst_name and rtype):
                continue
            src_id = ent_id_map.get(src_name) or _resolve_entity(store, src_name)
            dst_id = ent_id_map.get(dst_name) or _resolve_entity(store, dst_name)
            if not (src_id and dst_id):
                continue
            store.upsert_relation(
                src_id, dst_id, rtype,
                evidence_item_ids=item_ids,
                note=rel.get("note", ""),
            )
            stats["relations_added"] += 1

        for ev in data.get("events", []):
            if not ev.get("title"):
                continue
            store.add_event(
                title=ev["title"],
                description=ev.get("description", ""),
                happened_at=ev.get("happened_at"),
                importance=float(ev.get("importance", 0.5)),
                item_ids=item_ids,
                entity_ids=list(ent_id_map.values()),
            )
            stats["events_added"] += 1

    return stats


def _resolve_entity(store, name: str) -> int | None:
    """模糊查实体（已存在但叫法不同）"""
    for kind in ("person", "company", "product", "concept", "event"):
        ent = store.find_entity(kind, name)
        if ent:
            return ent["entity_id"]
    return None
