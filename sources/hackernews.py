"""Hacker News - 用 hnrss + 官方 API"""
from __future__ import annotations

from datetime import datetime, timezone

import httpx

from core.state import SourceItem
from sources.base import Source


class HackerNewsSource(Source):
    name = "hackernews"

    def fetch(self, **kwargs) -> list[SourceItem]:
        threshold = self.config.get("score_threshold", 100)
        limit = int(kwargs.get("limit") or self.config.get("max_per_day") or 30)
        scan_limit = int(self.config.get("scan_limit", max(limit * 4, 40)))

        with httpx.Client(timeout=30) as client:
            # top stories ids
            ids = client.get(
                "https://hacker-news.firebaseio.com/v0/topstories.json"
            ).json()[:scan_limit]
            items: list[SourceItem] = []
            for hid in ids:
                if len(items) >= limit:
                    break
                try:
                    s = client.get(
                        f"https://hacker-news.firebaseio.com/v0/item/{hid}.json"
                    ).json()
                except Exception:
                    continue
                if not s or s.get("type") != "story":
                    continue
                if s.get("score", 0) < threshold:
                    continue
                title = s.get("title", "")
                # AI 关键词过滤
                keywords = ["AI", "LLM", "GPT", "Claude", "Gemini", "agent",
                            "model", "neural", "ML ", "machine learning",
                            "OpenAI", "Anthropic", "DeepMind", "diffusion"]
                if not any(k.lower() in title.lower() for k in keywords):
                    continue
                items.append(SourceItem(
                    source=self.name,
                    source_category="aggregator",
                    url=s.get("url") or f"https://news.ycombinator.com/item?id={hid}",
                    title=title,
                    author=s.get("by"),
                    summary=s.get("text"),
                    published_at=datetime.fromtimestamp(s.get("time", 0), tz=timezone.utc),
                    metrics={
                        "score": s.get("score", 0),
                        "comments": s.get("descendants", 0),
                    },
                    raw=s,
                ))
        return items
