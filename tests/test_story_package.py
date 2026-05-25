from pathlib import Path

from core.state import ClaimLineage, MaterialAsset, MaterialPack, PipiState, ResearchPack, Script, Segment, SourceItem, Topic
from core.story_package import build_story_package, save_story_package


def test_story_package_marks_covered_partial_and_backfill_needs(tmp_path):
    video = tmp_path / "clip.webm"
    video.write_bytes(b"video")
    topic = Topic(
        topic_id="topic_1",
        title="0507 AI 大事",
        angle="AI 从演示走向落地",
        category="daily_digest",
        keywords=["agent", "OpenAI", "workflow"],
    )
    setup = Segment(
        seg_id="seg_setup",
        order=1,
        purpose="setup",
        text="OpenAI 语音 AI 延迟下降，开始进入客服工作流",
        visual_style="broll",
        visual_hint="OpenAI voice AI customer workflow",
        material_ids=["mat_setup"],
        source_urls=["https://upload.wikimedia.org/demo.webm"],
        claim_lineage=ClaimLineage(
            segment_id="seg_setup",
            material_ids=["mat_setup"],
            source_urls=["https://upload.wikimedia.org/demo.webm"],
            support_level="ambient",
            coverage_score=0.88,
        ),
    )
    reveal = Segment(
        seg_id="seg_reveal",
        order=2,
        purpose="reveal",
        text="但第二条新闻没有任何可用画面",
        visual_style="screenshot",
        visual_hint="missing product screenshot",
    )
    data = Segment(
        seg_id="seg_data",
        order=3,
        purpose="data",
        text="这里要讲两个关键数字",
        visual_style="animation",
        material_ids=["research_pack.animation_data"],
        claim_lineage=ClaimLineage(
            segment_id="seg_data",
            material_ids=["research_pack.animation_data"],
            support_level="source",
            coverage_score=0.75,
        ),
    )
    state = PipiState(
        config={"data_dir": str(tmp_path / "data")},
        selected_topic=topic,
        script_plan={
            "core_conflict": "表面是几条新闻，真正是 AI 落地速度变了",
            "viewer_promise": "看完知道哪些是真信号",
            "storyline": ["hook", "setup", "reveal"],
        },
        research_pack=ResearchPack(
            topic_id="topic_1",
            animation_data=[{"chart": "bar", "title": "模型响应延迟", "data": {"低延迟": 1}}],
        ),
        material_pack=MaterialPack(
            topic_id="topic_1",
            assets=[
                MaterialAsset(
                    kind="semantic_clip",
                    provider="wikimedia:indexed:semantic",
                    source_url="https://upload.wikimedia.org/demo.webm",
                    title="OpenAI voice AI customer workflow",
                    local_path=str(video),
                    status="ready",
                    asset_id="mat_setup",
                    metadata={"segment_id": "seg_setup", "match_score": 0.88},
                )
            ],
        ),
        final_script=Script(
            topic_id="topic_1",
            title="0507 AI 大事",
            hook="今天看三件事",
            outro="下条继续",
            segments=[setup, reveal, data],
        ),
    )

    package = build_story_package(state)

    by_segment = {need["segment_id"]: need for need in package["visual_needs"]}
    assert by_segment["seg_setup"]["coverage_status"] == "covered"
    assert by_segment["seg_data"]["coverage_status"] == "missing"
    assert by_segment["seg_reveal"]["coverage_status"] == "missing"
    assert package["material_coverage"]["missing"] == 2
    request_by_segment = {row["segment_id"]: row for row in package["material_backfill_requests"]}
    assert request_by_segment["seg_reveal"]["source_urls"] == []
    assert request_by_segment["seg_data"]["segment_id"] == "seg_data"
    assert package["ai_video_placeholders"][0]["enabled"] is False

    state.story_package = package
    path = save_story_package(state)
    assert Path(path).exists()


def test_story_package_does_not_backfill_hook_graphic_only(tmp_path):
    state = PipiState(
        config={"data_dir": str(tmp_path / "data")},
        final_script=Script(
            topic_id="topic_1",
            title="AI 新闻",
            hook="今天有个反常识",
            outro="关注我",
            segments=[
                Segment(seg_id="seg_hook", order=1, purpose="hook", text="今天有个反常识"),
            ],
        ),
    )

    package = build_story_package(state)

    assert package["visual_needs"][0]["coverage_status"] == "covered_by_graphic"
    assert package["material_backfill_requests"] == []


