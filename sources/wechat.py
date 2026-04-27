"""微信公众号 - 通过 RSSHub 实例

需要部署 RSSHub: https://docs.rsshub.app/
设置 RSSHUB_BASE 环境变量
"""
from __future__ import annotations

import os

import feedparser

from core.state import SourceItem
from sources.base import Source


class WeChatSource(Source):
    name = "wechat"

    def fetch(self, **kwargs) -> list[SourceItem]:
        if not self.config.get("enabled", False):
            return []
        rsshub = os.getenv("RSSHUB_BASE", "https://rsshub.app")
        accounts = self.config.get("accounts", [])
        items: list[SourceItem] = []
        for biz in accounts:
            try:
                feed = feedparser.parse(f"{rsshub}/wechat/mp/profile/{biz}")
                for e in feed.entries[:5]:
                    items.append(SourceItem(
                        source=self.name,
                        source_category="wechat",
                        url=e.get("link", ""),
                        title=e.get("title", "")[:300],
                        author=biz,
                        summary=(e.get("summary") or "")[:1500],
                    ))
            except Exception:
                continue
        return items
