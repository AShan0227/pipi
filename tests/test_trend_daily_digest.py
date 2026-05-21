from datetime import datetime, timezone

from agents import trend as trend_agent
from agents.trend import _apply_brief_relevance, _brief_relevance, _daily_digest_topic
from core.state import PipiState, SourceItem


def test_daily_digest_topic_uses_multiple_sources_not_single_github_repo():
    items = [
        SourceItem(
            source="github_trending",
            url="https://github.com/openyak/openyak",
            title="OpenYak local AI agent",
            summary="AI coding agent",
            published_at=datetime(2026, 5, 7, tzinfo=timezone.utc),
            metrics={"stars": 700},
        ),
        SourceItem(
            source="hackernews",
            url="https://news.ycombinator.com/item?id=48000000",
            title="AlphaEvolve Gemini-powered coding agent",
            summary="AI research",
            published_at=datetime(2026, 5, 7, tzinfo=timezone.utc),
            metrics={"score": 240, "comments": 90},
        ),
        SourceItem(
            source="rss",
            url="https://www.anthropic.com/research/example",
            title="Anthropic research update",
            summary="LLM monitorability",
            published_at=datetime(2026, 5, 7, tzinfo=timezone.utc),
        ),
        SourceItem(
            source="rss",
            url="https://deepmind.google/blog/example",
            title="Google DeepMind agent update",
            summary="Gemini AI agent",
            published_at=datetime(2026, 5, 7, tzinfo=timezone.utc),
        ),
    ]
    state = PipiState(user_brief="0507AI大事汇总", raw_items=items)

    digest = _daily_digest_topic(state)

    assert digest is not None
    assert digest.category == "daily_digest"
    assert len(digest.source_items) >= 3
    assert sum(1 for item in digest.source_items if item.source == "github_trending") <= 2


def test_daily_digest_brief_forces_digest_topic_over_single_item(monkeypatch):
    items = [
        SourceItem(
            source="arxiv",
            url="https://arxiv.org/abs/2605.06658",
            title="Relit-LiVE: Relight Video by Jointly Learning Environment Video",
            summary="AI video paper",
            published_at=datetime(2026, 5, 7, tzinfo=timezone.utc),
        ),
        SourceItem(
            source="hackernews",
            url="https://news.ycombinator.com/item?id=48000000",
            title="AlphaEvolve Gemini-powered coding agent",
            summary="AI research",
            published_at=datetime(2026, 5, 7, tzinfo=timezone.utc),
            metrics={"score": 240, "comments": 90},
        ),
        SourceItem(
            source="rss",
            url="https://www.anthropic.com/research/example",
            title="Anthropic research update",
            summary="LLM monitorability",
            published_at=datetime(2026, 5, 7, tzinfo=timezone.utc),
        ),
        SourceItem(
            source="rss",
            url="https://deepmind.google/blog/example",
            title="Google DeepMind agent update",
            summary="Gemini AI agent",
            published_at=datetime(2026, 5, 7, tzinfo=timezone.utc),
        ),
    ]

    def fake_call_llm_json(*args, **kwargs):
        return {
            "scores": [
                {
                    "item_id": items[0].item_id,
                    "score": {
                        "novelty": 1,
                        "impact": 1,
                        "controversy": 1,
                        "info_density": 1,
                        "fun_potential": 1,
                        "total": 0.99,
                    },
                    "why_now": "single paper scored high",
                    "angle": "single paper",
                    "category": "paper",
                }
            ]
        }, None

    monkeypatch.setattr(trend_agent, "call_llm_json", fake_call_llm_json)
    monkeypatch.setattr(trend_agent, "_filter_recent_dups", lambda candidates: candidates)
    monkeypatch.setattr(trend_agent, "render_brand_block", lambda brand: "")
    monkeypatch.setattr(trend_agent, "load_prompt", lambda name: "")

    state = PipiState(
        user_brief="0507AI大事汇总",
        raw_items=items,
        config={"selection": {"topics_per_run": 3}},
    )

    updated = trend_agent.run(state)

    assert updated.selected_topic is not None
    assert updated.selected_topic.category == "daily_digest"


def test_daily_digest_allows_youtube_channel_diversity_and_drops_ai_anime():
    items = [
        SourceItem(
            source="youtube",
            url="https://www.youtube.com/watch?v=gpt55",
            title="GPT 5.5 Arrives, DeepSeek V4 Drops, and the Compute War Intensifies",
            summary="OpenAI, DeepSeek and Nvidia AI infrastructure news",
            author="@AIExplained-Official",
            published_at=datetime(2026, 5, 13, tzinfo=timezone.utc),
        ),
        SourceItem(
            source="youtube",
            url="https://www.youtube.com/watch?v=anthropic",
            title="The Anthropic Situation is INSANE",
            summary="Anthropic Claude model and AI business pressure",
            author="@matthew_berman",
            published_at=datetime(2026, 5, 13, tzinfo=timezone.utc),
        ),
        SourceItem(
            source="youtube",
            url="https://www.youtube.com/watch?v=deepseek",
            title="DeepSeek V4 AI Beats Billion Dollar Systems",
            summary="DeepSeek V4 model release and AI benchmark result",
            author="@TwoMinutePapers",
            published_at=datetime(2026, 5, 13, tzinfo=timezone.utc),
        ),
        SourceItem(
            source="youtube",
            url="https://www.youtube.com/watch?v=anime",
            title="【AIアニメ】涅槃ビート 第1話「木魚が鳴った夜」",
            summary="music video",
            author="@AIcrawler",
            published_at=datetime(2026, 5, 13, tzinfo=timezone.utc),
        ),
    ]
    state = PipiState(user_brief="0513 AI大事汇总", raw_items=items)

    digest = _daily_digest_topic(state)

    assert digest is not None
    titles = [item.title for item in digest.source_items]
    assert len(titles) == 3
    assert all("涅槃" not in title for title in titles)


def test_brief_relevance_keeps_vertical_topic_from_drifting_to_rl_infra():
    video_item = SourceItem(
        source="rss",
        url="https://example.com/ai-video-creator-workflow",
        title="New AI video generation tool for creators",
        summary="Sora, Runway and creator editing workflow updates with copyright controls",
    )
    rl_item = SourceItem(
        source="github_trending",
        url="https://github.com/vllm-project/vllm",
        title="vLLM V1 serving and RL training infrastructure",
        summary="OpenRLHF, reward model serving and inference throughput",
    )
    brief = "AI 视频生成与创作者工具：视频模型、剪辑自动化、素材版权和创作者工作流"

    assert _brief_relevance(video_item, brief) > 0.6
    assert _brief_relevance(rl_item, brief) < 0.2
    assert _apply_brief_relevance(0.95, rl_item, brief) <= 0.38


def test_brief_relevance_keeps_medical_topic_from_drifting_to_generic_training():
    medical_item = SourceItem(
        source="rss",
        url="https://www.who.int/publications/ai-health-governance",
        title="WHO guidance on AI health governance",
        summary="Clinical safety, privacy, medical deployment and hospital regulation",
    )
    training_item = SourceItem(
        source="rss",
        url="https://deepmind.google/blog/decoupled-diloco/",
        title="Decoupled DiLoCo for resilient distributed AI training",
        summary="Low communication training for AI models across workers",
    )
    brief = "医疗 AI 与企业监管：AI 医疗产品、隐私合规、医院落地和可靠性风险"

    assert _brief_relevance(medical_item, brief) > 0.6
    assert _brief_relevance(training_item, brief) < 0.2
