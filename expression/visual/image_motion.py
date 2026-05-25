"""Deprecated image-motion fallback.

This module used to draw a local abstract "tech card" when PIPI had no
trustworthy material. That looked like evidence but was not evidence, so the
production behavior is now intentionally plain black. The module remains only
as a compatibility shim because older agents and tests may still reference the
``image_motion`` engine name.
"""
from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path
from urllib.parse import quote

import httpx

from core.state import PipiState, Shot
from expression.visual import blank


def _enrich_prompt_for_image(visual_prompt: str, segment_text: str = "") -> str:
    """Keep the helper for explicit generated-image engines such as ComfyUI."""
    base = visual_prompt or segment_text[:120] or "AI news concept visual"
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
        "对比": "side by side comparison",
        "产品": "tech product",
        "公司": "tech company building",
    }
    enriched = base
    for cn, en in cn_to_en.items():
        enriched = enriched.replace(cn, en)
    return f"{enriched}, cinematic, 4k, no readable text, no watermark"


def _download_image(prompt: str, out_path: Path, *, width: int = 1280, height: int = 1280, seed: int | None = None) -> bool:
    """Legacy online image helper.

    It is no longer called by ``render()``. Explicit concept-image engines may
    still import it in experiments, so keep it small and opt-in.
    """
    encoded = quote(prompt)
    seed_param = f"&seed={seed}" if seed is not None else ""
    url = f"https://image.pollinations.ai/prompt/{encoded}?width={width}&height={height}&nologo=true&model=flux{seed_param}"
    try:
        with httpx.Client(timeout=45, follow_redirects=True) as client:
            response = client.get(url)
            response.raise_for_status()
        if len(response.content) < 5000:
            return False
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(response.content)
        return True
    except Exception:
        return False


def _static_hold(image_path: Path, out_path: Path, *, duration: float, width: int, height: int, fps: int) -> bool:
    """Render an explicit generated image as a stable video.

    This is retained for ComfyUI and other opt-in concept-image backends, not
    for missing-material fallback.
    """
    cmd = [
        "ffmpeg", "-y",
        "-loop", "1", "-framerate", str(fps),
        "-i", str(image_path),
        "-vf",
        f"scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},setsar=1,fps={fps}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-t", f"{max(duration, 0.5):.2f}",
        "-r", str(fps),
        str(out_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return proc.returncode == 0


def render(shot: Shot, out_path: str, state: PipiState) -> str:
    """Render missing-material placeholders as pure black.

    The black hold is deliberate: it exposes the material gap without inventing
    a decorative card. Real visual energy should come from screenshots/videos
    plus ``rendering.motion_effects``.
    """
    result = blank.render(shot, out_path, state)
    shot.caption_overlay = ""
    shot.asset_status = "ready_no_material_blank"
    state.add_decision(
        agent="visual.image_motion",
        decision_type="deprecated_image_motion_blank",
        chosen={"shot_id": shot.shot_id, "asset_path": out_path},
        rationale="image_motion 抽象卡片模块已下线；缺真实素材时只允许黑场，不生成绿网格/圆角框卡片。",
        confidence=0.95,
    )
    return result


def cache_key_for_prompt(prompt: str, seed: int | None = None) -> str:
    return hashlib.md5(f"{prompt}|seed={seed}".encode("utf-8")).hexdigest()[:16]
