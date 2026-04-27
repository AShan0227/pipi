"""信息源适配器集合"""
from sources.base import Source
from sources.hackernews import HackerNewsSource
from sources.arxiv import ArxivSource
from sources.rss import RSSSource
from sources.github_trending import GitHubTrendingSource
from sources.youtube import YouTubeSource
from sources.reddit import RedditSource
from sources.twitter import TwitterSource
from sources.crunchbase import CrunchbaseSource
from sources.wechat import WeChatSource

REGISTRY: dict[str, type[Source]] = {
    "hackernews": HackerNewsSource,
    "arxiv": ArxivSource,
    "rss": RSSSource,
    "github_trending": GitHubTrendingSource,
    "youtube": YouTubeSource,
    "reddit": RedditSource,
    "twitter": TwitterSource,
    "crunchbase": CrunchbaseSource,
    "wechat": WeChatSource,
}

__all__ = ["Source", "REGISTRY"]
