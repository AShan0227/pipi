"""Code-as-Video - 用 PIL + ffmpeg 程式化生成卡片视频

灵感: Vibe Motion / Remotion，但用 Python 直接画，避免 Node 依赖
适合: 信息卡片 / 标题 / 数据可视化 / 引用 / 转场
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from core.state import PipiState, Shot

# 字体路径 - 按优先级。环境变量 PIPI_TITLE_FONT 可覆盖
import os
FONT_CANDIDATES = [
    os.getenv("PIPI_TITLE_FONT", ""),
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
    "/Library/Fonts/Arial Unicode.ttf",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/Helvetica.ttc",
    str(Path.home() / "Library/Fonts/SmileySans-Oblique.ttf"),  # 得意黑
    str(Path.home() / "Library/Fonts/SourceHanSansCN-Bold.otf"),
]
FONT_CANDIDATES = [p for p in FONT_CANDIDATES if p]


def _load_font(size: int) -> ImageFont.FreeTypeFont:
    for path in FONT_CANDIDATES:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()


def _hex(c: str) -> tuple:
    c = c.lstrip("#")
    if len(c) == 6:
        return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16))
    if len(c) == 8:
        return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16), int(c[6:8], 16))
    return (255, 255, 255)


def render(shot: Shot, out_path: str, state: PipiState, force_fallback: bool = False) -> str:
    sb = state.storyboard
    width, height = sb.resolution if sb else (1080, 1920)
    fps = sb.fps if sb else 30
    duration = max(shot.duration, 0.5)

    brand = state.brand.get("visual_brand", {})
    colors = brand.get("colors", {})
    bg = _hex(colors.get("bg_dark", "#0A0A0A"))
    text_color = _hex(colors.get("text", "#FFFFFF"))
    accent = _hex(colors.get("accent", "#FFD60A"))
    primary = _hex(colors.get("primary", "#FF3B30"))

    # 渲染单帧 PNG
    img = Image.new("RGB", (width, height), bg)
    draw = ImageDraw.Draw(img)

    # 标题行（visual_prompt 或 caption_overlay）
    text = (shot.caption_overlay or shot.visual_prompt or "Pipi").strip()
    title_size = max(48, min(width // 14, 140))
    font_title = _load_font(title_size)

    # 自动换行
    wrapped = _wrap_text(text, font_title, width - 120, draw)
    total_h = sum(_text_h(line, font_title, draw) for line in wrapped) + (len(wrapped) - 1) * 20
    y = (height - total_h) // 2
    for line in wrapped:
        line_w = _text_w(line, font_title, draw)
        x = (width - line_w) // 2
        # 阴影
        draw.text((x + 4, y + 4), line, font=font_title, fill=(0, 0, 0))
        draw.text((x, y), line, font=font_title, fill=accent if "!" in line else text_color)
        y += _text_h(line, font_title, draw) + 20

    # 顶部品牌条
    brand_font = _load_font(36)
    draw.rectangle([(0, 0), (width, 80)], fill=primary)
    draw.text((40, 22), state.brand.get("channel_name", "Pipi"), font=brand_font, fill=text_color)

    # 底部水印
    wm_font = _load_font(28)
    wm = brand.get("watermark", "@Pipi")
    draw.text((width - 200, height - 60), wm, font=wm_font, fill=(180, 180, 180))

    # 保存为 png
    out_p = Path(out_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    png_path = out_p.with_suffix(".png")
    img.save(png_path)

    # 用 ffmpeg 把 PNG 拉成 mp4
    cmd = [
        "ffmpeg", "-y",
        "-loop", "1",
        "-i", str(png_path),
        "-c:v", "libx264",
        "-t", f"{duration:.2f}",
        "-pix_fmt", "yuv420p",
        "-r", str(fps),
        "-vf", f"scale={width}:{height}",
        out_path,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {proc.stderr[:500]}")

    return out_path


def _text_w(text, font, draw):
    bbox = draw.textbbox((0, 0), text, font=font)
    return bbox[2] - bbox[0]


def _text_h(text, font, draw):
    bbox = draw.textbbox((0, 0), text, font=font)
    return bbox[3] - bbox[1]


def _wrap_text(text: str, font, max_w: int, draw) -> list[str]:
    """中文按字符换行"""
    if not text:
        return [""]
    lines: list[str] = []
    cur = ""
    for ch in text:
        test = cur + ch
        if _text_w(test, font, draw) > max_w and cur:
            lines.append(cur)
            cur = ch
        else:
            cur = test
    if cur:
        lines.append(cur)
    return lines or [""]
