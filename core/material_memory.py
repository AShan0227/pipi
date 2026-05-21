"""Local material memory with a dependency-light JSONL fallback.

The first version keeps JSONL as the source of truth and treats vector stores as
optional acceleration layers. This lets PIPI remember material assets on small
local setups while leaving a clean path for OpenCLIP + Chroma indexing.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, model_validator

DEFAULT_MEMORY_PATH = Path("data/material_memory/material_memory.jsonl")
DEFAULT_CHROMA_PATH = Path("data/material_memory/chroma")
DEFAULT_CHROMA_COLLECTION = "pipi_material_memory"

_TOKEN_RE = re.compile(r"[a-zA-Z][a-zA-Z0-9_+-]{1,}|[\u4e00-\u9fff]{1,}|\d+(?:\.\d+)?")
_VECTOR_METADATA_KEYS = (
    "embedding",
    "clip_embedding",
    "visual_embedding",
    "image_embedding",
    "openclip_embedding",
    "open_clip_embedding",
    "visual_vector",
)


def _utcnow_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":"))


def _content_hash(payload: dict[str, Any]) -> str:
    return "sha256:" + hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def _hash_payload(record: MaterialMemoryRecord) -> dict[str, Any]:
    return {
        "kind": record.kind,
        "title": record.title,
        "description": record.description,
        "local_path": record.local_path,
        "source_url": record.source_url,
        "provider": record.provider,
        "license": record.license,
        "metadata": record.metadata,
        "text": record.text,
    }


def _is_number_list(value: Any) -> bool:
    if not isinstance(value, (list, tuple)) or not value:
        return False
    return all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value)


def _coerce_embedding(value: Any) -> list[float] | None:
    if not _is_number_list(value):
        return None
    return [float(v) for v in value]


def _embedding_from_metadata(metadata: dict[str, Any]) -> list[float] | None:
    for key in _VECTOR_METADATA_KEYS:
        embedding = _coerce_embedding(metadata.get(key))
        if embedding:
            return embedding
    return None


def _metadata_text_values(value: Any, *, key_hint: str = "") -> list[str]:
    key_lower = key_hint.lower()
    if "embedding" in key_lower or "vector" in key_lower:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, (int, float, bool)) and not isinstance(value, bool):
        return [str(value)]
    if isinstance(value, dict):
        out: list[str] = []
        for key, item in value.items():
            out.extend(_metadata_text_values(item, key_hint=str(key)))
        return out
    if isinstance(value, list):
        out = []
        for item in value:
            out.extend(_metadata_text_values(item, key_hint=key_hint))
        return out
    return []


def _asset_text(asset: Any, metadata: dict[str, Any]) -> str:
    parts = [
        getattr(asset, "title", "") or "",
        getattr(asset, "description", "") or "",
        getattr(asset, "purpose", "") or "",
        getattr(asset, "provider", "") or "",
        getattr(asset, "source_url", "") or "",
        getattr(asset, "license", "") or "",
    ]
    parts.extend(_metadata_text_values(metadata))
    return " ".join(str(part).strip() for part in parts if str(part or "").strip())


def _tokens(text: str) -> list[str]:
    tokens: list[str] = []
    for match in _TOKEN_RE.finditer(text or ""):
        token = match.group(0).lower()
        tokens.append(token)
        if re.fullmatch(r"[\u4e00-\u9fff]+", token) and len(token) > 1:
            tokens.extend(token[i : i + 2] for i in range(len(token) - 1))
            tokens.extend(token)
    return tokens


def _record_text(record: MaterialMemoryRecord) -> str:
    return " ".join(
        part
        for part in [
            record.title,
            record.description,
            record.text,
            record.provider,
            record.source_url,
            record.license or "",
            " ".join(_metadata_text_values(record.metadata)),
        ]
        if part
    )


def _lexical_score(query: str, record: MaterialMemoryRecord) -> tuple[float, list[str]]:
    query_tokens = set(_tokens(query))
    if not query_tokens:
        return 0.0, []

    searchable = _record_text(record)
    record_tokens = set(_tokens(searchable))
    matched = sorted(query_tokens & record_tokens)
    if not matched:
        return 0.0, []

    score = len(matched) / max(1, len(query_tokens))
    query_lower = (query or "").strip().lower()
    searchable_lower = searchable.lower()
    if query_lower and query_lower in searchable_lower:
        score += 0.5

    title_tokens = set(_tokens(record.title))
    if title_tokens:
        score += 0.2 * (len(query_tokens & title_tokens) / max(1, len(query_tokens)))

    return round(score, 6), matched


def lightweight_text_embedding(text: str, dim: int = 64) -> list[float]:
    """Build a tiny deterministic lexical embedding for fallback-only scoring."""
    dim = max(1, int(dim or 64))
    vector = [0.0] * dim
    for token in _tokens(text):
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        index = int.from_bytes(digest[:4], "big") % dim
        sign = 1.0 if digest[4] % 2 == 0 else -1.0
        vector[index] += sign
    norm = math.sqrt(sum(v * v for v in vector))
    if norm <= 0:
        return vector
    return [v / norm for v in vector]


def cosine_similarity(left: list[float] | None, right: list[float] | None) -> float:
    if not left or not right:
        return 0.0
    dim = min(len(left), len(right))
    if dim <= 0:
        return 0.0
    a = [float(v) for v in left[:dim]]
    b = [float(v) for v in right[:dim]]
    norm_a = math.sqrt(sum(v * v for v in a))
    norm_b = math.sqrt(sum(v * v for v in b))
    if norm_a <= 0 or norm_b <= 0:
        return 0.0
    return sum(x * y for x, y in zip(a, b, strict=False)) / (norm_a * norm_b)


class MaterialMemoryRecord(BaseModel):
    """Searchable long-term record derived from a MaterialAsset."""

    asset_id: str
    kind: str = ""
    title: str = ""
    description: str = ""
    local_path: str | None = None
    source_url: str = ""
    provider: str = ""
    license: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    text: str = ""
    embedding: list[float] | None = None
    hash: str = ""
    created_at: str = Field(default_factory=_utcnow_iso)
    updated_at: str = Field(default_factory=_utcnow_iso)
    timestamps: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _finalize(self) -> MaterialMemoryRecord:
        if not self.hash:
            self.hash = _content_hash(_hash_payload(self))
        if not self.created_at:
            self.created_at = _utcnow_iso()
        if not self.updated_at:
            self.updated_at = self.created_at
        if not self.timestamps:
            self.timestamps = {"created_at": self.created_at, "updated_at": self.updated_at}
        else:
            self.timestamps.setdefault("created_at", self.created_at)
            self.timestamps.setdefault("updated_at", self.updated_at)
        return self

    @classmethod
    def from_asset(
        cls,
        asset: Any,
        *,
        text: str | None = None,
        embedding: list[float] | None = None,
        now: str | None = None,
    ) -> MaterialMemoryRecord:
        """Create a memory record from core.state.MaterialAsset or a compatible object."""
        metadata = dict(getattr(asset, "metadata", {}) or {})
        created_at = now or _utcnow_iso()
        record_text = text if text is not None else _asset_text(asset, metadata)
        record_embedding = embedding if embedding is not None else _embedding_from_metadata(metadata)
        return cls(
            asset_id=str(getattr(asset, "asset_id", "")),
            kind=str(getattr(asset, "kind", "") or ""),
            title=str(getattr(asset, "title", "") or ""),
            description=str(getattr(asset, "description", "") or ""),
            local_path=getattr(asset, "local_path", None),
            source_url=str(getattr(asset, "source_url", "") or ""),
            provider=str(getattr(asset, "provider", "") or ""),
            license=getattr(asset, "license", None),
            metadata=metadata,
            text=record_text,
            embedding=record_embedding,
            created_at=created_at,
            updated_at=created_at,
            timestamps={"created_at": created_at, "updated_at": created_at},
        )


class MaterialMemorySearchResult(BaseModel):
    record: MaterialMemoryRecord
    score: float
    lexical_score: float = 0.0
    embedding_score: float = 0.0
    matched_terms: list[str] = Field(default_factory=list)


def record_from_material_asset(asset: Any, **kwargs: Any) -> MaterialMemoryRecord:
    return MaterialMemoryRecord.from_asset(asset, **kwargs)


def _coerce_record(value: MaterialMemoryRecord | dict[str, Any]) -> MaterialMemoryRecord:
    if isinstance(value, MaterialMemoryRecord):
        return value
    return MaterialMemoryRecord.model_validate(value)


def _coerce_record_list(
    records: MaterialMemoryRecord | dict[str, Any] | Iterable[MaterialMemoryRecord | dict[str, Any]],
) -> list[MaterialMemoryRecord]:
    if isinstance(records, (MaterialMemoryRecord, dict)):
        return [_coerce_record(records)]
    return [_coerce_record(record) for record in records]


def _resolve_relative(path: str | Path) -> Path:
    resolved = Path(path).expanduser()
    if resolved.is_absolute():
        return resolved
    return Path.cwd() / resolved


def _score_record(
    query: str,
    record: MaterialMemoryRecord,
    *,
    query_embedding: list[float] | None = None,
) -> MaterialMemorySearchResult:
    lexical, matched = _lexical_score(query, record)
    embedding_score = 0.0
    explicit_embedding = query_embedding is not None
    if record.embedding:
        candidate_query_embedding = query_embedding
        if candidate_query_embedding is None and lexical > 0:
            candidate_query_embedding = lightweight_text_embedding(query, len(record.embedding))
        if candidate_query_embedding is not None:
            raw_cosine = cosine_similarity(candidate_query_embedding, record.embedding)
            embedding_score = max(0.0, raw_cosine) * (0.35 if explicit_embedding else 0.12)
    return MaterialMemorySearchResult(
        record=record,
        score=round(lexical + embedding_score, 6),
        lexical_score=lexical,
        embedding_score=round(embedding_score, 6),
        matched_terms=matched,
    )


class JSONLMemoryStore:
    """Dependency-free material memory store backed by one JSONL file."""

    def __init__(self, path: str | Path = DEFAULT_MEMORY_PATH):
        self.path = Path(path)

    def available(self) -> bool:
        return True

    def load_records(self) -> list[MaterialMemoryRecord]:
        if not self.path.exists():
            return []
        records: list[MaterialMemoryRecord] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                records.append(MaterialMemoryRecord.model_validate_json(line))
            except Exception:
                continue
        return records

    def _write_records(self, records: list[MaterialMemoryRecord]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.path.with_suffix(self.path.suffix + ".tmp")
        payload = "\n".join(record.model_dump_json() for record in records)
        tmp_path.write_text(payload + ("\n" if payload else ""), encoding="utf-8")
        tmp_path.replace(self.path)

    def upsert(
        self,
        records: MaterialMemoryRecord | dict[str, Any] | Iterable[MaterialMemoryRecord | dict[str, Any]],
    ) -> int:
        batch = _coerce_record_list(records)
        existing = self.load_records()

        for incoming in batch:
            now = _utcnow_iso()
            replaced: MaterialMemoryRecord | None = None
            remaining: list[MaterialMemoryRecord] = []
            for current in existing:
                same_asset = bool(incoming.asset_id and current.asset_id == incoming.asset_id)
                same_hash = bool(incoming.hash and current.hash == incoming.hash)
                if same_asset or same_hash:
                    replaced = replaced or current
                    continue
                remaining.append(current)
            if replaced:
                incoming.created_at = replaced.created_at
                incoming.timestamps["created_at"] = replaced.timestamps.get("created_at", replaced.created_at)
            incoming.updated_at = now
            incoming.timestamps["updated_at"] = now
            remaining.append(incoming)
            existing = remaining

        self._write_records(existing)
        return len(batch)

    def search(
        self,
        query: str,
        limit: int = 10,
        *,
        query_embedding: list[float] | None = None,
    ) -> list[MaterialMemorySearchResult]:
        records = self.load_records()
        if limit <= 0:
            return []
        if not (query or "").strip():
            recent = sorted(records, key=lambda record: record.updated_at or record.created_at, reverse=True)
            return [
                MaterialMemorySearchResult(record=record, score=0.0)
                for record in recent[:limit]
            ]

        ranked = [
            _score_record(query, record, query_embedding=query_embedding)
            for record in records
        ]
        ranked = [result for result in ranked if result.score > 0]
        ranked.sort(
            key=lambda result: (
                result.score,
                result.lexical_score,
                result.record.updated_at or result.record.created_at,
            ),
            reverse=True,
        )
        return ranked[:limit]


def _import_chromadb() -> Any | None:
    try:
        import chromadb  # type: ignore
    except Exception:
        return None
    return chromadb


def _chroma_metadata(record: MaterialMemoryRecord) -> dict[str, Any]:
    return {
        "asset_id": record.asset_id,
        "kind": record.kind,
        "title": record.title,
        "source_url": record.source_url,
        "local_path": record.local_path or "",
        "provider": record.provider,
        "license": record.license or "",
        "hash": record.hash,
        "record_json": record.model_dump_json(),
    }


class ChromaMemoryStore:
    """Optional Chroma-backed layer with JSONL as the durable fallback."""

    def __init__(
        self,
        persist_dir: str | Path = DEFAULT_CHROMA_PATH,
        *,
        collection_name: str = DEFAULT_CHROMA_COLLECTION,
        jsonl_path: str | Path = DEFAULT_MEMORY_PATH,
    ):
        self.persist_dir = Path(persist_dir)
        self.collection_name = collection_name
        self.fallback = JSONLMemoryStore(jsonl_path)
        self._client = None
        self._collection = None

        chromadb = _import_chromadb()
        if chromadb is None:
            return
        try:
            self.persist_dir.mkdir(parents=True, exist_ok=True)
            self._client = chromadb.PersistentClient(path=str(self.persist_dir))
            self._collection = self._client.get_or_create_collection(
                name=collection_name,
                metadata={"hnsw:space": "cosine"},
            )
        except Exception:
            self._client = None
            self._collection = None

    def available(self) -> bool:
        return self._collection is not None

    def load_records(self) -> list[MaterialMemoryRecord]:
        return self.fallback.load_records()

    def upsert(
        self,
        records: MaterialMemoryRecord | dict[str, Any] | Iterable[MaterialMemoryRecord | dict[str, Any]],
    ) -> int:
        batch = _coerce_record_list(records)
        written = self.fallback.upsert(batch)
        if not self.available():
            return written

        vector_records = [record for record in batch if record.embedding]
        if not vector_records:
            return written
        try:
            self._collection.upsert(
                ids=[record.hash or record.asset_id for record in vector_records],
                embeddings=[record.embedding for record in vector_records],
                documents=[_record_text(record) for record in vector_records],
                metadatas=[_chroma_metadata(record) for record in vector_records],
            )
        except Exception:
            return written
        return written

    def search(
        self,
        query: str,
        limit: int = 10,
        *,
        query_embedding: list[float] | None = None,
    ) -> list[MaterialMemorySearchResult]:
        fallback_results = self.fallback.search(query, limit=limit, query_embedding=query_embedding)
        if not self.available() or not query_embedding or limit <= 0:
            return fallback_results

        by_hash = {result.record.hash: result for result in fallback_results}
        try:
            response = self._collection.query(query_embeddings=[query_embedding], n_results=limit)
        except Exception:
            return fallback_results

        ids = response.get("ids", [[]])[0] if response else []
        metadatas = response.get("metadatas", [[]])[0] if response else []
        distances = response.get("distances", [[]])[0] if response else []
        for index, _ in enumerate(ids):
            metadata = metadatas[index] if index < len(metadatas) else {}
            raw = (metadata or {}).get("record_json")
            if not raw:
                continue
            try:
                record = MaterialMemoryRecord.model_validate_json(raw)
            except Exception:
                continue
            distance = float(distances[index]) if index < len(distances) and distances[index] is not None else 1.0
            vector_score = max(0.0, 1.0 - distance)
            existing = by_hash.get(record.hash)
            if existing:
                existing.score = round(max(existing.score, existing.score + 0.35 * vector_score), 6)
                existing.embedding_score = round(max(existing.embedding_score, 0.35 * vector_score), 6)
            else:
                by_hash[record.hash] = MaterialMemorySearchResult(
                    record=record,
                    score=round(0.35 * vector_score, 6),
                    embedding_score=round(0.35 * vector_score, 6),
                )

        results = list(by_hash.values())
        results.sort(key=lambda result: result.score, reverse=True)
        return results[:limit]


def _material_memory_config(config: dict[str, Any] | None) -> tuple[dict[str, Any], dict[str, Any]]:
    root = dict(config or {})
    nested = root.get("material_memory")
    if isinstance(nested, dict):
        return dict(nested), root
    return root, root


def create_material_memory_store(config: dict[str, Any] | None = None) -> JSONLMemoryStore | ChromaMemoryStore:
    cfg, root = _material_memory_config(config)
    data_dir = Path(str(cfg.get("data_dir") or root.get("data_dir") or "./data"))
    jsonl_path = cfg.get("jsonl_path") or cfg.get("path") or data_dir / "material_memory" / "material_memory.jsonl"
    chroma_persist_dir = cfg.get("chroma_persist_dir") or data_dir / "material_memory" / "chroma"
    collection_name = str(cfg.get("chroma_collection_name") or DEFAULT_CHROMA_COLLECTION)
    backend = str(cfg.get("backend") or cfg.get("store") or "").lower()
    chroma_enabled = bool(cfg.get("chroma_enabled") or backend in {"chroma", "chromadb"})

    jsonl_path = _resolve_relative(jsonl_path)
    if not chroma_enabled:
        return JSONLMemoryStore(jsonl_path)

    chroma_store = ChromaMemoryStore(
        _resolve_relative(chroma_persist_dir),
        collection_name=collection_name,
        jsonl_path=jsonl_path,
    )
    if chroma_store.available():
        return chroma_store
    return JSONLMemoryStore(jsonl_path)


def search(
    query: str,
    limit: int = 10,
    *,
    config: dict[str, Any] | None = None,
    query_embedding: list[float] | None = None,
) -> list[MaterialMemorySearchResult]:
    return create_material_memory_store(config).search(query, limit=limit, query_embedding=query_embedding)


__all__ = [
    "ChromaMemoryStore",
    "JSONLMemoryStore",
    "MaterialMemoryRecord",
    "MaterialMemorySearchResult",
    "cosine_similarity",
    "create_material_memory_store",
    "lightweight_text_embedding",
    "record_from_material_asset",
    "search",
]
