"""B 站上传 - 占位"""
from __future__ import annotations


def upload(video_path: str, title: str, description: str = "", **kwargs) -> dict:
    return {
        "ok": False,
        "error": "B 站上传未实现。可考虑用 bilibili-toolman 或 social-auto-upload",
    }
