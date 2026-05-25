#!/usr/bin/env python3
"""Render a restrained frontier-style Chinese text overlay.

Compared with the dense demo, this version deliberately uses fewer words,
larger type, no bulky text boxes, and small editorial marks. It is meant to sit
on top of AI or real footage without smothering the image.
"""
from __future__ import annotations

import argparse
import math
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


W = 720
H = 1280
FPS = 24
DEFAULT_DURATION = 15.125

WHITE = (252, 253, 255)
BLACK = (0, 0, 0)
CYAN = (104, 238, 219)
YELLOW = (255, 214, 10)
RED = (255, 78, 92)


@dataclass(frozen=True)
class Beat:
    start: float
    end: float
    tag: str
    big: str
    punch: str
    micro: str


BEATS = (
    Beat(0.0, 5.05, "01", "代理上桌", "不是聊天框", "Build 2025"),
    Beat(5.05, 10.10, "02", "开始协作", "工具和数据接通", "Open Agentic Web"),
    Beat(10.10, 15.125, "03", "拼工作流", "参数退后", "Takeaway"),
)


def _font(size: int, *, bold: bool = False) -> ImageFont.FreeTypeFont:
    candidates = [
        "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc" if bold else "/System/Library/Fonts/STHeiti Light.ttc",
        "/Library/Fonts/Arial Unicode.ttf",
    ]
    for raw in candidates:
        path = Path(raw)
        if path.exists():
            return ImageFont.truetype(str(path), size)
    return ImageFont.load_default()


FONT_MICRO = _font(22)
FONT_TAG = _font(26, bold=True)
FONT_PUNCH = _font(42, bold=True)
FONT_BIG = _font(92, bold=True)


def clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(v, hi))


def ease_out(t: float) -> float:
    t = clamp(t)
    return 1 - (1 - t) ** 3


def ease_in_out(t: float) -> float:
    t = clamp(t)
    return t * t * (3 - 2 * t)


def alpha(c: tuple[int, int, int], a: int) -> tuple[int, int, int, int]:
    return (*c, max(0, min(255, a)))


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def text_size(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont) -> tuple[int, int]:
    box = draw.textbbox((0, 0), text, font=font)
    return box[2] - box[0], box[3] - box[1]


def fit_font(text: str, size: int, width: int, *, bold: bool = True) -> ImageFont.ImageFont:
    dummy = Image.new("RGBA", (10, 10))
    draw = ImageDraw.Draw(dummy)
    while size >= 30:
        font = _font(size, bold=bold)
        if text_size(draw, text, font)[0] <= width:
            return font
        size -= 3
    return _font(30, bold=bold)


def current_beat(t: float) -> tuple[Beat, float]:
    for beat in BEATS:
        if beat.start <= t < beat.end:
            return beat, (t - beat.start) / (beat.end - beat.start)
    return BEATS[-1], 1.0


def draw_text_with_shadow(draw: ImageDraw.ImageDraw, xy, text: str, font, fill=WHITE, shadow_alpha: int = 210) -> None:
    x, y = xy
    for dx, dy in ((0, 5), (3, 3), (-3, 3)):
        draw.text((x + dx, y + dy), text, font=font, fill=alpha(BLACK, shadow_alpha))
    draw.text((x, y), text, font=font, fill=fill)


def draw_subtle_marks(draw: ImageDraw.ImageDraw, t: float, local: float) -> None:
    # Thin editorial guide lines, not boxes.
    draw.line((42, 118, W - 42, 118), fill=alpha(WHITE, 50), width=1)
    draw.line((42, 1160, W - 42, 1160), fill=alpha(WHITE, 42), width=1)
    p = (math.sin(t * math.tau * 1.2) + 1) / 2
    draw.rectangle((42, 118, int(42 + (W - 84) * local), 122), fill=alpha(YELLOW, 230))
    draw.rectangle((42, 1156, 90 + int(36 * p), 1164), fill=alpha(CYAN, 190))
    draw.rectangle((W - 96 - int(26 * p), 1156, W - 42, 1164), fill=alpha(YELLOW, 170))


def draw_big_type(draw: ImageDraw.ImageDraw, beat: Beat, local: float, frame: int) -> None:
    font = fit_font(beat.big, 96, W - 112)
    tw, th = text_size(draw, beat.big, font)
    enter = ease_out((local - 0.06) / 0.22)
    exit_p = ease_out((local - 0.84) / 0.16)
    x = lerp(-80, 56, enter) + lerp(0, -34, exit_p)
    y = 190
    jitter = 0
    if local < 0.18 and frame % 4 == 0:
        jitter = 5 if frame % 8 == 0 else -4
    draw_text_with_shadow(draw, (x + jitter, y), beat.big, font, WHITE)
    underline = int(tw * ease_out((local - 0.20) / 0.22))
    draw.rectangle((int(x + 2), int(y + th + 16), int(x + 2 + underline), int(y + th + 24)), fill=YELLOW)


