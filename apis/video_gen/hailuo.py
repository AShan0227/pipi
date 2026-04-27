"""Hailuo / MiniMax - 3 videos/day free tier"""
from __future__ import annotations

import os
import time

import httpx


def generate(prompt: str, kwargs: dict) -> str:
    api_key = os.getenv("HAILUO_API_KEY") or os.getenv("MINIMAX_API_KEY")
    if not api_key:
        raise RuntimeError("HAILUO_API_KEY 未配置")

    out_path = kwargs["out_path"]
    duration = int(kwargs.get("duration", 6))

    base = "https://api.minimax.chat/v1/video_generation"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {
        "model": "video-01",
        "prompt": prompt,
        "duration": duration,
    }

    with httpx.Client(timeout=300) as client:
        r = client.post(base, json=payload, headers=headers)
        r.raise_for_status()
        task_id = r.json().get("task_id")
        for _ in range(60):
            time.sleep(5)
            q = client.get(
                f"https://api.minimax.chat/v1/query/video_generation?task_id={task_id}",
                headers=headers,
            ).json()
            if q.get("status") == "Success":
                v = client.get(q["file_id"])
                with open(out_path, "wb") as f:
                    f.write(v.content)
                return out_path
            if q.get("status") in ("Fail", "Failed"):
                raise RuntimeError("Hailuo failed")
    raise TimeoutError("Hailuo 超时")
