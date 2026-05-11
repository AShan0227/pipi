from datetime import date, datetime, timezone

from core.news_filters import (
    filter_and_rank_source_items,
    is_suspicious_url,
    parse_target_date,
)
from core.state import SourceItem


def test_parse_target_date_from_compact_and_relative_briefs():
    today = date(2026, 5, 8)

    assert parse_target_date("0507AI大事", today=today) == date(2026, 5, 7)
    assert parse_target_date("5.07 当天 AI 新闻", today=today) == date(2026, 5, 7)
    assert parse_target_date("昨天AI大事", today=today) == date(2026, 5, 7)
    assert parse_target_date("2026-05-07 AI news", today=today) == date(2026, 5, 7)


def test_filter_and_rank_drops_old_hn_fake_and_non_ai():
    items = [
        SourceItem(
            source="hackernews",
            url="https://news.ycombinator.com/item?id=12345678",
            title="Old unrelated HN",
            summary="AI",
            published_at=datetime(2016, 8, 23, tzinfo=timezone.utc),
        ),
        SourceItem(
            source="hackernews",
            url="https://news.ycombinator.com/item?id=48000000",
            title="AlphaEvolve Gemini-powered coding agent",
            summary="Google DeepMind AI research",
            published_at=datetime(2026, 5, 7, 16, 0, tzinfo=timezone.utc),
            metrics={"score": 200, "comments": 80},
        ),
        SourceItem(
            source="rss",
            url="https://example.org/cooking",
            title="Best pasta sauce",
            summary="not technology",
            published_at=datetime(2026, 5, 7, tzinfo=timezone.utc),
        ),
        SourceItem(
            source="rss",
            url="https://openai.com/news/example",
            title="OpenAI agent update",
            summary="AI agent release",
            published_at=datetime(2026, 5, 6, tzinfo=timezone.utc),
        ),
    ]

    kept, stats = filter_and_rank_source_items(items, user_brief="0507AI大事")

    assert len(kept) == 1
    assert kept[0].title.startswith("AlphaEvolve")
    assert stats["dropped_suspicious_url"] == 1
    assert stats["dropped_non_ai"] == 1
    assert stats["dropped_outside_date"] == 1
    assert is_suspicious_url("https://news.ycombinator.com/item?id=12345678")
