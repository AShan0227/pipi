"""新闻视频片段语义搜索 - 从已下载的 yt-dlp 库里找最匹配的片段

完整版需要 CLIP/Qwen3-VL embedding + ChromaDB。
当前实现：用 yt-dlp 按关键词搜 YouTube 拿一个候选，下载，用 PySceneDetect 切片，
取首段。后续接 CLIP 索引可显著提质。
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from core.state import PipiState, Shot


def render(shot: Shot, out_path: str, state: PipiState) -> str:
    cache_dir = Path(state.config.get("cache_dir", "./data/cache")) / "videos"
    cache_dir.mkdir(parents=True, exist_ok=True)

    query = shot.visual_prompt or "AI announcement"
    safe_query = query.replace(" ", "_")[:60]
    cached = cache_dir / f"yt_{abs(hash(safe_query)) % 10**10}.mp4"

    if not cached.exists():
        try:
            # 搜 + 下载
            search_url = f"ytsearch1:{query}"
            cmd = [
                "yt-dlp", "-f", "best[height<=720]",
                "-o", str(cached), search_url,
                "--no-playlist", "--quiet",
            ]
            subprocess.run(cmd, capture_output=True, text=True, timeout=180, check=False)
        except Exception:
            pass

    if not cached.exists():
        from expression.visual.broll import render as br
        return br(shot, out_path, state)

    # 简化：取视频的中间一段，长度 = shot.duration
    width, height = state.storyboard.resolution if state.storyboard else (1080, 1920)
    target_dur = max(shot.duration, 0.5)

    # 取从 30% 处开始
    cmd = [
        "ffmpeg", "-y",
        "-ss", "10",
        "-i", str(cached),
        "-t", f"{target_dur:.2f}",
        "-vf",
        f"scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},setsar=1",
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-an",
        out_path,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(f"clip_search ffmpeg failed: {proc.stderr[:500]}")
    return out_path
