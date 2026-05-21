from __future__ import annotations

import sys

from core.material_memory import (
    JSONLMemoryStore,
    MaterialMemoryRecord,
    create_material_memory_store,
)
from agents import material_curator
from core.state import MaterialAsset, MaterialPack, PipiState, Script, Segment


def test_jsonl_memory_upsert_dedupes_by_asset_id(tmp_path):
    store = JSONLMemoryStore(tmp_path / "material_memory.jsonl")
    asset = MaterialAsset(
        asset_id="mat_demo",
        kind="web_screenshot",
        provider="source",
        source_url="https://example.com/post",
        title="Old AI launch screenshot",
        description="old description",
        local_path="data/cache/old.png",
        license="public",
        metadata={"topic": "launch"},
    )
    store.upsert(MaterialMemoryRecord.from_asset(asset))

    updated_asset = asset.model_copy(
        update={
            "title": "New AI launch screenshot",
            "description": "fresh source-backed material",
            "metadata": {"topic": "launch", "rank": 1},
        }
    )
    store.upsert(MaterialMemoryRecord.from_asset(updated_asset))

    records = store.load_records()
    assert len(records) == 1
    assert records[0].asset_id == "mat_demo"
    assert records[0].title == "New AI launch screenshot"
    assert records[0].timestamps["created_at"] <= records[0].timestamps["updated_at"]


def test_jsonl_memory_search_lexical_and_embedding_bonus(tmp_path):
    store = JSONLMemoryStore(tmp_path / "material_memory.jsonl")
    store.upsert(
        [
            MaterialMemoryRecord(
                asset_id="mat_robot_a",
                kind="video_clip",
                title="Robot demo",
                source_url="https://example.com/a",
                text="robot warehouse demo footage",
                embedding=[1.0, 0.0],
            ),
            MaterialMemoryRecord(
                asset_id="mat_robot_b",
                kind="video_clip",
                title="Robot demo",
                source_url="https://example.com/b",
                text="robot warehouse demo footage",
                embedding=[0.0, 1.0],
            ),
            MaterialMemoryRecord(
                asset_id="mat_unrelated",
                kind="article",
                title="Funding memo",
                text="startup financing notes",
            ),
        ]
    )

    results = store.search("robot demo", limit=2, query_embedding=[1.0, 0.0])

    assert [result.record.asset_id for result in results] == ["mat_robot_a", "mat_robot_b"]
    assert results[0].embedding_score > results[1].embedding_score
    assert "robot" in results[0].matched_terms


def test_chroma_enabled_falls_back_to_jsonl_when_package_missing(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "chromadb", None)

    store = create_material_memory_store(
        {
            "data_dir": str(tmp_path / "data"),
            "material_memory": {"chroma_enabled": True},
        }
    )

    assert isinstance(store, JSONLMemoryStore)
    store.upsert(MaterialMemoryRecord(asset_id="mat_fallback", title="Fallback works", text="local jsonl"))
    assert store.search("fallback", limit=1)[0].record.asset_id == "mat_fallback"


def test_material_curator_recalls_video_clips_from_memory(tmp_path):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"fake video bytes")
    memory_path = tmp_path / "memory.jsonl"
    store = JSONLMemoryStore(memory_path)
    store.upsert(
        MaterialMemoryRecord(
            asset_id="mat_memory_clip",
            kind="video_clip",
            provider="wikimedia",
            title="OpenAI product demo",
            description="OpenAI product demo interface video",
            local_path=str(video),
            source_url="https://example.com/openai-video",
            text="OpenAI product demo interface video",
            metadata={"start_seconds": 0.0, "end_seconds": 3.0, "clip_key": "memory:openai"},
        )
    )
    segment = Segment(order=1, purpose="evidence", text="OpenAI product demo interface matters")
    state = PipiState(
        config={
            "data_dir": str(tmp_path / "data"),
            "material_memory": {"enabled": True, "jsonl_path": str(memory_path)},
            "material_curator": {
                "enabled": True,
                "material_memory_recall": True,
                "material_memory_recall_per_segment": 2,
                "min_score": 0.01,
            },
        },
        final_script=Script(
            topic_id="topic",
            title="AI news",
            hook="OpenAI demo",
            segments=[segment],
            outro="done",
        ),
        material_pack=MaterialPack(topic_id="topic", assets=[]),
    )

    updated = material_curator.run(state)

    assert any(asset.metadata.get("curation_method") == "material_memory_recall" for asset in updated.material_pack.assets)
    assert any(asset.kind == "semantic_clip" for asset in updated.material_pack.assets)
    recalled = next(asset for asset in updated.material_pack.assets if asset.metadata.get("curation_method") == "material_memory_recall")
    assert recalled.metadata["material_role"] in {"action_demo", "context_broll"}
    assert recalled.metadata["source_audio_policy"] in {"duck", "ambience_under"}
