"""综艺反应 / 定格帧 - 重点字幕全屏冲击效果

实现思路：在 code_video 基础上 + 抖动/缩放动画
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from PIL import Image, ImageDraw

from core.state import PipiState, Shot
from expression.visual.code_video import _hex, _load_font, _text_h, _text_w, _wrap_text


def render(shot: Shot, out_path: str, state: PipiState) -> str:
    sb = state.storyboard
    width, height = sb.resolution if sb else (1080, 1920)
    fps = sb.fps if sb else 30
    duration = max(shot.duration, 0.5)

    brand = state.brand.get("visual_brand", {})
    colors = brand.get("colors", {})
    bg = _hex(colors.get("primary", "#FF3B30"))      # 反应用强烈底色
    text_color = _hex(colors.get("text", "#FFFFFF"))

    raw_text = (shot.caption_overlay or "").strip()
    # reaction/freeze_frame 必须是短爆点（≤ 12 字），不能塞整句
    # 太长就只取前 12 字 + ...
    if len(raw_text) > 14:
        text = raw_text[:12] + "！"
    else:
        text = raw_text or "?!"
    is_freeze = shot.visual_engine == "freeze_frame"

    # 静态帧
    img = Image.new("RGB", (width, height), bg)
    draw = ImageDraw.Draw(img)

    title_size = max(80, min(width // 8, 220))
    font = _load_font(title_size)
    wrapped = _wrap_text(text, font, width - 120, draw)
    total_h = sum(_text_h(line, font, draw) for line in wrapped) + (len(wrapped) - 1) * 30
    y = (height - total_h) // 2
    for line in wrapped:
        w = _text_w(line, font, draw)
        x = (width - w) // 2
        # 描黑边
        for dx in (-4, 0, 4):
            for dy in (-4, 0, 4):
                if dx or dy:
                    draw.text((x + dx, y + dy), line, font=font, fill=(0, 0, 0))
        draw.text((x, y), line, font=font, fill=text_color)
        y += _text_h(line, font, draw) + 30

    out_p = Path(out_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    png_path = out_p.with_suffix(".png")
    img.save(png_path)

    # 抖动效果（reaction）或定格（freeze_frame）
    if is_freeze:
        vf = f"scale={width}:{height},setsar=1"
    else:
        # 屏幕震动 - zoom + 抖动
        vf = (
            f"scale={width}:{height},"
            f"zoompan=z='min(1+0.04*sin(2*PI*on/{int(fps/3)}),1.06)':"
            f"x='iw/2-(iw/zoom/2)+sin(on/3)*8':y='ih/2-(ih/zoom/2)+cos(on/3)*8':"
            f"d=1:s={width}x{height},setsar=1"
        )

    cmd = [
        "ffmpeg", "-y",
        "-loop", "1",
        "-i", str(png_path),
        "-c:v", "libx264",
        "-t", f"{duration:.2f}",
        "-pix_fmt", "yuv420p",
        "-r", str(fps),
        "-vf", vf,
        out_path,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        raise RuntimeError(f"reactions ffmpeg failed: {proc.stderr[:500]}")
    return out_path
