"""YouTube - 用 yt-dlp 抓 channel 最新视频元数据"""
from __future__ import annotations

import json
import subprocess
from datetime import datetime
from pathlib import Path

import yaml

from core.state import SourceItem
from sources.base import Source


class YouTubeSource(Source):
    name = "youtube"

    def fetch(self, **kwargs) -> list[SourceItem]:
        ch_file = self.config.get("channels_file", "./config/youtube_channels.yaml")
        ch_path = Path(ch_file)
        if not ch_path.exists():
            return []
        channels = yaml.safe_load(ch_path.read_text(encoding="utf-8")).get("channels", [])

        max_per_channel = kwargs.get("max_per_channel", 5)
        items: list[SourceItem] = []

        for ch in channels:
            handle = ch["handle"]
            url = f"https://www.youtube.com/{handle}/videos"
            try:
                r = subprocess.run(
                    ["yt-dlp", "--dump-json", "--flat-playlist",
                     "--playlist-end", str(max_per_channel), url],
                    capture_output=True, text=True, timeout=60,
                )
                if r.returncode != 0:
                    continue
                for line in r.stdout.strip().split("\n"):
                    if not line:
                        continue
                    try:
                        v = json.loads(line)
                    except Exception:
                        continue
                    pub_dt = None
                    if v.get("upload_date"):
                        try:
                            pub_dt = datetime.strptime(v["upload_date"], "%Y%m%d")
                        except Exception:
                            pass
                    items.append(SourceItem(
                        source=self.name,
                        source_category="video",
                        url=v.get("url") or f"https://youtube.com/watch?v={v.get('id')}",
                        title=v.get("title", ""),
                        author=handle,
                        summary=v.get("description", "")[:1500],
                        media_urls=[v.get("thumbnail")] if v.get("thumbnail") else [],
                        published_at=pub_dt,
                        metrics={
                            "view_count": v.get("view_count"),
                            "duration": v.get("duration"),
                            "like_count": v.get("like_count"),
                        },
                        raw={"yt_id": v.get("id"), "style": ch.get("style")},
                    ))
            except (subprocess.TimeoutExpired, FileNotFoundError):
                continue
        return items