def draw_punch(draw: ImageDraw.ImageDraw, beat: Beat, local: float) -> None:
    font = fit_font(beat.punch, 48, W - 144)
    tw, th = text_size(draw, beat.punch, font)
    p = ease_out((local - 0.28) / 0.24)
    x = W - 64 - tw
    y = lerp(760, 660, p)
    # Small tag, not a big frame.
    draw.rectangle((int(x - 20), int(y - 10), int(x + tw + 20), int(y + th + 20)), fill=alpha(BLACK, int(126 * p)))
    draw.rectangle((int(x - 20), int(y - 10), int(x - 12), int(y + th + 20)), fill=alpha(CYAN, int(235 * p)))
    draw_text_with_shadow(draw, (x, y), beat.punch, font, YELLOW, shadow_alpha=180)


def draw_corner_tag(draw: ImageDraw.ImageDraw, beat: Beat, local: float) -> None:
    p = ease_out(local / 0.18)
    draw.text((48, 54), beat.tag, font=FONT_TAG, fill=alpha(YELLOW, int(255 * p)))
    draw.text((92, 55), beat.micro, font=FONT_MICRO, fill=alpha(WHITE, int(190 * p)))
    # A tiny red editorial tick.
    tick = int(26 * ease_in_out((local - 0.42) / 0.22))
    draw.line((48, 84, 48 + tick, 84), fill=RED, width=4)


def draw_keyword_bursts(draw: ImageDraw.ImageDraw, beat: Beat, local: float) -> None:
    # Very short, ambient labels. No paragraph chips.
    words = {
        "代理上桌": ("Agent", "Infra"),
        "开始协作": ("Tools", "Data"),
        "拼工作流": ("Workflow", "Entry"),
    }.get(beat.big, ("Signal", "Shift"))
    for idx, word in enumerate(words):
        p = ease_out((local - 0.48 - idx * 0.08) / 0.18)
        if p <= 0:
            continue
        font = _font(24, bold=True)
        tw, _ = text_size(draw, word, font)
        x = lerp(W + 40, 52 + idx * 130, p)
        y = 1010 + idx * 52
        draw.text((x, y), word, font=font, fill=alpha(CYAN if idx == 0 else YELLOW, int(220 * p)))
        draw.line((x, y + 31, x + tw, y + 31), fill=alpha(WHITE, int(80 * p)), width=2)


def draw_flash(draw: ImageDraw.ImageDraw, local: float, frame: int) -> None:
    if frame % FPS in (0, 1) and local < 0.96:
        draw.rectangle((0, 0, W, H), outline=alpha(YELLOW, 110), width=5)
    if local < 0.05:
        draw.rectangle((0, 0, W, H), fill=alpha(WHITE, int(58 * (1 - local / 0.05))))


def render_frame(t: float, frame: int) -> Image.Image:
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    beat, local = current_beat(t)
    draw_flash(draw, local, frame)
    draw_subtle_marks(draw, t, local)
    draw_corner_tag(draw, beat, local)
    draw_big_type(draw, beat, local, frame)
    draw_punch(draw, beat, local)
    draw_keyword_bursts(draw, beat, local)
    return img


def render_frames(frames_dir: Path, *, duration: float) -> None:
    if frames_dir.exists():
        shutil.rmtree(frames_dir)
    frames_dir.mkdir(parents=True, exist_ok=True)
    total = int(round(duration * FPS))
    for frame in range(total):
        render_frame(frame / FPS, frame).save(frames_dir / f"overlay_{frame:05d}.png")


def compose(input_video: Path, frames_dir: Path, out_path: Path, *, duration: float) -> None:
    subprocess.run(
        [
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
            str(frames_dir / "overlay_%05d.png"),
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
        ],
        check=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--duration", type=float, default=DEFAULT_DURATION)
    parser.add_argument("--keep-frames", action="store_true")
    args = parser.parse_args()
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    frames_dir = out_path.with_suffix(".minimal_text_frames")
    render_frames(frames_dir, duration=args.duration)
    compose(Path(args.input), frames_dir, out_path, duration=args.duration)
    if not args.keep_frames:
        shutil.rmtree(frames_dir, ignore_errors=True)
    print(out_path.resolve())


if __name__ == "__main__":
    main()
