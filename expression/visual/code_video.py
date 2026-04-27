"""Code-as-Video - 程式化卡片视频

只在以下场景用，不重复字幕的内容：
- 标题/数据卡（数字/榜单/对比）
- 时间线
- 截图引用（待接入）

caption_overlay 和段落文本不应相同 - 那种交给 ASS 字幕。
本模块画的是"画面里永久存在的信息"，不是当前在说什么。
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from core.state import PipiState, Shot

FONT_CANDIDATES = [
    os.getenv("PIPI_TITLE_FONT", ""),
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
    "/Library/Fonts/Arial Unicode.ttf",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/Helvetica.ttc",
    str(Path.home() / "Library/Fonts/SmileySans-Oblique.ttf"),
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
    return (255, 255, 255)


def _is_data_card(text: str) -> bool:
    """判断是否数据/榜单/对比类内容（值得用 code_video）"""
    if not text:
        return False
    # 包含数字/百分号/箭头/榜单 → 数据卡
    return any(c in text for c in "0123456789%>+→") or any(
        kw in text for kw in ["第一", "TOP", "对比", "vs", "VS", "榜", "分", "倍", "亿", "万"]
    )


def render(shot: Shot, out_path: str, state: PipiState, force_fallback: bool = False) -> str:
    """渲染卡片
    - 优先画 caption_overlay 中的"数据/数字"内容（不画段落原文）
    - 留出底部 25% 空间给 ASS 字幕，不冲突
    """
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

    # 取 caption_overlay 优先；只在数据卡时画文字
    caption = (shot.caption_overlay or "").strip()
    is_data = _is_data_card(caption) or _is_data_card(shot.visual_prompt or "")

    img = Image.new("RGB", (width, height), bg)
    draw = ImageDraw.Draw(img)

    # 渐变装饰条 - 让纯色背景不那么死板
    for y_pos in range(0, height, 4):
        alpha = abs(y_pos - height // 2) / (height // 2)
        line_color = tuple(int(c * (0.85 + 0.15 * (1 - alpha))) for c in bg)
        draw.line([(0, y_pos), (width, y_pos)], fill=line_color)

    # 顶部品牌条
    brand_font = _load_font(36)
    draw.rectangle([(0, 0), (width, 80)], fill=primary)
    draw.text((40, 22), state.brand.get("channel_name", "Pipi"), font=brand_font, fill=text_color)

    # 主文字 - 上半部分（避开下方字幕区）
    if caption and (is_data or force_fallback):
        title_size = max(60, min(width // 10, 180))
        font_title = _load_font(title_size)

        # 留底部 25% 给字幕
        usable_h = int(height * 0.65)
        usable_top = 100
        usable_bottom = usable_top + usable_h

        wrapped = _wrap_text(caption, font_title, width - 160, draw)
        total_h = sum(_text_h(line, font_title, draw) for line in wrapped) + (len(wrapped) - 1) * 24
        y = usable_top + (usable_h - total_h) // 2
        for line in wrapped:
            line_w = _text_w(line, font_title, draw)
            x = (width - line_w) // 2
            # 描边
            for dx in (-3, 0, 3):
                for dy in (-3, 0, 3):
                    if dx or dy:
                        draw.text((x + dx, y + dy), line, font=font_title, fill=(0, 0, 0))
            # 数字用 accent 色，其他白色
            color = accent if any(c in line for c in "0123456789%") else text_color
            draw.text((x, y), line, font=font_title, fill=color)
            y += _text_h(line, font_title, draw) + 24

    # 不是数据卡且没有 caption → 画一个简洁的"装饰"画面（避免空白）
    elif not caption:
        # 大色块装饰
        big_font = _load_font(220)
        draw.text((width // 2 - 80, height // 3), "//", font=big_font, fill=accent)

    # 底部水印
    wm_font = _load_font(28)
    wm = brand.get("watermark", "@Pipi")
    draw.text((width - 200, height - 60), wm, font=wm_font, fill=(180, 180, 180))

    out_p = Path(out_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    png_path = out_p.with_suffix(".png")
    img.save(png_path)

    # PNG → mp4 + 微微 zoom 让画面有呼吸感
    total_frames = int(duration * fps)
    cmd = [
        "ffmpeg", "-y",
        "-loop", "1", "-framerate", str(fps),
        "-i", str(png_path),
        "-vf",
        f"scale={width}:{height},zoompan=z='1.0+0.04*sin(on/{int(fps*1.5)})':"
        f"x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':d={total_frames}:s={width}x{height}:fps={fps}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-t", f"{duration:.2f}",
        "-r", str(fps),
        out_path,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        # 如果 zoom 滤镜出问题，回到无运动版本
        cmd2 = [
            "ffmpeg", "-y",
            "-loop", "1", "-i", str(png_path),
            "-c:v", "libx264", "-t", f"{duration:.2f}",
            "-pix_fmt", "yuv420p", "-r", str(fps),
            "-vf", f"scale={width}:{height}",
            out_path,
        ]
        proc = subprocess.run(cmd2, capture_output=True, text=True, timeout=60)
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
