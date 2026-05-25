#!/usr/bin/env python3
"""Render a frontier-tech Chinese typography overlay on top of a video.

The style is original to PIPI: dense Chinese anchors, hard editorial reveals,
warning bars, keyword chips, underline wipes, and stamp-like conclusions. It is
designed to sit above Seedance or real source footage while keeping all text
fully controlled by local rendering.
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

WHITE = (250, 252, 255)
INK = (8, 10, 15)
MUTED = (170, 180, 196)
CYAN = (108, 235, 219)
YELLOW = (255, 214, 10)
RED = (255, 74, 92)
BLACK = (0, 0, 0)


@dataclass(frozen=True)
class TextBeat:
    start: float
    end: float
    tag: str
    headline: str
    punch: str
    side_note: str
    chips: tuple[str, ...]
    stamp: str


BEATS = (
    TextBeat(
        0.0,
        5.05,
        "01 / BUILD SIGNAL",
        "不是聊天框",
        "是基础设施",
        "AI 代理从回答问题，变成接入代码、云和流程的节点。",
        ("聊天框退场", "Agent 接入", "开发者基础设施"),
        "信号出现",
    ),
    TextBeat(
        5.05,
        10.10,
        "02 / OPEN AGENTIC WEB",
        "代理 / 工具 / 数据",
        "开始互相交接任务",
        "关键不在单个模型多聪明，而在系统之间能不能协作。",
        ("多代理编排", "任务 token", "工具链互联"),
        "结构变化",
    ),
    TextBeat(
        10.10,
        15.125,
        "03 / TAKEAWAY",
        "参数竞争退后",
        "工作流接入变亮",
        "下一轮优势属于能进入业务系统的 AI，而不是只会演示的 AI。",
        ("参数榜变暗", "业务流程变亮", "入口成战场"),
        "这才是重点",
    ),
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


FONT_MICRO = _font(20)
FONT_SMALL = _font(25)
FONT_CHIP = _font(28, bold=True)
FONT_BODY = _font(32)
FONT_PUNCH = _font(58, bold=True)
FONT_HUGE = _font(76, bold=True)
FONT_STAMP = _font(40, bold=True)


def clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(value, hi))


def ease_out(t: float) -> float:
    t = clamp(t)
    return 1 - (1 - t) ** 3


def ease_in_out(t: float) -> float:
    t = clamp(t)
    return t * t * (3 - 2 * t)


def alpha(color: tuple[int, int, int], a: int) -> tuple[int, int, int, int]:
    return (*color, max(0, min(255, a)))


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def bbox(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont) -> tuple[int, int]:
    box = draw.textbbox((0, 0), text, font=font)
    return box[2] - box[0], box[3] - box[1]


def fit_font(text: str, size: int, width: int, *, bold: bool = True) -> ImageFont.ImageFont:
    dummy = Image.new("RGBA", (10, 10))
    draw = ImageDraw.Draw(dummy)
    while size >= 24:
        font = _font(size, bold=bold)
        if bbox(draw, text, font)[0] <= width:
            return font
        size -= 2
    return _font(24, bold=bold)


def rr(draw: ImageDraw.ImageDraw, xy, radius: int, fill, outline=None, width: int = 1) -> None:
    draw.rounded_rectangle(tuple(int(v) for v in xy), radius=radius, fill=fill, outline=outline, width=width)


def current_beat(t: float) -> tuple[TextBeat, float]:
    for beat in BEATS:
        if beat.start <= t < beat.end:
            return beat, (t - beat.start) / (beat.end - beat.start)
    return BEATS[-1], 1.0


def draw_scanlines(draw: ImageDraw.ImageDraw, t: float) -> None:
    for idx, y in enumerate(range(0, H, 9)):
        if idx % 2 == 0:
            draw.line((0, y, W, y), fill=(255, 255, 255, 10), width=1)
    wipe_y = int((t * 360) % H)
    draw.rectangle((0, wipe_y, W, wipe_y + 3), fill=alpha(CYAN, 80))


def draw_marker_grid(draw: ImageDraw.ImageDraw, t: float) -> None:
    for x in (44, W - 44):
        draw.line((x, 130, x, H - 120), fill=(255, 255, 255, 34), width=1)
    for i in range(6):
        y = 198 + i * 118 + int(math.sin(t * 2 + i) * 6)
        draw.line((32, y, 82, y), fill=alpha(YELLOW if i % 2 else CYAN, 95), width=3)
        draw.line((W - 82, y, W - 32, y), fill=alpha(YELLOW if i % 2 else CYAN, 95), width=3)


def draw_top_tag(draw: ImageDraw.ImageDraw, beat: TextBeat, local: float) -> None:
    p = ease_out(local / 0.18)
    x = lerp(-360, 42, p)
    rr(draw, (x, 46, x + 420, 90), 12, alpha(BLACK, 214), alpha(CYAN, 120), 2)
    draw.text((x + 18, 57), beat.tag, font=FONT_SMALL, fill=YELLOW)
    draw.rectangle((42, 102, W - 42, 110), fill=alpha(WHITE, 46))
    draw.rectangle((42, 102, 42 + int((W - 84) * local), 110), fill=YELLOW)


def draw_headline(draw: ImageDraw.ImageDraw, beat: TextBeat, local: float, frame: int) -> None:
    main_in = ease_out((local - 0.05) / 0.22)
    jitter = 0
    if local < 0.22 and frame % 3 == 0:
        jitter = 7 if frame % 2 else -6
    panel_x = lerp(W + 60, 54, main_in)
    if panel_x > W - 42:
        return
    rr(draw, (panel_x, 150, W - 40, 382), 20, alpha(BLACK, 226), alpha(WHITE, 38), 2)
    draw.rectangle((int(panel_x), 150, int(panel_x + 14), 382), fill=YELLOW)

    font_a = fit_font(beat.headline, 76, W - 150)
    font_b = fit_font(beat.punch, 58, W - 150)
    draw.text((panel_x + 36 + jitter, 185), beat.headline, font=font_a, fill=WHITE)
    punch_w, _ = bbox(draw, beat.punch, font_b)
    draw.rectangle((int(panel_x + 36), 284, int(panel_x + 50 + punch_w), 340), fill=YELLOW)
    draw.text((panel_x + 43, 284), beat.punch, font=font_b, fill=INK)
    underline = int(punch_w * ease_out((local - 0.24) / 0.26))
    draw.rectangle((int(panel_x + 38), 352, int(panel_x + 38 + underline), 359), fill=CYAN)


def draw_side_note(draw: ImageDraw.ImageDraw, beat: TextBeat, local: float) -> None:
    p = ease_out((local - 0.22) / 0.28)
    x = lerp(-280, 60, p)
    y = 430
    rr(draw, (x, y, x + 596, y + 128), 18, alpha((14, 18, 26), 220), alpha(CYAN, 80), 2)
    draw.text((x + 24, y + 20), "一句话拆解", font=FONT_SMALL, fill=CYAN)
    note_font = fit_font(beat.side_note, 32, 536, bold=False)
    draw.text((x + 24, y + 62), beat.side_note, font=note_font, fill=WHITE)


def draw_chips(draw: ImageDraw.ImageDraw, beat: TextBeat, local: float) -> None:
    base_y = 920
    for idx, chip in enumerate(beat.chips):
        p = ease_out((local - 0.36 - idx * 0.08) / 0.24)
        x = lerp(W + 40, 62 + idx * 10, p)
        y = base_y + idx * 70
        chip_font = fit_font(chip, 30, W - 130)
        tw, _ = bbox(draw, chip, chip_font)
        rr(draw, (x, y, x + tw + 58, y + 54), 16, alpha(BLACK, 190), alpha(YELLOW if idx == 0 else CYAN, 118), 2)
        draw.rectangle((int(x), y, int(x + 12), y + 54), fill=YELLOW if idx == 0 else CYAN)
        draw.text((x + 28, y + 10), chip, font=chip_font, fill=WHITE)


def draw_stamp(draw: ImageDraw.ImageDraw, beat: TextBeat, local: float) -> None:
    p = ease_out((local - 0.68) / 0.18)
    if p <= 0:
        return
    size = lerp(1.35, 1.0, p)
    stamp = Image.new("RGBA", (310, 112), (0, 0, 0, 0))
    sd = ImageDraw.Draw(stamp)
    sd.rounded_rectangle((6, 6, 304, 106), radius=18, outline=alpha(RED, 230), width=6, fill=alpha(BLACK, 145))
    sd.text((32, 29), beat.stamp, font=FONT_STAMP, fill=alpha(RED, 245))
    stamp = stamp.rotate(-8, resample=Image.Resampling.BICUBIC, expand=True)
    stamp = stamp.resize((int(stamp.width * size), int(stamp.height * size)), Image.Resampling.LANCZOS)
    draw.bitmap((W - stamp.width - 52, 720 - stamp.height // 2), stamp, fill=None)


def draw_lower_warning(draw: ImageDraw.ImageDraw, beat: TextBeat, local: float) -> None:
    y = 1172
    draw.rectangle((0, y, W, H), fill=alpha(BLACK, 198))
    moving = int((local * 200) % 96)
    for x in range(-96, W + 96, 96):
        draw.polygon(
            [(x + moving, y), (x + moving + 46, y), (x + moving + 12, H), (x + moving - 34, H)],
            fill=alpha(YELLOW, 118),
        )
    draw.text((44, 1198), "AI底片不要写字，中文由 PIPI 后期控制", font=FONT_SMALL, fill=WHITE)


def render_overlay_frame(t: float, frame: int, duration: float) -> Image.Image:
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    beat, local = current_beat(t)
    draw_scanlines(draw, t)
    draw_marker_grid(draw, t)
    draw_top_tag(draw, beat, local)
    draw_headline(draw, beat, local, frame)
    draw_side_note(draw, beat, local)
    draw_chips(draw, beat, local)
    draw_stamp(draw, beat, local)
    draw_lower_warning(draw, beat, local)
    # Brief impact flash on beat changes.
    local_frame = int((t - beat.start) * FPS)
    if local_frame < 3:
        draw.rectangle((0, 0, W, H), outline=alpha(YELLOW, 210 - local_frame * 55), width=10)
    return img


def render_overlay_sequence(frames_dir: Path, *, duration: float) -> None:
    if frames_dir.exists():
        shutil.rmtree(frames_dir)
    frames_dir.mkdir(parents=True, exist_ok=True)
    total = int(round(duration * FPS))
    for frame in range(total):
        render_overlay_frame(frame / FPS, frame, duration).save(frames_dir / f"overlay_{frame:05d}.png")


def compose(input_video: Path, frames_dir: Path, out_path: Path, *, duration: float) -> None:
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
    ]
    subprocess.run(cmd, check=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, help="Base video, usually Seedance raw preview")
    parser.add_argument("--out", required=True, help="Output mp4")
    parser.add_argument("--duration", type=float, default=DEFAULT_DURATION)
    parser.add_argument("--keep-frames", action="store_true")
    args = parser.parse_args()

    input_video = Path(args.input)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    frames_dir = out_path.with_suffix(".overlay_frames")
    render_overlay_sequence(frames_dir, duration=args.duration)
    compose(input_video, frames_dir, out_path, duration=args.duration)
    if not args.keep_frames:
        shutil.rmtree(frames_dir, ignore_errors=True)
    print(out_path.resolve())


if __name__ == "__main__":
    main()
