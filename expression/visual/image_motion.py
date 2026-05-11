"""Image Motion - 最后兜底的无文字视觉模板

工作流：
1. 默认只生成本地无文字模板，不联网生图
2. 若显式开启 allow_online_generation，才会请求 Pollinations.ai
3. 输出和其他 visual engine 完全一致的 mp4

真实素材应由 material_scout/director 先调度；这里只负责最后兜底。
"""
from __future__ import annotations

import hashlib
import os
import random
import subprocess
from pathlib import Path
from urllib.parse import quote

import httpx
from PIL import Image, ImageDraw

from core.state import PipiState, Shot


def _online_generation_allowed(state: PipiState) -> bool:
    env = os.getenv("PIPI_ALLOW_ONLINE_IMAGE_GEN")
    if env is not None:
        return env.strip().lower() in {"1", "true", "yes", "on"}
    cfg = ((state.config or {}).get("expression", {}) or {}).get("image_motion", {}) or {}
    return bool(cfg.get("allow_online_generation", False))


def _enrich_prompt_for_image(visual_prompt: str, segment_text: str = "") -> str:
    """把视觉描述转成生图 prompt - 加上 cinematic 等修饰词"""
    base = visual_prompt or segment_text[:120]
    # 翻译关键中文术语 → 英文（Pollinations 英文出图更稳）
    cn_to_en = {
        "未来": "futuristic",
        "AI": "AI artificial intelligence",
        "机器人": "robot",
        "数据": "data visualization",
        "屏幕": "computer screen",
        "代码": "code on screen",
        "办公室": "modern office",
        "实验室": "tech lab",
        "发布会": "tech conference stage",
        "翻车": "tech failure dramatic",
        "震惊": "shocking moment",
        "对比": "side by side comparison",
        "时间线": "timeline infographic",
        "产品": "tech product",
        "公司": "tech company building",
    }
    en = base
    for cn, e in cn_to_en.items():
        if cn in en:
            en = en.replace(cn, e)
    style = ", cinematic, 4k, dramatic lighting, professional photography, no text, no watermark"
    return en + style


def _download_image(prompt: str, out_path: Path, *, width: int = 1280, height: int = 1280, seed: int | None = None) -> bool:
    """从 Pollinations 下载图片"""
    encoded = quote(prompt)
    seed_param = f"&seed={seed}" if seed is not None else ""
    url = f"https://image.pollinations.ai/prompt/{encoded}?width={width}&height={height}&nologo=true&model=flux{seed_param}"
    try:
        with httpx.Client(timeout=120, follow_redirects=True) as client:
            r = client.get(url)
            r.raise_for_status()
            if len(r.content) < 5000:
                return False
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(r.content)
            return True
    except Exception:
        return False


