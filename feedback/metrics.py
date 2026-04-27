"""抓抖音视频指标 - 占位"""
from __future__ import annotations


def fetch_douyin_metrics(video_url: str) -> dict:
    """抓单条视频的关键指标

    TODO: 用 Playwright 模拟浏览器抓 + 内置 share 接口
    返回:
      {
        "views": int, "likes": int, "comments": int, "shares": int, "saves": int,
        "completion_rate": float, "3s_completion": float, "avg_watch_seconds": float,
        "comments_sample": list[str]
      }
    """
    return {}
