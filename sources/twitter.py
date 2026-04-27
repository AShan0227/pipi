"""Twitter / X - 用 twscrape，需要先 add account 登录 cookie

    twscrape add_accounts accounts.txt user:pass:email:emailpw
    twscrape login_accounts

参考: https://github.com/vladkens/twscrape
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path

import yaml

from core.state import SourceItem
from sources.base import Source


class TwitterSource(Source):
    name = "twitter"

    def fetch(self, **kwargs) -> list[SourceItem]:
        if not self.config.get("enabled", False):
            return []
        try:
            from twscrape import API
        except ImportError:
            return []

        handles_file = self.config.get("handles_file", "./config/x_handles.yaml")
        handles_path = Path(handles_file)
        if not handles_path.exists():
            return []
        groups = yaml.safe_load(handles_path.read_text(encoding="utf-8")).get("groups", {})

        items_per_handle = kwargs.get("limit_per_handle", 5)
        items = asyncio.run(self._fetch_async(groups, items_per_handle))
        return items

    async def _fetch_async(self, groups: dict, items_per_handle: int) -> list[SourceItem]:
        from twscrape import API
        api = API()  # 默认 ./accounts.db

        items: list[SourceItem] = []
        for group_name, group_cfg in groups.items():
            handles = group_cfg.get("handles", [])
            weight = group_cfg.get("weight", 0.5)
            for handle in handles:
                try:
                    user = await api.user_by_login(handle)
                    if user is None:
                        continue
                    count = 0
                    async for tweet in api.user_tweets(user.id, limit=items_per_handle * 2):
                        if count >= items_per_handle:
                            break
                        if getattr(tweet, "retweetedTweet", None):
                            continue
                        items.append(SourceItem(
                            source=self.name,
                            source_category=f"twitter/{group_name}",
                            url=f"https://x.com/{handle}/status/{tweet.id}",
                            title=tweet.rawContent[:200],
                            author=handle,
                            summary=tweet.rawContent,
                            published_at=tweet.date.replace(tzinfo=timezone.utc) if tweet.date else None,
                            media_urls=[m.url for m in (tweet.media or []) if m],
                            metrics={
                                "likes": tweet.likeCount,
                                "retweets": tweet.retweetCount,
                                "replies": tweet.replyCount,
                                "views": getattr(tweet, "viewCount", 0),
                                "weight": weight,
                            },
                        ))
                        count += 1
                except Exception:
                    continue
        return items
