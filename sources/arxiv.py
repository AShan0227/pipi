"""arXiv - 用官方 export API"""
from __future__ import annotations

from datetime import datetime
from xml.etree import ElementTree as ET

import httpx

from core.state import SourceItem
from sources.base import Source


class ArxivSource(Source):
    name = "arxiv"

    def fetch(self, **kwargs) -> list[SourceItem]:
        categories = self.config.get("categories", ["cs.AI", "cs.CL", "cs.LG"])
        max_per = self.config.get("max_per_day", 30)

        query = "+OR+".join(f"cat:{c}" for c in categories)
        url = (
            f"https://export.arxiv.org/api/query?search_query={query}"
            f"&start=0&max_results={max_per}&sortBy=submittedDate&sortOrder=descending"
        )
        with httpx.Client(timeout=30) as client:
            r = client.get(url)
            r.raise_for_status()
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        root = ET.fromstring(r.text)
        items: list[SourceItem] = []
        for entry in root.findall("atom:entry", ns):
            title = entry.findtext("atom:title", "", ns).strip()
            summary = entry.findtext("atom:summary", "", ns).strip()
            link = entry.findtext("atom:id", "", ns).strip()
            published = entry.findtext("atom:published", "", ns).strip()
            authors = [a.findtext("atom:name", "", ns) for a in entry.findall("atom:author", ns)]
            try:
                pub_dt = datetime.fromisoformat(published.replace("Z", "+00:00"))
            except Exception:
                pub_dt = None
            items.append(SourceItem(
                source=self.name,
                source_category="research",
                url=link,
                title=title,
                author=", ".join(authors[:3]),
                summary=summary[:1000],
                published_at=pub_dt,
            ))
        return items
