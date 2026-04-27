"""从 Pixabay / FreeMusicArchive 抓一批免费 BGM 放到 data/library/bgm/

需要设置 PIXABAY_API_KEY。
"""
from pathlib import Path

import httpx
import os

OUT_DIR = Path("./data/library/bgm")
OUT_DIR.mkdir(parents=True, exist_ok=True)

QUERIES = ["energetic tech", "uplifting electronic", "modern beat", "lofi tech"]


def main():
    api_key = os.getenv("PIXABAY_API_KEY")
    if not api_key:
        print("⚠ 未设置 PIXABAY_API_KEY")
        return
    print(f"⚠ Pixabay 音乐 API 需要 audio 权限，跳过自动下载")
    print(f"建议手动从 https://pixabay.com/music/search/ai/ 下载几首到 {OUT_DIR}")


if __name__ == "__main__":
    main()
