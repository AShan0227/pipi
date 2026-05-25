#!/usr/bin/env python3
"""Render a pure-typography tech editorial demo.

This is an original PIPI typography package inspired by common Chinese tech
explainer grammar: hard cuts, huge short phrases, masked reveals, underline
wipes, small date markers, and sparse conclusion stamps. It avoids copying any
specific show's trade dress one-for-one. When --input is provided, the same
typography package is rendered as an overlay on top of an AI or real video
background.
"""
from __future__ import annotations

import argparse
import math
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont


W = 720
H = 1280
FPS = 24
DURATION = 15.0

BG = (7, 8, 11)
WHITE = (252, 253, 255)
BLACK = (0, 0, 0)
YELLOW = (255, 214, 10)
CYAN = (95, 236, 218)
RED = (255, 70, 86)
GRAY = (150, 160, 178)


@dataclass(frozen=True)
class Beat:
    start: float
    end: float
    date: str
    top: str
    huge: str
    bottom: str
    stamp: str


BEATS = (
    Beat(0.0, 5.0, "2025.05.19", "不是又一个", "聊天框", "AI 代理开始上桌", "信号"),
    Beat(5.0, 10.0, "BUILD 2025", "代理 工具 数据", "互相交接", "open agentic web", "结构"),
    Beat(10.0, 15.0, "TAKEAWAY", "参数退后", "工作流变亮", "谁接进系统 谁占优", "重点"),
)


def _font(size: int, *, bold: bool = False) -> ImageFont.FreeTypeFont:
    paths = [
        "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc" if bold else "/System/Library/Fonts/STHeiti Light.ttc",
        "/Library/Fonts/Arial Unicode.ttf",
    ]
    for raw in paths:
        path = Path(raw)
        if path.exists():
            return ImageFont.truetype(str(path), size)
    return ImageFont.load_default()


FONT_DATE = _font(26, bold=True)
FONT_SMALL = _font(36, bold=True)
FONT_MID = _font(58, bold=True)
FONT_HUGE = _font(132, bold=True)
FONT_STAMP = _font(48, bold=True)


def clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(v, hi))


def ease_out(t: float) -> float:
    t = clamp(t)
    return 1 - (1 - t) ** 3


def ease_in_out(t: float) -> float:
    t = clamp(t)
    return t * t * (3 - 2 * t)


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def alpha(c: tuple[int, int, int], a: int) -> tuple[int, int, int, int]:
    return (*c, max(0, min(255, a)))


def text_box(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont) -> tuple[int, int]:
    box = draw.textbbox((0, 0), text, font=font)
    return box[2] - box[0], box[3] - box[1]


def fit_font(text: str, size: int, max_w: int) -> ImageFont.ImageFont:
    dummy = Image.new("RGBA", (10, 10))
    draw = ImageDraw.Draw(dummy)
    while size >= 40:
        font = _font(size, bold=True)
        if text_box(draw, text, font)[0] <= max_w:
            return font
        size -= 4
    return _font(40, bold=True)


def current_beat(t: float) -> tuple[Beat, float]:
    for beat in BEATS:
        if beat.start <= t < beat.end:
            return beat, (t - beat.start) / (beat.end - beat.start)
    return BEATS[-1], 1.0


def draw_bg(draw: ImageDraw.ImageDraw, t: float) -> None:
    draw.rectangle((0, 0, W, H), fill=BG)
    for i in range(22):
        y = int((i * 68 + t * 22) % H)
        draw.line((0, y, W, y - 170), fill=(15, 19, 27), width=1)
    for y in range(0, H, 7):
        draw.line((0, y, W, y), fill=(255, 255, 255, 6), width=1)
    # Soft central glow.
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((80, 280, 640, 1020), fill=alpha(CYAN, 18))
    return None


def draw_text_shadow(draw: ImageDraw.ImageDraw, xy, text: str, font, fill=WHITE) -> None:
    x, y = xy
    for dx, dy, a in ((0, 7, 210), (4, 4, 145), (-4, 4, 145)):
        draw.text((x + dx, y + dy), text, font=font, fill=alpha(BLACK, a))
    draw.text((x, y), text, font=font, fill=fill)


