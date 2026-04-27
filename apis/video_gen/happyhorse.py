"""HappyHorse 1.0 (阿里 ATH) - 全球第一 T2V/I2V

通过 fal.ai 第三方接入（官方接入需走火山引擎/阿里云）
TODO: 实际接入需 HAPPYHORSE_API_KEY 或 FAL_KEY
"""
from __future__ import annotations

import os

import httpx


def generate(prompt: str, kwargs: dict) -> str:
    """T2V/I2V 生成

    kwargs:
      out_path: str (输出 mp4 路径)
      duration: float = 5.0
      aspect: "portrait" | "landscape" | "square"
      resolution: "720p" | "1080p"
      image_url: str = None  (i2v 时提供)
    """
    api_key = os.getenv("HAPPYHORSE_API_KEY") or os.getenv("FAL_KEY")
    if not api_key:
        raise RuntimeError("HAPPYHORSE_API_KEY/FAL_KEY 未配置")

    out_path = kwargs["out_path"]
    duration = kwargs.get("duration", 5.0)
    aspect = kwargs.get("aspect", "portrait")
    resolution = kwargs.get("resolution", "1080p")
    image_url = kwargs.get("image_url")

    aspect_map = {"portrait": "9:16", "landscape": "16:9", "square": "1:1"}
    payload = {
        "prompt": prompt,
        "duration": duration,
        "aspect_ratio": aspect_map.get(aspect, "9:16"),
        "resolution": resolution,
    }
    if image_url:
        payload["image_url"] = image_url

    # fal.ai 风格的异步任务接口（占位）
    # 真实接入时请按 https://fal.ai/happyhorse-1.0 文档调整
    base = "https://fal.run/fal-ai/happyhorse-1.0"
    headers = {"Authorization": f"Key {api_key}", "Content-Type": "application/json"}

    with httpx.Client(timeout=300) as client:
        r = client.post(base, json=payload, headers=headers)
        r.raise_for_status()
        result = r.json()
        video_url = result.get("video", {}).get("url") or result.get("video_url")
        if not video_url:
            raise RuntimeError(f"HappyHorse response 无 video_url: {result}")
        # 下载
        v = client.get(video_url)
        v.raise_for_status()
        with open(out_path, "wb") as f:
            f.write(v.content)
    return out_path