def _static_hold(image_path: Path, out_path: Path, *, duration: float, width: int, height: int, fps: int) -> bool:
    """Render a still frame with stable scaling/cropping.

    The previous zoompan-based Ken Burns pass looked like camera shake on
    vertical phone screens because sub-pixel crop positions jump between
    frames. For now, keep generated stills visually stable and rely on cuts,
    screenshots, and data animations for rhythm.
    """
    cmd = [
        "ffmpeg", "-y",
        "-loop", "1", "-framerate", str(fps),
        "-i", str(image_path),
        "-vf",
        f"scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},setsar=1,fps={fps}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-t", f"{duration:.2f}",
        "-r", str(fps),
        str(out_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return proc.returncode == 0


def _render_local_no_text_visual(
    out_path: Path,
    *,
    duration: float,
    width: int,
    height: int,
    fps: int,
    seed_text: str,
) -> bool:
    """Create a stable abstract tech visual without rendering narration text."""
    digest = hashlib.sha1(seed_text.encode("utf-8")).digest()
    c1 = (12 + digest[0] % 22, 16 + digest[1] % 28, 26 + digest[2] % 34)
    c2 = (28 + digest[3] % 34, 48 + digest[4] % 58, 64 + digest[5] % 70)
    accent = (100 + digest[6] % 90, 200 + digest[7] % 45, 178 + digest[8] % 62)
    img = Image.new("RGB", (width, height), c1)
    draw = ImageDraw.Draw(img, "RGBA")

    for y in range(height):
        t = y / max(1, height - 1)
        line = tuple(int(c1[i] * (1 - t) + c2[i] * t) for i in range(3))
        draw.line([(0, y), (width, y)], fill=line)

    grid = max(54, width // 13)
    for x in range(0, width, grid):
        alpha = 22 + (x // grid + digest[9]) % 18
        draw.line([(x, 0), (x, height)], fill=(*accent, alpha), width=1)
    for y in range(0, height, grid):
        alpha = 18 + (y // grid + digest[10]) % 16
        draw.line([(0, y), (width, y)], fill=(*accent, alpha), width=1)

    # Make local fallback visibly intentional inside the fixed PIPI frame. It
    # must stay text-free, but should not look like an empty black card.
    for idx in range(5):
        w = int(width * (0.24 + (digest[idx] % 14) / 100))
        h = int(height * (0.055 + (digest[idx + 1] % 6) / 100))
        x0 = int(width * (0.08 + (idx % 2) * 0.48 + (digest[idx + 2] % 7) / 100))
        y0 = int(height * (0.18 + idx * 0.12))
        x1 = min(width - 48, x0 + w)
        y1 = min(height - 48, y0 + h)
        draw.rounded_rectangle(
            (x0, y0, x1, y1),
            radius=22,
            outline=(*accent, 110),
            fill=(255, 255, 255, 18),
            width=3,
        )

    for idx in range(11):
        y = int(height * (0.16 + idx * 0.065))
        offset = digest[(idx + 11) % len(digest)] % 140
        draw.line(
            [(80 + offset, y), (width - 80, y + 24)],
            fill=(*accent, 64),
            width=4,
        )

    for idx in range(18):
        x = (digest[idx % len(digest)] * (idx + 7) * 17) % width
        y = (digest[(idx + 5) % len(digest)] * (idx + 11) * 13) % height
        r = 12 + digest[(idx + 9) % len(digest)] % 36
        draw.ellipse((x - r, y - r, x + r, y + r), outline=(*accent, 72), width=2)

    for idx in range(8):
        x0 = int(width * (0.08 + 0.11 * idx))
        y0 = int(height * (0.16 + ((digest[idx] % 55) / 100)))
        x1 = min(width - 40, x0 + 180 + digest[(idx + 3) % len(digest)] % 260)
        y1 = y0 + 2
        draw.line([(x0, y0), (x1, y1)], fill=(*accent, 96), width=3)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    png_path = out_path.with_suffix(".local.png")
    img.save(png_path)
    return _static_hold(png_path, out_path, duration=duration, width=width, height=height, fps=fps)


def render(shot: Shot, out_path: str, state: PipiState) -> str:
    """主入口
    场景锚点：如果 shot 有 scene_anchor_id，用 visual_treatment 的 scene prompt
    作为基础，加上 shot.visual_prompt 中的"变体后缀"（wide angle/close up 等），
    并用同一个 seed 让画面一致
    """
    sb = state.storyboard
    width, height = sb.resolution if sb else (1080, 1920)
    fps = sb.fps if sb else 30
    duration = max(shot.duration, 0.5)

    cache_dir = Path(state.config.get("cache_dir", "./data/cache")) / "images"
    cache_dir.mkdir(parents=True, exist_ok=True)

    # v2 场景锚点（2026-04-30）:
    # scene 提供"风格底色"（光线/调色/材质），shot 提供"具体主题"
    # final_prompt = shot_subject + scene_style_keywords
    # 同 scene 共享 seed → 不同 shot 不同主题但风格一致
    scene_id = getattr(shot, "scene_anchor_id", None)
    seed = None
    shot_subject = (shot.visual_prompt or shot.caption_overlay or "").strip()
    scene_style = ""

    if scene_id:
        treatment = state.brand.get("_visual_treatment") or {}
        for sc in treatment.get("scenes", []):
            if sc.get("id") == scene_id:
                # v2 字段：style_keywords（兼容老的 image_motion_prompt 字段）
                scene_style = sc.get("style_keywords", "") or sc.get("image_motion_prompt", "")
                seed = abs(hash(scene_id)) % 100000
                break

    # 合成最终 prompt
    if shot_subject and scene_style:
        image_prompt = f"{shot_subject}, {scene_style}"
    elif scene_style:
        image_prompt = scene_style
    else:
        image_prompt = shot_subject or "abstract AI tech illustration, cinematic"

    if "local no-text template" in image_prompt.lower() or not _online_generation_allowed(state):
        ok = _render_local_no_text_visual(
            Path(out_path),
            duration=duration,
            width=width,
            height=height,
            fps=fps,
            seed_text=image_prompt,
        )
        if ok:
            shot.asset_status = "ready_fallback_image_motion_local"
            return out_path
        raise RuntimeError("image_motion local no-text fallback failed")

    # 缓存键基于 (subject, style, seed) - 不同 shot 不同主题 = 不同图
    cache_key = hashlib.md5(f"{image_prompt}|seed={seed}".encode("utf-8")).hexdigest()[:16]
    image_path = cache_dir / f"{cache_key}.jpg"

    if not image_path.exists():
        enriched = _enrich_prompt_for_image(image_prompt)
        ok = _download_image(enriched, image_path, width=1280, height=1280, seed=seed)
        if not ok:
            ok = _download_image(enriched, image_path, width=1280, height=1280, seed=random.randint(1, 100000))
        if not ok or not image_path.exists():
            ok = _render_local_no_text_visual(
                Path(out_path),
                duration=duration,
                width=width,
                height=height,
                fps=fps,
                seed_text=image_prompt,
            )
            if ok:
                shot.asset_status = "ready_fallback_image_motion_local"
                return out_path
            raise RuntimeError("image_motion local no-text fallback failed")

    ok = _static_hold(image_path, Path(out_path), duration=duration,
                      width=width, height=height, fps=fps)
    if not ok:
        ok = _render_local_no_text_visual(
            Path(out_path),
            duration=duration,
            width=width,
            height=height,
            fps=fps,
            seed_text=image_prompt,
        )
        if ok:
            shot.asset_status = "ready_fallback_image_motion_local"
            return out_path
        raise RuntimeError("image_motion still-frame render failed")

    return out_path
