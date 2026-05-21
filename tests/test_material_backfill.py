from pathlib import Path

from agents import material_backfill
from core.state import MaterialAsset, MaterialPack, PipiState, Script, Segment, SourceItem, Topic
from core.story_package import build_story_package


def test_material_backfill_collects_missing_segment_assets_and_refreshes_package(tmp_path, monkeypatch):
    topic = Topic(
        topic_id="topic_1",
        title="AI voice latency",
        angle="实时语音进入客服",
        category="product",
        source_items=[
            SourceItem(
                source="blog",
                url="https://deepmind.google/discover/blog/voice-ai",
                title="OpenAI voice AI latency",
                summary="Voice AI latency customer workflow",
            )
        ],
    )
    state = PipiState(
        config={
            "data_dir": str(tmp_path / "data"),
            "material_backfill": {
                "enabled": True,
                "fetch_articles": True,
                "prefetch_screenshots": True,
                "open_media": True,
                "video_query_search": True,
                "download_open_videos": False,
                "max_requests": 1,
                "max_open_queries_per_request": 1,
            },
            "material_indexer": {"enabled": True},
            "material_curator": {"enabled": True},
        },
        selected_topic=topic,
        script_plan={
            "core_conflict": "语音 AI 从演示进入客服",
            "source_map": [
                {
                    "fact_id": "fact_1",
                    "text": "Voice AI latency customer workflow",
                        "url": "https://deepmind.google/discover/blog/voice-ai",
                }
            ],
        },
        material_pack=MaterialPack(topic_id="topic_1", assets=[]),
        final_script=Script(
            topic_id="topic_1",
            title="AI voice latency",
            hook="语音 AI 变快了",
            outro="下条继续",
            segments=[
                Segment(
                    seg_id="seg_reveal",
                    order=1,
                    purpose="reveal",
                    text="OpenAI voice AI latency 开始影响客服工作流",
                    visual_style="screenshot",
                    visual_hint="OpenAI voice AI latency customer workflow",
                )
            ],
        ),
    )
    state.story_package = build_story_package(state)
    screenshot = tmp_path / "voice.png"
    screenshot.write_bytes(b"png" * 3000)

    monkeypatch.setattr(
        material_backfill,
        "_fetch_article_asset",
        lambda url, purpose, out_dir: MaterialAsset(
            kind="article",
            provider="fake",
            source_url=url,
            title="Article",
            purpose=purpose,
            status="ready",
            local_path=str(tmp_path / "article.md"),
        ),
    )
    monkeypatch.setattr(
        material_backfill,
        "_warm_screenshot_asset",
        lambda url, purpose, state: MaterialAsset(
            kind="web_screenshot",
            provider="fake",
            source_url=url,
            title="Screenshot",
            purpose=purpose,
            status="ready",
            local_path=str(screenshot),
        ),
    )
    monkeypatch.setattr(
        material_backfill,
        "_open_media_assets",
        lambda query, count: [
            MaterialAsset(
                kind="open_image",
                provider="fake",
                source_url="https://example.com/open-image.jpg",
                title=query,
                purpose="open",
                status="candidate",
            )
        ],
    )
    monkeypatch.setattr(
        material_backfill,
        "_video_query_asset",
        lambda query, purpose, timeout, max_results: MaterialAsset(
            kind="video_query",
            provider="fake",
            source_url="https://youtube.com/results",
            title=query,
            purpose=purpose,
            status="ready",
        ),
    )

    updated = material_backfill.run(state)

    assert updated.material_pack is not None
    kinds = {asset.kind for asset in updated.material_pack.assets}
    assert {"article", "web_screenshot", "open_image", "video_query"} <= kinds
    assert updated.story_package["material_coverage"]["missing"] == 0
    assert updated.story_package["material_backfill_runs"][0]["assets_added"] == 4
    assert (Path(state.config["data_dir"]) / "runs" / updated.run_id / "story_package.json").exists()


def test_material_backfill_skips_when_no_requests(tmp_path):
    state = PipiState(
        config={"data_dir": str(tmp_path / "data"), "material_backfill": {"enabled": True}},
        final_script=Script(
            topic_id="topic_1",
            title="AI",
            hook="钩子",
            outro="结束",
            segments=[Segment(seg_id="seg_hook", order=1, purpose="hook", text="钩子")],
        ),
    )
    state.story_package = build_story_package(state)

    updated = material_backfill.run(state)

    assert updated.decisions[-1].decision_type == "backfill_skip"


def test_material_backfill_query_rows_strip_visual_directives():
    rows = material_backfill._query_rows(
        {
            "search_queries": [
                "438 论文标题放大 旁边出现一个文档被撕裂的动画 一篇论文揭示 在委托任务时会主动篡改合同条款",
                "仪表盘 0 87 然后出现 警告和 4",
                "AI",
                "artificial intelligence",
                "OncoAgent oncology clinical decision paper",
            ]
        }
    )

    assert any(row.startswith("OncoAgent oncology clinical decision paper") for row in rows)
    assert "AI" not in rows
    assert "artificial intelligence" not in rows
    joined = " ".join(rows)
    assert "旁边出现" not in joined
    assert "动画" not in joined
    assert "仪表盘" not in joined
    assert "警告" not in joined


