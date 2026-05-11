"""新闻视频片段语义搜索 - 改进版

改进：
1. 用具体实体名（人物/产品/事件）做查询，不用抽象描述
2. 限定时长 ≥ 30s，避开 shorts 标题党
3. 优先官方频道（OpenAI / Anthropic / Google / TED 等）
4. 抓后用 PySceneDetect 切场，挑视觉最丰富的一段（高变化率）
5. 缓存命中复用
"""
from __future__ import annotations

import json
import hashlib
import re
import subprocess
from pathlib import Path

from core.state import PipiState, Shot
from expression.visual.broll import attach_source_audio
from expression.visual import image_motion

# 官方频道白名单（优先用这些 channel: prefix 限制）
OFFICIAL_CHANNELS = [
    "OpenAI", "Anthropic", "Google DeepMind", "Microsoft Research",
    "Meta AI", "TED", "Lex Fridman", "MIT", "Stanford", "Hugging Face",
    "Y Combinator", "All-In", "Latent Space",
]


def _fallback_no_text_image_motion(shot: Shot, out_path: str, state: PipiState) -> str:
    shot.visual_prompt = (
        "local no-text template, AI announcement documentary context, product demo screen and conference b-roll, "
        "stable vertical frame, no readable text, no watermark"
    )
    shot.caption_overlay = ""
    shot.asset_status = "ready_fallback_image_motion"
    return image_motion.render(shot, out_path, state)


def _prompt_payload(prompt: str | None) -> dict:
    raw = (prompt or "").strip()
    if not raw.startswith("{"):
        return {}
    try:
        data = json.loads(raw)
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _build_query(prompt: str) -> str:
    """从 prompt 抽实体名构建好查询"""
    if not prompt:
        return "AI announcement 2026"
    # 优先抽人名/公司名/产品名（大写开头单词组合）
    entities = re.findall(r"\b([A-Z][a-zA-Z]+(?:\s+[A-Z][a-zA-Z]+){0,2})\b", prompt)
    if entities:
        # 去重保序
        seen = set()
        keep = []
        for e in entities[:5]:
            if e not in seen:
                seen.add(e)
                keep.append(e)
        # 过滤太通用的
        generic = {"The", "This", "That", "And", "Or"}
        keep = [e for e in keep if e not in generic]
        if keep:
            return " ".join(keep[:3])
    # 没有大写实体，原文截前 60 字
    return prompt[:60].strip()