def test_story_package_backfill_request_carries_relevant_source_urls(tmp_path):
    topic = Topic(
        topic_id="topic_1",
        title="AI voice latency",
        angle="实时语音进入客服",
        category="product",
        source_items=[
            SourceItem(
                source="blog",
                url="https://example.com/voice-ai",
                title="OpenAI voice AI latency",
                summary="Voice AI latency for customer workflow",
            )
        ],
    )
    state = PipiState(
        config={"data_dir": str(tmp_path / "data")},
        selected_topic=topic,
        script_plan={
            "source_map": [
                {
                    "fact_id": "fact_1",
                    "text": "Voice AI latency for customer workflow",
                    "url": "https://example.com/voice-ai",
                }
            ]
        },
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

    package = build_story_package(state)
    request = package["material_backfill_requests"][0]

    assert request["source_urls"][0]["url"] == "https://example.com/voice-ai"


def test_story_package_segment_query_does_not_inherit_global_topic_keywords(tmp_path):
    state = PipiState(
        config={"data_dir": str(tmp_path / "data")},
        selected_topic=Topic(
            topic_id="topic_1",
            title="0507 AI 大事",
            angle="当天几条论文和产品新闻",
            category="daily_digest",
            keywords=["ActCam", "camera control", "video generation"],
        ),
        final_script=Script(
            topic_id="topic_1",
            title="0507 AI 大事",
            hook="今天 AI 圈有三件事值得看",
            outro="下条继续",
            segments=[
                Segment(
                    seg_id="seg_paper",
                    order=1,
                    purpose="setup",
                    text="这篇论文分析了89000次对比、116种语言、52个模型。",
                    visual_style="screenshot",
                    visual_hint="LLM leaderboard misleading analysis paper page",
                )
            ],
        ),
    )

    package = build_story_package(state)
    query = package["visual_needs"][0]["query"]

    assert "ActCam" not in query
    assert "LLM leaderboard" in query


def test_story_package_builds_scene_material_plan_with_search_terms_and_duration_policy(tmp_path):
    state = PipiState(
        config={"data_dir": str(tmp_path / "data")},
        selected_topic=Topic(
            topic_id="topic_1",
            title="0509 AI 大事",
            angle="AI 公司分化",
            category="daily_digest",
            keywords=["Anthropic", "Meta"],
        ),
        final_script=Script(
            topic_id="topic_1",
            title="AI 行业大分化",
            hook="同一行业",
            outro="下条继续",
            segments=[
                Segment(
                    seg_id="seg_anthropic",
                    order=1,
                    purpose="setup",
                    text="先说数字。Anthropic去年营收涨了10倍。",
                    visual_style="screenshot",
                    visual_hint="Anthropic Claude revenue growth chart",
                )
            ],
        ),
    )

    package = build_story_package(state)
    plan = package["scene_material_plan"][0]

    assert plan["segment_id"] == "seg_anthropic"
    assert plan["primary_asset_kind"] == "web_screenshot"
    assert plan["real_material_required"] is True
    assert any("Anthropic" in query for query in plan["search_terms"])
    assert plan["duration_policy"]["align_to"] == "voice_segment"
    assert plan["caption_policy"]["visual_text_policy"] == "no_full_narration"
    assert package["material_backfill_requests"][0]["scene_id"] == plan["scene_id"]


def test_story_package_keeps_unbound_claim_as_backfill_gap_even_with_visual_match(tmp_path):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    segment = Segment(
        seg_id="seg_claim",
        order=1,
        purpose="evidence",
        text="Google 把 Gemini Flash 推到台前",
        visual_style="broll",
        visual_hint="Google Gemini Flash product demo",
        claim_lineage=ClaimLineage(
            segment_id="seg_claim",
            support_level="unsupported",
            notes="not rebound yet",
        ),
    )
    state = PipiState(
        config={"data_dir": str(tmp_path / "data")},
        material_pack=MaterialPack(
            topic_id="topic_1",
            assets=[
                MaterialAsset(
                    kind="semantic_clip",
                    provider="yt-dlp:semantic",
                    source_url="https://example.com/gemini",
                    title="Google Gemini Flash product demo",
                    local_path=str(video),
                    status="ready",
                    metadata={"segment_id": "seg_claim", "match_score": 0.9},
                )
            ],
        ),
        final_script=Script(
            topic_id="topic_1",
            title="AI 大事",
            hook="hook",
            outro="outro",
            segments=[segment],
        ),
    )

    package = build_story_package(state)
    need = package["visual_needs"][0]

    assert need["matched_assets"]
    assert need["coverage_status"] == "partial"
    assert need["claim_lineage"]["supported"] is False
    assert package["material_backfill_requests"][0]["segment_id"] == "seg_claim"