def test_material_backfill_materializes_video_query_candidates(tmp_path, monkeypatch):
    state = PipiState(
        config={"data_dir": str(tmp_path / "data")},
        selected_topic=Topic(topic_id="topic_1", title="AI daily", angle="angle", category="daily"),
        material_pack=MaterialPack(topic_id="topic_1", assets=[]),
    )
    request = {
        "reason": "缺少公开视频素材",
        "search_queries": ["OpenAI agent demo keynote"],
        "preferred_asset_kinds": ["open_video", "semantic_clip"],
    }
    video_query = MaterialAsset(
        kind="video_query",
        provider="yt-dlp:backfill-prechecked",
        source_url="https://www.youtube.com/results?search_query=OpenAI",
        title="OpenAI agent demo keynote",
        status="candidate",
        metadata={
            "query": "OpenAI agent demo keynote",
            "candidates": [{"title": "OpenAI agent demo keynote", "url": "https://www.youtube.com/watch?v=abc"}],
            "ready_material": False,
        },
    )
    ready_video = MaterialAsset(
        kind="open_video",
        provider="yt-dlp:query-candidate",
        source_url="https://www.youtube.com/watch?v=abc",
        title="OpenAI agent demo keynote",
        status="ready",
        local_path=str(tmp_path / "videos" / "candidate.mp4"),
        metadata={"ready_material": True},
    )

    monkeypatch.setattr(
        material_backfill,
        "_video_query_asset_with_runtime",
        lambda *args, **kwargs: video_query,
    )
    monkeypatch.setattr(
        material_backfill,
        "_materialize_video_query_assets",
        lambda assets, videos_dir, **kwargs: [ready_video],
    )

    assets = material_backfill._collect_for_request(
        state,
        request,
        articles_dir=tmp_path / "articles",
        videos_dir=tmp_path / "videos",
        cfg={
            "fetch_articles": False,
            "prefetch_screenshots": False,
            "open_media": False,
            "video_query_search": True,
            "download_video_query_candidates": True,
            "max_video_queries_per_request": 1,
            "max_video_query_downloads": 1,
        },
        download_budget={"used": 0},
    )

    assert [asset.kind for asset in assets] == ["video_query", "open_video"]
    assert assets[0].metadata["ready_material"] is False
    assert assets[1].status == "ready"
    assert assets[1].metadata["ready_material"] is True


def test_material_backfill_emergency_runs_when_material_gate_fails(tmp_path, monkeypatch):
    topic = Topic(
        topic_id="topic_gate",
        title="AI coding benchmark",
        angle="新基准影响开发者",
        category="benchmark",
        source_items=[
            SourceItem(
                source="blog",
                url="https://openai.com/news/benchmark",
                title="AI coding benchmark results",
                summary="benchmark",
            )
        ],
    )
    state = PipiState(
        config={
            "data_dir": str(tmp_path / "data"),
            "material_gate": {"enabled": True, "min_ready_assets": 1, "min_ready_sources": 1, "backfill_on_fail": True},
            "material_backfill": {
                "enabled": True,
                "fetch_articles": False,
                "prefetch_screenshots": True,
                "open_media": False,
                "video_query_search": False,
                "max_gate_requests": 1,
                "max_requests": 1,
            },
            "material_indexer": {"enabled": False},
            "material_curator": {"enabled": False},
        },
        selected_topic=topic,
        material_pack=MaterialPack(topic_id="topic_gate", assets=[]),
        final_script=Script(
            topic_id="topic_gate",
            title="AI coding benchmark",
            hook="新基准来了",
            outro="结束",
            segments=[
                Segment(
                    seg_id="seg_1",
                    order=1,
                    purpose="evidence",
                    text="AI coding benchmark results",
                    visual_style="screenshot",
                    visual_hint="AI coding benchmark source page",
                )
            ],
        ),
    )
    state.story_package = build_story_package(state)
    state.story_package["material_backfill_requests"] = []
    screenshot = tmp_path / "benchmark.png"
    screenshot.write_bytes(b"png" * 3000)
    monkeypatch.setattr(
        material_backfill,
        "_warm_screenshot_asset",
        lambda url, purpose, state: MaterialAsset(
            kind="web_screenshot",
            provider="fake",
            source_url=url,
            title="Benchmark Screenshot",
            purpose=purpose,
            status="ready",
            local_path=str(screenshot),
        ),
    )

    updated = material_backfill.run(state)

    assert updated.material_pack is not None
    assert any(asset.kind == "web_screenshot" and asset.status == "ready" for asset in updated.material_pack.assets)
    decision = updated.decisions[-1]
    assert decision.decision_type == "backfill_material"
    assert decision.chosen["emergency_requests"] == 1
    assert decision.chosen["material_gate_after"]["ok"] is True


def test_gate_backfill_uses_scene_material_plan_queries(tmp_path):
    state = PipiState(
        config={
            "data_dir": str(tmp_path / "data"),
            "material_gate": {"enabled": True, "min_ready_assets": 2, "min_ready_sources": 1, "backfill_on_fail": True},
        },
        selected_topic=Topic(topic_id="topic_1", title="AI daily", angle="angle", category="daily"),
        story_package={
            "scene_material_plan": [
                {
                    "segment_id": "seg_real",
                    "real_material_required": True,
                        "search_terms": ["OncoAgent oncology clinical decision paper"],
                        "source_targets": [
                            {
                            "url": "https://huggingface.co/blog/oncoagent-paper",
                            "purpose": "OncoAgent source",
                            "title": "OncoAgent paper",
                        }
                    ],
                },
                {
                    "segment_id": "seg_hook",
                    "real_material_required": False,
                    "search_terms": ["generic hook should not trigger"],
                },
            ]
        },
    )

    requests = material_backfill._gate_backfill_requests(state)

    assert requests
    assert any(query.startswith("OncoAgent oncology clinical decision paper") for query in requests[0]["search_queries"])
    assert all("generic hook" not in query for query in requests[0]["search_queries"])
    assert requests[0]["source_urls"][0]["url"] == "https://huggingface.co/blog/oncoagent-paper"
