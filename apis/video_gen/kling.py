"""Kling (Kuaishou) - 66 free credits/day"""
from __future__ import annotations

import os

import httpx


def generate(prompt: str, kwargs: dict) -> str:
    api_key = os.getenv("KLING_API_KEY")
    if not api_key:
        raise RuntimeError("KLING_API_KEY 未配置")

    out_path = kwargs["out_path"]
    duration = kwargs.get("duration", 5.0)
    aspect = kwargs.get("aspect", "portrait")
    aspect_map = {"portrait": "9:16", "landscape": "16:9", "square": "1:1"}

    # 占位 - 实际接入文档：https://klingai.com/api
    base = "https://api.klingai.com/v1/videos/text2video"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {
        "prompt": prompt,
        "duration": int(duration),
        "aspect_ratio": aspect_map.get(aspect, "9:16"),
        "model_name": "kling-3-0",
    }

    with httpx.Client(timeout=300) as client:
        r = client.post(base, json=payload, headers=headers)
        r.raise_for_status()
        task_id = r.json()["task_id"]
        # 轮询
        for _ in range(60):
            import time as _t
            _t.sleep(5)
            s = client.get(f"{base}/{task_id}", headers=headers).json()
            if s.get("status") == "succeed":
                v = client.get(s["video_url"])
                with open(out_path, "wb") as f:
                    f.write(v.content)
                return out_path
            if s.get("status") == "failed":
                raise RuntimeError(s.get("error", "kling failed"))
    raise TimeoutError("Kling 生成超时")
