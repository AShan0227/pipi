from datetime import datetime, timezone

from agents import trend as trend_agent
from agents.trend import _daily_digest_topic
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
