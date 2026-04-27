"""GitHub Trending - 通过非官方 API"""
from __future__ import annotations

import os
from datetime import datetime, timezone

import httpx

from core.state import SourceItem
from sources.base import Source


class GitHubTrendingSource(Source):
    name = "github_trending"

    def fetch(self, **kwargs) -> list[SourceItem]:
        languages = self.config.get("languages", [""])
        items: list[SourceItem] = []

        # 用 GitHub Search API 找最近一周高 star 的 AI 仓库
        token = os.getenv("GITHUB_TOKEN")
        headers = {"Accept": "application/vnd.github+json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"

        keywords_or = "AI OR LLM OR agent OR transformer OR diffusion OR multimodal"
        with httpx.Client(timeout=30) as client:
            for lang in languages:
                q_parts = [keywords_or, "stars:>200", "pushed:>2026-04-01"]
                if lang:
                    q_parts.append(f"language:{lang}")
                q = " ".join(q_parts)
                r = client.get(
                    "https://api.github.com/search/repositories",
                    params={"q": q, "sort": "updated", "order": "desc", "per_page": 15},
                    headers=headers,
                )
                if r.status_code != 200:
                    continue
                data = r.json()
                for repo in data.get("items", []):
                    desc = repo.get("description") or ""
                    items.append(SourceItem(
                        source=self.name,
                        source_category="community",
                        url=repo.get("html_url", ""),
                        title=f"{repo.get('full_name', '')}: {desc[:160]}",
                        author=(repo.get("owner") or {}).get("login"),
                        summary=desc,
                        published_at=datetime.fromisoformat(
                            (repo.get("created_at") or "1970-01-01T00:00:00Z").replace("Z", "+00:00")
                        ),
                        metrics={
                            "stars": repo.get("stargazers_count", 0),
                            "forks": repo.get("forks_count", 0),
                            "language": repo.get("language"),
                            "updated_at": repo.get("updated_at"),
                        },
                    ))
        return items
