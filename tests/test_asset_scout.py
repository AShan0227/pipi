from __future__ import annotations

import json
from pathlib import Path

from agents import asset_scout
from core.state import MaterialPack, PipiState, ResearchPack, SourceItem, Topic, TopicScore


def _state(tmp_path: Path, *, shadow: bool = True) -> PipiState:
    item = SourceItem(
        source="official",
        url="https://github.com/deepseek-ai",
        title="DeepSeek GitHub organization",
        summary="DeepSeek open-source repos compared with Claude Code and OpenAI platform.",
    )
    topic = Topic(
        title="DeepSeek、Claude Code、OpenAI 工具对比",
        angle="同样是 AI 编程工具，真正差距在上下文、缓存和本地部署。",
        category="ai_tools",
        source_items=[item],
        score=TopicScore(total=0.8),
        keywords=["DeepSeek", "Claude Code", "OpenAI"],
    )
    return PipiState(
        run_id="run_asset_scout_test",
        config={
            "data_dir": str(tmp_path / "data"),
            "cache_dir": str(tmp_path / "cache"),
            "asset_scout": {
                "enabled": True,
                "shadow_mode": shadow,
                "write_report": True,
                "max_entities": 6,
                "providers": ["reference_label", "official", "simple_icons"],
                "append_safe_reference_assets": True,
            },
        },
        user_brief="做 DeepSeek、Claude Code、OpenAI 的前沿部式图标动效。",
        selected_topic=topic,
        research_pack=ResearchPack(
            topic_id=topic.topic_id,
            facts=["DeepSeek has public GitHub repositories.", "Claude Code is an agentic coding tool."],
            screenshot_targets=[
                {"url": "https://platform.openai.com/", "purpose": "OpenAI platform evidence"},
            ],
        ),
        material_pack=MaterialPack(topic_id=topic.topic_id),
    )


def test_asset_scout_shadow_writes_manifest_without_mutating_material_pack(tmp_path: Path):
    state = _state(tmp_path, shadow=True)

    state = asset_scout.run(state)

    report = tmp_path / "data" / "runs" / state.run_id / "brand_asset_manifest.json"
    manifest = json.loads(report.read_text(encoding="utf-8"))
    names = {entity["name"] for entity in manifest["entities"]}

    assert {"DeepSeek", "Claude Code", "OpenAI"}.issubset(names)
    assert manifest["mode"] == "shadow"
    assert manifest["summary"]["publish_ready_assets"] >= 3
    assert manifest["publish_gate"]["blocked"]
    assert state.material_pack is not None
    assert state.material_pack.assets == []
    assert any(dec.agent == "asset_scout" and dec.decision_type == "brand_asset_shadow_manifest" for dec in state.decisions)


def test_asset_scout_active_mode_only_appends_safe_reference_labels(tmp_path: Path):
    state = _state(tmp_path, shadow=False)

    state = asset_scout.run(state)

    assert state.material_pack is not None
    assert state.material_pack.assets
    assert {asset.kind for asset in state.material_pack.assets} == {"brand_label"}
    assert all(asset.metadata["copyright_strategy"] == "reference_label_only" for asset in state.material_pack.assets)
    assert all(asset.status == "ready" for asset in state.material_pack.assets)
    assert all(asset.local_path and Path(asset.local_path).exists() for asset in state.material_pack.assets)
    assert all(asset.mime_type == "image/svg+xml" for asset in state.material_pack.assets)
