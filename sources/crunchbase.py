"""Crunchbase 投融资数据 - 需 API key 或第三方爬虫

简化实现：用 RSS 风格的免费源，没有就降级到 GitHub 高 star 增速作为代理信号
"""
from __future__ import annotations

import os

import httpx

from core.state import SourceItem
from sources.base import Source
from sources.feed_utils import parse_feed_url


class CrunchbaseSource(Source):
    name = "crunchbase"

    def fetch(self, **kwargs) -> list[SourceItem]:
        api_key = os.getenv("CRUNCHBASE_API_KEY")
        if not api_key:
            return self._fallback()

        # Crunchbase 官方 API 占位
        return self._fallback()

    def _fallback(self) -> list[SourceItem]:
        """退而求其次 - 抓 TechCrunch 的 funding tag RSS"""
        items: list[SourceItem] = []
        try:
            feed = parse_feed_url(
                "https://techcrunch.com/category/venture/feed/",
                timeout_seconds=float(self.config.get("timeout_seconds", 12)),
            )
            for e in feed.entries[:20]:
                # 仅 AI 相关
                title = e.get("title", "")
                summary = e.get("summary", "")
                if not any(k.lower() in (title + summary).lower()
                           for k in ["AI", "artificial intelligence", "machine learning", "LLM"]):
                    continue
                items.append(SourceItem(
                    source=self.name,
                    source_category="funding",
                    url=e.get("link", ""),
                    title=title[:300],
                    summary=summary[:1500],
                    author=e.get("author"),
                ))
        except Exception:
            pass
        return items
