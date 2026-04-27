"""SQLite + FTS5 全文索引 - KB 关系存储"""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

DEFAULT_DB = Path("./data/knowledge/pipi_kb.db")

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA foreign_keys=ON;

-- 原始素材（来自 sources）
CREATE TABLE IF NOT EXISTS items (
    item_id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    source_category TEXT,
    url TEXT,
    title TEXT,
    author TEXT,
    summary TEXT,
    full_text TEXT,
    published_at TEXT,
    fetched_at TEXT DEFAULT CURRENT_TIMESTAMP,
    metrics_json TEXT,
    raw_path TEXT,                                  -- 指向 raw JSONL 行号
    content_hash TEXT UNIQUE
);
CREATE INDEX IF NOT EXISTS idx_items_published ON items(published_at);
CREATE INDEX IF NOT EXISTS idx_items_source ON items(source);

CREATE VIRTUAL TABLE IF NOT EXISTS items_fts USING fts5(
    title, summary, full_text,
    content=items, content_rowid=rowid,
    tokenize='unicode61 remove_diacritics 2'
);
CREATE TRIGGER IF NOT EXISTS items_ai AFTER INSERT ON items BEGIN
  INSERT INTO items_fts(rowid, title, summary, full_text)
    VALUES (new.rowid, new.title, new.summary, new.full_text);
END;
CREATE TRIGGER IF NOT EXISTS items_ad AFTER DELETE ON items BEGIN
  INSERT INTO items_fts(items_fts, rowid, title, summary, full_text)
    VALUES('delete', old.rowid, old.title, old.summary, old.full_text);
END;

-- 实体（人/公司/产品/概念/事件）
CREATE TABLE IF NOT EXISTS entities (
    entity_id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,                             -- person / company / product / concept / event
    canonical_name TEXT NOT NULL,
    aliases TEXT,                                   -- JSON array
    description TEXT,
    first_seen TEXT DEFAULT CURRENT_TIMESTAMP,
    last_seen TEXT DEFAULT CURRENT_TIMESTAMP,
    mentions_count INTEGER DEFAULT 0,
    metadata_json TEXT,
    UNIQUE(kind, canonical_name)
);
CREATE INDEX IF NOT EXISTS idx_entities_kind ON entities(kind);
CREATE INDEX IF NOT EXISTS idx_entities_last_seen ON entities(last_seen);

-- 实体关系
CREATE TABLE IF NOT EXISTS relations (
    relation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    src_entity INTEGER NOT NULL,
    dst_entity INTEGER NOT NULL,
    relation_type TEXT NOT NULL,                    -- works_for / founded / criticized / acquired / launched...
    strength REAL DEFAULT 0.5,
    first_seen TEXT DEFAULT CURRENT_TIMESTAMP,
    last_seen TEXT DEFAULT CURRENT_TIMESTAMP,
    evidence_item_ids TEXT,                         -- JSON array of items.item_id
    note TEXT,
    FOREIGN KEY(src_entity) REFERENCES entities(entity_id),
    FOREIGN KEY(dst_entity) REFERENCES entities(entity_id),
    UNIQUE(src_entity, dst_entity, relation_type)
);

-- 事件 (重要时间点)
CREATE TABLE IF NOT EXISTS events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    description TEXT,
    happened_at TEXT,
    importance REAL DEFAULT 0.5,
    item_ids TEXT,                                  -- 关联的原始 items
    entity_ids TEXT,                                -- 关联的 entities
    narrative_id INTEGER,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_events_happened ON events(happened_at);
CREATE INDEX IF NOT EXISTS idx_events_narrative ON events(narrative_id);

-- 故事线
CREATE TABLE IF NOT EXISTS narratives (
    narrative_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    summary TEXT,
    started_at TEXT,
    last_updated TEXT DEFAULT CURRENT_TIMESTAMP,
    status TEXT DEFAULT 'active',                  -- active / dormant / closed
    metadata_json TEXT
);