def draw_masked_text(draw: ImageDraw.ImageDraw, text: str, font, xy, reveal: float, fill=WHITE) -> None:
    x, y = xy
    tw, th = text_box(draw, text, font)
    layer = Image.new("RGBA", (tw + 20, th + 20), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    ld.text((10, 10), text, font=font, fill=fill)
    mask_w = int((tw + 20) * clamp(reveal))
    mask = Image.new("L", (tw + 20, th + 20), 0)
    md = ImageDraw.Draw(mask)
    md.rectangle((0, 0, mask_w, th + 20), fill=255)
    clipped = Image.new("RGBA", (tw + 20, th + 20), (0, 0, 0, 0))
    clipped.paste(layer, (0, 0), mask)
    shadow = clipped.filter(ImageFilter.GaussianBlur(4))
    draw.bitmap((int(x) + 1, int(y) + 7), shadow, fill=alpha(BLACK, 170))
    draw.bitmap((int(x), int(y)), clipped)


def draw_date(draw: ImageDraw.ImageDraw, beat: Beat, local: float) -> None:
    p = ease_out(local / 0.14)
    x = lerp(-160, 52, p)
    draw.text((x, 56), beat.date, font=FONT_DATE, fill=alpha(YELLOW, int(255 * p)))
    draw.rectangle((52, 96, 52 + int(180 * p), 101), fill=alpha(YELLOW, int(255 * p)))
    draw.text((W - 162, 56), "PIPI", font=FONT_DATE, fill=alpha(WHITE, int(140 * p)))


def draw_main_type(draw: ImageDraw.ImageDraw, beat: Beat, local: float, frame: int) -> None:
    top_font = fit_font(beat.top, 58, W - 96)
    huge_font = fit_font(beat.huge, 132, W - 84)
    bottom_font = fit_font(beat.bottom, 58, W - 96)

    top_w, top_h = text_box(draw, beat.top, top_font)
    huge_w, huge_h = text_box(draw, beat.huge, huge_font)
    bottom_w, bottom_h = text_box(draw, beat.bottom, bottom_font)

    # Three-line kinetic reveal; no cards.
    top_x = 54 + (8 if frame % 5 == 0 and local < 0.2 else 0)
    top_y = 250
    huge_x = (W - huge_w) / 2
    huge_y = 405
    bottom_x = W - 54 - bottom_w
    bottom_y = 690

    draw_masked_text(draw, beat.top, top_font, (top_x, top_y), ease_out((local - 0.04) / 0.22), fill=WHITE)
    draw_masked_text(draw, beat.huge, huge_font, (huge_x, huge_y), ease_out((local - 0.16) / 0.24), fill=YELLOW)
    draw_masked_text(draw, beat.bottom, bottom_font, (bottom_x, bottom_y), ease_out((local - 0.32) / 0.22), fill=WHITE)

    # Underline and strike accents.
    u1 = int(top_w * ease_out((local - 0.28) / 0.20))
    draw.rectangle((int(top_x), top_y + top_h + 18, int(top_x + u1), top_y + top_h + 25), fill=CYAN)
    u2 = int(huge_w * ease_out((local - 0.42) / 0.20))
    draw.rectangle((int(huge_x), huge_y + huge_h + 18, int(huge_x + u2), huge_y + huge_h + 28), fill=WHITE)
    if local > 0.55:
        s = ease_out((local - 0.55) / 0.18)
        draw.line((bottom_x, bottom_y + bottom_h + 16, bottom_x + bottom_w * s, bottom_y + bottom_h + 16), fill=RED, width=7)


def draw_stamp(draw: ImageDraw.ImageDraw, beat: Beat, local: float) -> None:
    p = ease_out((local - 0.70) / 0.18)
    if p <= 0:
        return
    tw, th = text_box(draw, beat.stamp, FONT_STAMP)
    cx = W - 70 - tw
    cy = 850
    stamp = Image.new("RGBA", (tw + 56, th + 48), (0, 0, 0, 0))
    sd = ImageDraw.Draw(stamp)
    sd.rounded_rectangle((4, 4, tw + 52, th + 44), radius=14, outline=alpha(RED, 230), width=5, fill=alpha(BLACK, 115))
    sd.text((28, 20), beat.stamp, font=FONT_STAMP, fill=alpha(RED, 245))
    stamp = stamp.rotate(-7, resample=Image.Resampling.BICUBIC, expand=True)
    stamp = stamp.resize((int(stamp.width * lerp(1.28, 1.0, p)), int(stamp.height * lerp(1.28, 1.0, p))), Image.Resampling.LANCZOS)
    draw.bitmap((int(cx), int(cy)), stamp)


def draw_bottom_marks(draw: ImageDraw.ImageDraw, local: float, t: float) -> None:
    draw.rectangle((52, 1135, W - 52, 1139), fill=alpha(WHITE, 44))
    draw.rectangle((52, 1135, 52 + int((W - 104) * local), 1139), fill=YELLOW)
    pulse = int(24 * ((math.sin(t * math.tau * 1.2) + 1) / 2))
    draw.rectangle((52, 1168, 108 + pulse, 1177), fill=CYAN)
    draw.rectangle((W - 124 - pulse, 1168, W - 52, 1177), fill=YELLOW)
    draw.text((52, 1192), "纯文字包装 / 本地渲染 / 不让 AI 写字", font=FONT_DATE, fill=alpha(WHITE, 150))


def draw_cut_flash(draw: ImageDraw.ImageDraw, local: float, frame: int) -> None:
    if local < 0.06:
        draw.rectangle((0, 0, W, H), fill=alpha(WHITE, int(70 * (1 - local / 0.06))))
    if frame % 29 in (0, 1):
        draw.rectangle((0, 0, W, H), outline=alpha(YELLOW, 90), width=6)


def render_frame(t: float, frame: int, *, transparent: bool = False) -> Image.Image:
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0) if transparent else (*BG, 255))
    draw = ImageDraw.Draw(img)
    beat, local = current_beat(t)
    if not transparent:
        draw_bg(draw, t)
    else:
        # Add only a light vignette over AI footage so the type stays readable.
        draw.rectangle((0, 0, W, 170), fill=alpha(BLACK, 82))
        draw.rectangle((0, 980, W, H), fill=alpha(BLACK, 100))
        draw.rectangle((0, 0, 78, H), fill=alpha(BLACK, 42))
        draw.rectangle((W - 78, 0, W, H), fill=alpha(BLACK, 34))
    draw_cut_flash(draw, local, frame)
    draw_date(draw, beat, local)
    draw_main_type(draw, beat, local, frame)
    draw_stamp(draw, beat, local)
    draw_bottom_marks(draw, local, t)
    return img if transparent else img.convert("RGB")


