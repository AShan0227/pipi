"""可选的向量索引（ChromaDB） - 没装就跳过"""
from __future__ import annotations

import os
from pathlib import Path


class VectorStore:
    def __init__(self, path: str = "./data/knowledge/vector_store"):
        self.path = Path(path)
        self._client = None
        self._collection = None
        try:
            import chromadb  # type: ignore
            self.path.mkdir(parents=True, exist_ok=True)
            self._client = chromadb.PersistentClient(path=str(self.path))
            self._collection = self._client.get_or_create_collection(
                name="pipi_kb",
                metadata={"hnsw:space": "cosine"},
            )
        except ImportError:
            self._client = None

    def available(self) -> bool:
        return self._client is not None

    def add(self, doc_id: str, text: str, metadata: dict | None = None) -> bool:
        if not self.available():
            return False
        try:
            self._collection.add(
                ids=[doc_id], documents=[text],
                metadatas=[metadata or {}],
            )
            return True
        except Exception:
            return False

    def query(self, text: str, limit: int = 10) -> list[dict]:
        if not self.available():
            return []
        try:
            r = self._collection.query(query_texts=[text], n_results=limit)
            results = []
            for i in range(len(r.get("ids", [[]])[0])):
                results.append({
                    "id": r["ids"][0][i],
                    "document": r["documents"][0][i] if r.get("documents") else "",
                    "metadata": r["metadatas"][0][i] if r.get("metadatas") else {},
                    "distance": r["distances"][0][i] if r.get("distances") else None,
                })
            return results
        except Exception:
            return []
