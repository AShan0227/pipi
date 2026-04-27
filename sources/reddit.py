"""Reddit - praw"""
from __future__ import annotations

import os
from datetime import datetime, timezone

from core.state import SourceItem
from sources.base import Source


class RedditSource(Source):
    name = "reddit"

    def fetch(self, **kwargs) -> list[SourceItem]:
        try:
            import praw
        except ImportError:
            return []

        cid = os.getenv("REDDIT_CLIENT_ID")
        cs = os.getenv("REDDIT_CLIENT_SECRET")
        ua = os.getenv("REDDIT_USER_AGENT", "pipi/0.1")
        if not (cid and cs):
            return []

        reddit = praw.Reddit(client_id=cid, client_secret=cs, user_agent=ua)
        subs = self.config.get("subreddits", ["MachineLearning", "singularity", "OpenAI"])
        limit = kwargs.get("limit_per_sub", 10)
        items: list[SourceItem] = []
        for sub_name in subs:
            try:
                sub = reddit.subreddit(sub_name)
                for post in sub.hot(limit=limit):
                    if post.stickied or post.score < 50:
                        continue
                    items.append(SourceItem(
                        source=self.name,
                        source_category=f"reddit/{sub_name}",
                        url=f"https://reddit.com{post.permalink}",
                        title=post.title,
                        author=str(post.author) if post.author else None,
                        summary=(post.selftext or "")[:1500],
                        media_urls=[post.url] if post.url and not post.is_self else [],
                        published_at=datetime.fromtimestamp(post.created_utc, tz=timezone.utc),
                        metrics={
                            "score": post.score,
                            "num_comments": post.num_comments,
                            "upvote_ratio": post.upvote_ratio,
                        },
                    ))
            except Exception:
                continue
        return items