def render_video(out_path: Path, frames_dir: Path, *, duration: float, input_video: Path | None = None) -> None:
    if frames_dir.exists():
        shutil.rmtree(frames_dir)
    frames_dir.mkdir(parents=True, exist_ok=True)
    total = int(round(duration * FPS))
    transparent = input_video is not None
    for frame in range(total):
        render_frame(frame / FPS, frame, transparent=transparent).save(frames_dir / f"frame_{frame:05d}.png")
    if input_video is None:
        cmd = [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-framerate",
            str(FPS),
            "-i",
            str(frames_dir / "frame_%05d.png"),
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(out_path),
        ]
    else:
        cmd = [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(input_video),
            "-framerate",
            str(FPS),
            "-i",
            str(frames_dir / "frame_%05d.png"),
            "-filter_complex",
            "[0:v][1:v]overlay=0:0:format=auto,format=yuv420p[v]",
            "-map",
            "[v]",
            "-t",
            f"{duration:.3f}",
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(out_path),
        ]
    subprocess.run(cmd, check=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="data/tmp/frontier_editorial_demo/frontier_pure_text_demo.mp4")
    parser.add_argument("--input", default="", help="Optional AI/real background video to place the pure text package on top of.")
    parser.add_argument("--duration", type=float, default=DURATION)
    parser.add_argument("--keep-frames", action="store_true")
    args = parser.parse_args()
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    frames_dir = out_path.with_suffix(".frames")
    input_video = Path(args.input) if str(args.input or "").strip() else None
    render_video(out_path, frames_dir, duration=args.duration, input_video=input_video)
    if not args.keep_frames:
        shutil.rmtree(frames_dir, ignore_errors=True)
    print(out_path.resolve())


if __name__ == "__main__":
    main()
