"""信息源适配器集合.

Source adapters are loaded lazily so importing ``sources`` does not require
every optional crawler dependency (feedparser, yt-dlp, praw, etc.) to exist.
"""
from __future__ import annotations

from importlib import import_module
from typing import Any

from sources.base import Source


class LazySource:
    def __init__(self, module_name: str, class_name: str):
        self.module_name = module_name
        self.class_name = class_name

    def load(self) -> type[Source]:
        module = import_module(self.module_name)
        return getattr(module, self.class_name)

    def __call__(self, *args: Any, **kwargs: Any) -> Source:
        return self.load()(*args, **kwargs)


_SOURCES = {
    "HackerNewsSource": ("sources.hackernews", "HackerNewsSource"),
    "ArxivSource": ("sources.arxiv", "ArxivSource"),
    "RSSSource": ("sources.rss", "RSSSource"),
    "GitHubTrendingSource": ("sources.github_trending", "GitHubTrendingSource"),
    "YouTubeSource": ("sources.youtube", "YouTubeSource"),
    "RedditSource": ("sources.reddit", "RedditSource"),
    "TwitterSource": ("sources.twitter", "TwitterSource"),
    "CrunchbaseSource": ("sources.crunchbase", "CrunchbaseSource"),
    "WeChatSource": ("sources.wechat", "WeChatSource"),
}

REGISTRY: dict[str, LazySource] = {
    "hackernews": LazySource("sources.hackernews", "HackerNewsSource"),
    "arxiv": LazySource("sources.arxiv", "ArxivSource"),
    "rss": LazySource("sources.rss", "RSSSource"),
    "github_trending": LazySource("sources.github_trending", "GitHubTrendingSource"),
    "youtube": LazySource("sources.youtube", "YouTubeSource"),
    "reddit": LazySource("sources.reddit", "RedditSource"),
    "twitter": LazySource("sources.twitter", "TwitterSource"),
    "crunchbase": LazySource("sources.crunchbase", "CrunchbaseSource"),
    "wechat": LazySource("sources.wechat", "WeChatSource"),
}

__all__ = ["Source", "REGISTRY", "LazySource", *_SOURCES]


def __getattr__(name: str):
    if name in _SOURCES:
        module_name, class_name = _SOURCES[name]
        module = import_module(module_name)
        return getattr(module, class_name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
