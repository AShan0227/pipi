"""新闻视频片段语义搜索

升级版：
1. yt-dlp 抓候选视频（带缓存避免重复下）
2. PySceneDetect 切场，挑时长最匹配的一段
3. 兜底：降级到 broll 检索

CLIP 真正语义匹配（embed + 向量库）放 Phase 2，需 open_clip_torch + chromadb。
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from core.state import PipiState, Shot


def _ytdlp_search_one(query: str, cache_dir: Path) -> Path | None:
    safe = abs(hash(query)) % 10**12
    cached = cache_dir / f"yt_{safe}.mp4"
    if cached.exists():
        return cached
    try:
        cmd = [
            "yt-dlp",
            "-f", "best[height<=720]/best",
            "--no-playlist", "--quiet",
            "-o", str(cached),
            f"ytsearch1:{query}",
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        if proc.returncode == 0 and cached.exists():
            return cached
    except Exception:
        pass
    return None


def _scene_detect_segments(video: Path) -> list[tuple[float, float]]:
    """用 PySceneDetect 切片返回 (start, end) 列表"""
    try:
        from scenedetect import detect, ContentDetector
        scenes = detect(str(video), ContentDetector())
        return [(s.get_seconds(), e.get_seconds()) for s, e in scenes]
    except Exception:
        return []


def _pick_segment(scenes: list[tuple[float, float]], target_dur: float) -> tuple[float, float]:
    if not scenes:
        return (10.0, 10.0 + target_dur)
    # 时长最接近的一段
    best = min(scenes, key=lambda s: abs((s[1] - s[0]) - target_dur))
    if best[1] - best[0] < target_dur * 0.5:
        return (best[0], best[0] + target_dur)
    return (best[0], min(best[0] + target_dur, best[1]))


def render(shot: Shot, out_path: str, state: PipiState) -> str:
    cache_dir = Path(state.config.get("cache_dir", "./data/cache")) / "videos"
    cache_dir.mkdir(parents=True, exist_ok=True)

    query = shot.visual_prompt or "AI announcement"
    cached = _ytdlp_search_one(query, cache_dir)

    if cached is None or not cached.exists():
        from expression.visual.broll import render as br
        return br(shot, out_path, state)

    width, height = state.storyboard.resolution if state.storyboard else (1080, 1920)
    target_dur = max(shot.duration, 0.5)

    scenes = _scene_detect_segments(cached)
    start, end = _pick_segment(scenes, target_dur)
    actual_dur = min(end - start, target_dur)

    cmd = [
        "ffmpeg", "-y",
        "-ss", f"{start:.2f}",
        "-i", str(cached),
        "-t", f"{actual_dur:.2f}",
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