def _ytdlp_search(query: str, cache_dir: Path, max_dur: int = 600, min_dur: int = 60) -> Path | None:
    """搜 YouTube + 时长筛选 + 下载第一个合格的"""
    safe = hashlib.sha1(query.encode("utf-8")).hexdigest()[:16]
    cached = cache_dir / f"yt_{safe}.mp4"
    if cached.exists():
        return cached

    # 先列出候选（不下载）
    list_cmd = [
        "yt-dlp",
        "--dump-json", "--skip-download",
        "--playlist-end", "5",
        "--default-search", "ytsearch5:",
        "--match-filter", f"duration>{min_dur} & duration<{max_dur}",
        "--no-warnings",
        query,
    ]
    try:
        proc = subprocess.run(list_cmd, capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        return None

    candidates = []
    for line in (proc.stdout or "").strip().split("\n"):
        if not line:
            continue
        try:
            v = json.loads(line)
            candidates.append({
                "url": v.get("webpage_url") or v.get("url"),
                "title": v.get("title", ""),
                "channel": v.get("channel", ""),
                "duration": v.get("duration", 0),
                "view_count": v.get("view_count", 0),
            })
        except Exception:
            continue

    if not candidates:
        return None

    # 排序：官方频道优先，其次播放量
    def rank(c):
        official = any(o.lower() in (c["channel"] or "").lower() for o in OFFICIAL_CHANNELS)
        return (0 if official else 1, -c["view_count"])

    candidates.sort(key=rank)
    chosen = candidates[0]

    dl_cmd = [
        "yt-dlp",
        "-f", "best[height<=720][ext=mp4]/best[height<=720]/best",
        "--no-playlist", "--quiet", "--no-warnings",
        "-o", str(cached),
        chosen["url"],
    ]
    try:
        subprocess.run(dl_cmd, capture_output=True, text=True, timeout=240)
    except subprocess.TimeoutExpired:
        return None
    return cached if cached.exists() else None


def _download_video_url(url: str, cache_dir: Path, cache_key: str | None = None) -> Path | None:
    """Download a known candidate URL from material_scout before falling back to search."""
    if not url:
        return None
    safe = hashlib.sha1((cache_key or url).encode("utf-8")).hexdigest()[:16]
    cached = cache_dir / f"yt_direct_{safe}.mp4"
    if cached.exists():
        return cached
    dl_cmd = [
        "yt-dlp",
        "-f", "best[height<=720][ext=mp4]/best[height<=720]/best",
        "--no-playlist", "--quiet", "--no-warnings",
        "-o", str(cached),
        url,
    ]
    try:
        subprocess.run(dl_cmd, capture_output=True, text=True, timeout=240)
    except subprocess.TimeoutExpired:
        return None
    return cached if cached.exists() else None


def _pick_dynamic_segment(video: Path, target_dur: float) -> tuple[float, float]:
    """挑视觉最动态的一段
    用 PySceneDetect 切场 → 选场景中最长的一段（场景内运动多）
    """
    try:
        from scenedetect import ContentDetector, detect
        scenes = detect(str(video), ContentDetector(threshold=27.0))
        if not scenes:
            return (10.0, 10.0 + target_dur)
        # 找时长最接近 target_dur 的场景
        best = min(scenes, key=lambda s: abs((s[1].get_seconds() - s[0].get_seconds()) - target_dur))
        s_start = best[0].get_seconds()
        s_end = best[1].get_seconds()
        if s_end - s_start < target_dur * 0.5:
            return (s_start, s_start + target_dur)
        return (s_start, min(s_start + target_dur, s_end))
    except Exception:
        return (10.0, 10.0 + target_dur)


def render(shot: Shot, out_path: str, state: PipiState) -> str:
    cache_dir = Path(state.config.get("cache_dir", "./data/cache")) / "videos"
    cache_dir.mkdir(parents=True, exist_ok=True)

    payload = _prompt_payload(shot.visual_prompt)
    if payload.get("kind") == "video_query":
        query = str(payload.get("query") or payload.get("title") or payload.get("purpose") or "AI announcement 2026")
        urls = payload.get("candidate_urls") if isinstance(payload.get("candidate_urls"), list) else []
        candidate_urls = [
            str(url or "").strip()
            for url in [payload.get("candidate_url"), payload.get("url"), *urls]
            if str(url or "").strip()
        ]
        cached = None
        tried: set[str] = set()
        for candidate_url in candidate_urls:
            if candidate_url in tried:
                continue
            tried.add(candidate_url)
            cached = _download_video_url(candidate_url, cache_dir, f"{query}|{candidate_url}")
            if cached is not None:
                break
        if cached is None:
            cached = _ytdlp_search(query, cache_dir)
    else:
        query = _build_query(shot.visual_prompt or "")
        cached = _ytdlp_search(query, cache_dir)

    if cached is None or not cached.exists():
        return _fallback_no_text_image_motion(shot, out_path, state)
    shot.asset_status = "ready_clip_search_video"

    width, height = state.storyboard.resolution if state.storyboard else (1080, 1920)
    target_dur = max(shot.duration, 0.5)

    start, end = _pick_dynamic_segment(cached, target_dur)
    actual_dur = min(end - start, target_dur)

    cmd = [
        "ffmpeg", "-y",
        "-ss", f"{start:.2f}",
        "-i", str(cached),
        "-t", f"{actual_dur:.2f}",
        "-vf",
        (
            f"split=2[bgsrc][fgsrc];"
            f"[bgsrc]scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},gblur=sigma=24,eq=brightness=-0.18[bg];"
            f"[fgsrc]scale={width}:{height}:force_original_aspect_ratio=decrease[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1"
        ),
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-an",
        out_path,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        return _fallback_no_text_image_motion(shot, out_path, state)
    attach_source_audio(cached, shot, out_path, state, start_offset=start, duration=actual_dur)
    return out_path
