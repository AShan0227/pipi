"""通用 RSS - feedparser"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import yaml

from core.state import SourceItem
from sources.base import Source
from sources.feed_utils import parse_feed_url


class RSSSource(Source):
    name = "rss"

    def fetch(self, **kwargs) -> list[SourceItem]:
        feeds_file = self.config.get("feeds_file", "./config/rss_feeds.yaml")
        feeds_file = Path(feeds_file)
        if not feeds_file.exists():
            return []
        feeds = yaml.safe_load(feeds_file.read_text(encoding="utf-8")).get("feeds", [])

        max_per_feed = kwargs.get("max_per_feed", 5)
        items: list[SourceItem] = []
        for feed_cfg in feeds:
            try:
                feed = parse_feed_url(feed_cfg["url"], timeout_seconds=float(self.config.get("timeout_seconds", 12)))
            except Exception:
                continue
            for e in feed.entries[:max_per_feed]:
                pub_dt = None
                if hasattr(e, "published_parsed") and e.published_parsed:
                    try:
                        pub_dt = datetime(*e.published_parsed[:6])
                    except Exception:
                        pass
                items.append(SourceItem(
                    source=self.name,
                    source_category=feed_cfg.get("category", ""),
                    url=e.get("link", ""),
                    title=e.get("title", "")[:300],
                    author=e.get("author"),
                    summary=(e.get("summary") or e.get("description", ""))[:1500],
                    published_at=pub_dt,
                    raw={"feed_name": feed_cfg.get("name"), "weight": feed_cfg.get("weight", 0.5)},
                ))
        return items