-- agent → 历史 run 已经讲过的（去重）
CREATE TABLE IF NOT EXISTS used_topics (
    used_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT,
    topic_title TEXT,
    topic_keywords TEXT,
    used_at TEXT DEFAULT CURRENT_TIMESTAMP,
    item_ids TEXT
);
CREATE INDEX IF NOT EXISTS idx_used_topics_at ON used_topics(used_at);
"""


_lock = threading.Lock()


class RelationalStore:
    def __init__(self, path: str | Path = None):
        self.path = Path(path or DEFAULT_DB)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as c:
            c.executescript(SCHEMA)

    @contextmanager
    def _conn(self):
        with _lock:
            conn = sqlite3.connect(str(self.path), timeout=30)
            conn.row_factory = sqlite3.Row
            try:
                yield conn
                conn.commit()
            finally:
                conn.close()

    # ===== Items =====
    def upsert_item(self, item: dict) -> bool:
        """返回 True 表示新增（去重命中返回 False）"""
        cols = ["item_id", "source", "source_category", "url", "title", "author",
                "summary", "full_text", "published_at", "metrics_json",
                "raw_path", "content_hash"]
        vals = [item.get(c) for c in cols]
        with self._conn() as c:
            cur = c.execute(
                "SELECT 1 FROM items WHERE content_hash = ? OR item_id = ?",
                (item.get("content_hash"), item.get("item_id")),
            )
            if cur.fetchone():
                return False
            c.execute(
                f"INSERT INTO items ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                vals,
            )
        return True

    def search_items(self, query: str, limit: int = 20, since_iso: str | None = None) -> list[dict]:
        """FTS5 全文检索"""
        sql = """
        SELECT items.* FROM items
        JOIN items_fts ON items.rowid = items_fts.rowid
        WHERE items_fts MATCH ?
        """
        args: list = [query]
        if since_iso:
            sql += " AND items.published_at > ?"
            args.append(since_iso)
        sql += " ORDER BY items.published_at DESC LIMIT ?"
        args.append(limit)
        with self._conn() as c:
            return [dict(r) for r in c.execute(sql, args).fetchall()]

    def recent_items(self, hours: int = 24, source: str | None = None, limit: int = 100) -> list[dict]:
        sql = "SELECT * FROM items WHERE fetched_at > datetime('now', ?) "
        args: list = [f"-{hours} hours"]
        if source:
            sql += "AND source = ? "
            args.append(source)
        sql += "ORDER BY published_at DESC LIMIT ?"
        args.append(limit)
        with self._conn() as c:
            return [dict(r) for r in c.execute(sql, args).fetchall()]

    # ===== Entities =====
    def upsert_entity(self, kind: str, canonical_name: str, *,
                      aliases: list[str] | None = None,
                      description: str = "",
                      metadata: dict | None = None) -> int:
        with self._conn() as c:
            cur = c.execute(
                "SELECT entity_id, mentions_count FROM entities WHERE kind = ? AND canonical_name = ?",
                (kind, canonical_name),
            )
            row = cur.fetchone()
            if row:
                c.execute(
                    "UPDATE entities SET last_seen = datetime('now'), mentions_count = mentions_count + 1, "
                    "description = COALESCE(NULLIF(?, ''), description) WHERE entity_id = ?",
                    (description, row["entity_id"]),
                )
                return row["entity_id"]
            cur = c.execute(
                "INSERT INTO entities(kind, canonical_name, aliases, description, metadata_json, mentions_count) "
                "VALUES (?, ?, ?, ?, ?, 1)",
                (
                    kind, canonical_name,
                    json.dumps(aliases or [], ensure_ascii=False),
                    description,
                    json.dumps(metadata or {}, ensure_ascii=False),
                ),
            )
            return cur.lastrowid

    def find_entity(self, kind: str, name: str) -> dict | None:
        with self._conn() as c:
            cur = c.execute(
                "SELECT * FROM entities WHERE kind = ? AND "
                "(canonical_name = ? OR aliases LIKE ?)",
                (kind, name, f"%\"{name}\"%"),
            )
            row = cur.fetchone()
            return dict(row) if row else None

    def hot_entities(self, kind: str | None = None, days: int = 7, limit: int = 30) -> list[dict]:
        sql = "SELECT * FROM entities WHERE last_seen > datetime('now', ?) "
        args: list = [f"-{days} days"]
        if kind:
            sql += "AND kind = ? "
            args.append(kind)
        sql += "ORDER BY mentions_count DESC LIMIT ?"
        args.append(limit)
        with self._conn() as c:
            return [dict(r) for r in c.execute(sql, args).fetchall()]

    # ===== Relations =====
    def upsert_relation(
        self, src_id: int, dst_id: int, relation_type: str,
        *, strength: float = 0.5, evidence_item_ids: list[str] | None = None,
        note: str = "",
    ) -> int:
        with self._conn() as c:
            cur = c.execute(
                "SELECT relation_id, evidence_item_ids FROM relations "
                "WHERE src_entity = ? AND dst_entity = ? AND relation_type = ?",
                (src_id, dst_id, relation_type),
            )
            row = cur.fetchone()
            if row:
                existing = json.loads(row["evidence_item_ids"] or "[]")
                merged = list(set(existing + (evidence_item_ids or [])))
                c.execute(
                    "UPDATE relations SET last_seen = datetime('now'), "
                    "evidence_item_ids = ?, strength = MIN(1.0, strength + 0.05) WHERE relation_id = ?",
                    (json.dumps(merged), row["relation_id"]),
                )
                return row["relation_id"]
            cur = c.execute(
                "INSERT INTO relations(src_entity, dst_entity, relation_type, strength, "
                "evidence_item_ids, note) VALUES (?, ?, ?, ?, ?, ?)",
                (src_id, dst_id, relation_type, strength,
                 json.dumps(evidence_item_ids or []), note),
            )
            return cur.lastrowid

    def neighbors(self, entity_id: int, max_depth: int = 1) -> list[dict]:
        """获取实体邻居（关系图）"""
        results: list[dict] = []
        seen: set[int] = {entity_id}
        frontier = [entity_id]
        for _ in range(max_depth):
            next_frontier: list[int] = []
            for eid in frontier:
                with self._conn() as c:
                    rows = c.execute(
                        "SELECT r.*, e.canonical_name as dst_name, e.kind as dst_kind "
                        "FROM relations r JOIN entities e ON e.entity_id = r.dst_entity "
                        "WHERE r.src_entity = ? UNION ALL "
                        "SELECT r.*, e.canonical_name as dst_name, e.kind as dst_kind "
                        "FROM relations r JOIN entities e ON e.entity_id = r.src_entity "
                        "WHERE r.dst_entity = ?",
                        (eid, eid),
                    ).fetchall()
                for r in rows:
                    other = r["dst_entity"] if r["src_entity"] == eid else r["src_entity"]
                    if other in seen:
                        continue
                    seen.add(other)
                    next_frontier.append(other)
                    results.append(dict(r))
            frontier = next_frontier
        return results

    # ===== Events / Narratives =====
    def add_event(self, title: str, *, description: str = "", happened_at: str | None = None,
                  importance: float = 0.5, item_ids: list[str] | None = None,
                  entity_ids: list[int] | None = None, narrative_id: int | None = None) -> int:
        with self._conn() as c:
            cur = c.execute(
                "INSERT INTO events(title, description, happened_at, importance, "
                "item_ids, entity_ids, narrative_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (title, description, happened_at, importance,
                 json.dumps(item_ids or []), json.dumps(entity_ids or []), narrative_id),
            )
            return cur.lastrowid

    def upsert_narrative(self, name: str, summary: str = "", *, started_at: str | None = None) -> int:
        with self._conn() as c:
            cur = c.execute("SELECT narrative_id FROM narratives WHERE name = ?", (name,))
            row = cur.fetchone()
            if row:
                c.execute(
                    "UPDATE narratives SET summary = ?, last_updated = datetime('now') WHERE narrative_id = ?",
                    (summary, row["narrative_id"]),
                )
                return row["narrative_id"]
            cur = c.execute(
                "INSERT INTO narratives(name, summary, started_at) VALUES (?, ?, ?)",
                (name, summary, started_at or datetime.utcnow().isoformat()),
            )
            return cur.lastrowid

    def active_narratives(self, limit: int = 20) -> list[dict]:
        with self._conn() as c:
            return [dict(r) for r in c.execute(
                "SELECT * FROM narratives WHERE status = 'active' "
                "ORDER BY last_updated DESC LIMIT ?", (limit,)
            ).fetchall()]

    # ===== Used topics（去重）=====
    def mark_topic_used(self, run_id: str, topic_title: str,
                        keywords: list[str], item_ids: list[str]) -> None:
        with self._conn() as c:
            c.execute(
                "INSERT INTO used_topics(run_id, topic_title, topic_keywords, item_ids) "
                "VALUES (?, ?, ?, ?)",
                (run_id, topic_title, json.dumps(keywords), json.dumps(item_ids)),
            )

    def is_topic_recent(self, keywords: list[str], days: int = 7) -> list[dict]:
        if not keywords:
            return []
        with self._conn() as c:
            rows = c.execute(
                "SELECT * FROM used_topics WHERE used_at > datetime('now', ?) ",
                (f"-{days} days",),
            ).fetchall()
        out = []
        for r in rows:
            r_keys = set(json.loads(r["topic_keywords"] or "[]"))
            if any(k.lower() in {x.lower() for x in r_keys} for k in keywords):
                out.append(dict(r))
        return out

    # ===== 统计 =====
    def stats(self) -> dict:
        with self._conn() as c:
            return {
                "items": c.execute("SELECT COUNT(*) FROM items").fetchone()[0],
                "entities": c.execute("SELECT COUNT(*) FROM entities").fetchone()[0],
                "relations": c.execute("SELECT COUNT(*) FROM relations").fetchone()[0],
                "events": c.execute("SELECT COUNT(*) FROM events").fetchone()[0],
                "narratives": c.execute("SELECT COUNT(*) FROM narratives").fetchone()[0],
                "used_topics": c.execute("SELECT COUNT(*) FROM used_topics").fetchone()[0],
            }


_default_store: RelationalStore | None = None


def get_store() -> RelationalStore:
    global _default_store
    if _default_store is None:
        _default_store = RelationalStore()
    return _default_store
