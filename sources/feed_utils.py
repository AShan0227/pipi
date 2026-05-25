"""Small helpers for fetching RSS/Atom feeds with explicit timeouts."""
from __future__ import annotations

import feedparser
import httpx


DEFAULT_FEED_TIMEOUT_SECONDS = 12.0
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Pipi/1.0 Safari/537.36"
)


def parse_feed_url(url: str, *, timeout_seconds: float = DEFAULT_FEED_TIMEOUT_SECONDS):
    """Fetch a feed with httpx timeout before parsing it.

    feedparser can fetch URLs itself, but those requests do not consistently
    honor a short socket timeout. PIPI's scout should skip a bad feed rather
    than stall a full production run.
    """
    timeout = httpx.Timeout(timeout_seconds, connect=min(5.0, timeout_seconds))
    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        response = client.get(url, headers={"User-Agent": DEFAULT_USER_AGENT})
        response.raise_for_status()
    return feedparser.parse(response.content)
