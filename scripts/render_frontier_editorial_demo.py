#!/usr/bin/env python3
"""Render an original frontier-editorial motion demo.

This is a PIPI-owned motion style sample: fast editorial cards, source-like
panels, workflow nodes, and controlled text overlays. It intentionally avoids
third-party logos and does not copy any branded package exactly.
"""
from __future__ import annotations

import argparse
import math
import subprocess
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont


W = 720
H = 1280
FPS = 24
DEFAULT_DURATION = 15.0

BG = (8, 10, 15)
INK = (246, 248, 252)
MUTED = (154, 166, 184)
CYAN = (108, 235, 219)
YELLOW = (255, 214, 10)
RED = (255, 78, 92)
BLUE = (84, 148, 255)
PANEL = (18, 23, 32)


@dataclass(frozen=True)
class Beat:
    start: float
    end: float
    eyebrow: str
    title: str
    subtitle: str
    chips: tuple[str, ...]
    kind: str


BEATS = (
    Beat(
        0.0,
        4.8,
        "2025-05-19  BUILD SIGNAL",
        "AI代理开始接管工作流",
        "不是又一个聊天框，而是开发者基础设施",
        ("聊天框退场", "Agent节点接入", "代码 / 云 / 流程"),
        "network",
    ),
    Beat(
        4.8,
        9.8,
        "OPEN AGENTIC WEB",
        "代理、工具、数据互相传任务",
        "像网页链接一样协作，而不是孤立回答",
        ("多代理编排", "任务 token 传递", "工具和数据库连接"),
        "handoff",
    ),
    Beat(
        9.8,
        15.0,
        "EDITORIAL TAKEAWAY",
        "竞争从参数转向工作流接入",
        "谁能进业务系统，谁才有下一轮优势",
        ("参数榜变暗", "真实流程变亮", "业务入口成战场"),
        "compare",
    ),
)


def _font(size: int, *, bold: bool = False) -> ImageFont.FreeTypeFont:
    candidates = [
        "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc" if bold else "/System/Library/Fonts/STHeiti Light.ttc",
        "/Library/Fonts/Arial Unicode.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


FONT_TINY = _font(22)
FONT_SMALL = _font(26)
FONT_CHIP = _font(28)
FONT_BODY = _font(34)
FONT_TITLE = _font(48, bold=True)
FONT_HUGE = _font(64, bold=True)


def clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(value, hi))


def ease_out(t: float) -> float:
    t = clamp(t)
    return 1 - (1 - t) ** 3


def ease_in_out(t: float) -> float:
    t = clamp(t)
    return t * t * (3 - 2 * t)


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def text_size(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont) -> tuple[int, int]:
    box = draw.textbbox((0, 0), text, font=font)
    return box[2] - box[0], box[3] - box[1]


def fit_font(text: str, start: int, max_width: int, *, bold: bool = True) -> ImageFont.FreeTypeFont:
    dummy = Image.new("RGBA", (10, 10))
    draw = ImageDraw.Draw(dummy)
    size = start
    while size >= 24:
        font = _font(size, bold=bold)
        if text_size(draw, text, font)[0] <= max_width:
            return font
        size -= 2
    return _font(24, bold=bold)


def rr(draw: ImageDraw.ImageDraw, xy: tuple[float, float, float, float], radius: int, fill, outline=None, width: int = 1) -> None:
    draw.rounded_rectangle(tuple(int(v) for v in xy), radius=radius, fill=fill, outline=outline, width=width)


def line(draw: ImageDraw.ImageDraw, points, fill, width: int = 2) -> None:
    draw.line([(int(x), int(y)) for x, y in points], fill=fill, width=width)


def alpha(color: tuple[int, int, int], a: int) -> tuple[int, int, int, int]:
    return (*color, a)


def draw_background(draw: ImageDraw.ImageDraw, t: float) -> None:
    draw.rectangle((0, 0, W, H), fill=BG)
    for i in range(18):
        y = int((i * 74 + t * 18) % H)
        col = (18, 25, 35) if i % 2 else (14, 20, 30)
        draw.line((0, y, W, y - 160), fill=col, width=1)
    for x in range(-120, W + 120, 120):
        offset = int((t * 10) % 120)
        draw.line((x + offset, 0, x - 180 + offset, H), fill=(13, 20, 30), width=1)


def draw_top_bar(draw: ImageDraw.ImageDraw, progress: float, beat: Beat, local: float) -> None:
    rr(draw, (34, 34, W - 34, 100), 18, (13, 17, 24, 225), (255, 255, 255, 25), 1)
    draw.text((56, 55), "PIPI 前沿观察", font=FONT_SMALL, fill=INK)
    draw.text((W - 250, 58), beat.eyebrow, font=FONT_TINY, fill=CYAN)
    draw.rectangle((34, 108, W - 34, 116), fill=(31, 38, 50))
    draw.rectangle((34, 108, int(34 + (W - 68) * progress), 116), fill=YELLOW)
    cursor_x = int(34 + (W - 68) * progress)
    draw.rectangle((cursor_x - 4, 104, cursor_x + 4, 120), fill=INK)
    if local < 0.18:
        draw.rectangle((0, 0, W, H), outline=alpha(YELLOW, int(150 * (1 - local / 0.18))), width=8)


def draw_title_block(draw: ImageDraw.ImageDraw, beat: Beat, local: float) -> None:
    x = lerp(-40, 44, ease_out(local / 0.24))
    y = 142
    rr(draw, (x, y, W - 44, y + 196), 24, (13, 17, 24, 230), (255, 255, 255, 32), 2)
    draw.rectangle((int(x), y, int(x + 12), y + 196), fill=CYAN)
    draw.text((x + 36, y + 24), beat.eyebrow, font=FONT_SMALL, fill=YELLOW)
    title_font = fit_font(beat.title, 50, W - 140)
    draw.text((x + 36, y + 70), beat.title, font=title_font, fill=INK)
    draw.text((x + 36, y + 136), beat.subtitle, font=FONT_BODY, fill=MUTED)


def draw_chips(draw: ImageDraw.ImageDraw, beat: Beat, local: float) -> None:
    y = 1040
    for idx, chip in enumerate(beat.chips):
        delay = idx * 0.08
        p = ease_out((local - delay) / 0.32)
        x = lerp(W + 40, 46 + idx * 8, p)
        tw, _ = text_size(draw, chip, FONT_CHIP)
        rr(draw, (x, y + idx * 64, x + tw + 42, y + idx * 64 + 48), 16, (0, 0, 0, 170), alpha(CYAN, 90), 2)
        draw.text((x + 21, y + idx * 64 + 9), chip, font=FONT_CHIP, fill=INK)


def draw_node(draw: ImageDraw.ImageDraw, xy: tuple[float, float], label: str, color: tuple[int, int, int], pulse: float) -> None:
    x, y = xy
    r = 28 + 4 * math.sin(pulse * math.tau)
    draw.ellipse((x - r, y - r, x + r, y + r), fill=alpha(color, 42), outline=alpha(color, 160), width=3)
    draw.ellipse((x - 9, y - 9, x + 9, y + 9), fill=color)
    tw, _ = text_size(draw, label, FONT_TINY)
    rr(draw, (x - tw / 2 - 14, y + 34, x + tw / 2 + 14, y + 64), 10, (0, 0, 0, 140))
    draw.text((x - tw / 2, y + 39), label, font=FONT_TINY, fill=INK)


def draw_network_scene(draw: ImageDraw.ImageDraw, local: float, t: float) -> None:
    rr(draw, (58, 420, W - 58, 570), 24, PANEL, alpha(CYAN, 46), 2)
    draw.text((88, 450), "CHATBOX", font=FONT_SMALL, fill=MUTED)
    rr(draw, (88, 492, 290, 532), 18, (27, 34, 45), alpha(MUTED, 70), 1)
    draw.text((118, 500), "prompt in", font=FONT_TINY, fill=MUTED)
    p = ease_out(local / 0.55)
    center = (W / 2, 710)
    nodes = [
        (lerp(190, 190, p), lerp(510, 720, p), "agent"),
        (lerp(220, 325, p), lerp(512, 650, p), "code"),
        (lerp(250, 500, p), lerp(515, 725, p), "cloud"),
        (lerp(220, 388, p), lerp(520, 815, p), "flow"),
        (lerp(210, 545, p), lerp(500, 835, p), "ops"),
    ]
    for i, node in enumerate(nodes):
        line(draw, [center, node[:2]], alpha(CYAN if i % 2 else YELLOW, int(70 + 120 * p)), 3)
    rr(draw, (120, 650, 600, 894), 28, (10, 15, 23, 180), alpha(CYAN, 38), 2)
    for i, (x, y, label) in enumerate(nodes):
        draw_node(draw, (x, y), label, CYAN if i % 2 else YELLOW, t + i * 0.13)
    draw.text((124, 910), "聊天框退场，节点接入代码 / 云 / 流程", font=FONT_SMALL, fill=YELLOW)


def draw_handoff_scene(draw: ImageDraw.ImageDraw, local: float, t: float) -> None:
    nodes = [(150, 620, "Agent A"), (360, 555, "Tool"), (560, 635, "Data"), (405, 835, "Agent B"), (180, 880, "Task")]
    for a, b in ((0, 1), (1, 2), (2, 3), (0, 4), (4, 3)):
        line(draw, [nodes[a][:2], nodes[b][:2]], alpha(CYAN, 130), 4)
    path = [nodes[0][:2], nodes[1][:2], nodes[2][:2], nodes[3][:2]]
    phase = (local * 1.5) % 1.0
    seg = min(2, int(phase * 3))
    sub = phase * 3 - seg
    sx, sy = path[seg]
    ex, ey = path[seg + 1]
    token = (lerp(sx, ex, ease_in_out(sub)), lerp(sy, ey, ease_in_out(sub)))
    for i, (x, y, label) in enumerate(nodes):
        draw_node(draw, (x, y), label, BLUE if "Agent" in label else CYAN, t + i * 0.09)
    draw.ellipse((token[0] - 18, token[1] - 18, token[0] + 18, token[1] + 18), fill=YELLOW, outline=INK, width=3)
    rr(draw, (92, 945, W - 92, 1008), 20, (0, 0, 0, 170), alpha(YELLOW, 90), 2)
    draw.text((120, 962), "任务 token 在代理、工具、数据之间流动", font=FONT_BODY, fill=INK)


def draw_compare_scene(draw: ImageDraw.ImageDraw, local: float, t: float) -> None:
    dim = int(160 * ease_out(local / 0.6))
    rr(draw, (48, 500, 334, 900), 26, (22, 23, 30, 205), alpha(RED, 80), 2)
    rr(draw, (386, 500, W - 48, 900), 26, (12, 24, 25, 225), alpha(CYAN, 110), 3)
    draw.text((76, 530), "参数榜", font=FONT_BODY, fill=alpha(INK, max(80, 255 - dim)))
    draw.text((414, 530), "真实工作流", font=FONT_BODY, fill=INK)
    for i in range(5):
        h = 70 + i * 22
        draw.rectangle((88 + i * 38, 820 - h, 114 + i * 38, 820), fill=alpha(RED, max(38, 150 - dim)))
    for i in range(4):
        y = 630 + i * 58
        line(draw, [(430, y), (610, y + 18)], alpha(CYAN, 170), 5)
        draw.ellipse((420, y - 12, 444, y + 12), fill=CYAN)
        draw.ellipse((602, y + 6, 626, y + 30), fill=YELLOW)
    glow = int(60 + 80 * math.sin(t * math.tau))
    draw.rectangle((386, 500, W - 48, 900), outline=alpha(CYAN, 110 + glow // 4), width=4)
    rr(draw, (88, 938, W - 88, 1006), 20, (0, 0, 0, 185), alpha(CYAN, 100), 2)
    draw.text((126, 956), "右侧流程变亮：能接进业务才是胜负手", font=FONT_BODY, fill=INK)


def current_beat(t: float) -> tuple[Beat, float, float]:
    for beat in BEATS:
        if beat.start <= t < beat.end:
            return beat, (t - beat.start) / (beat.end - beat.start), (t - beat.start)
    beat = BEATS[-1]
    return beat, 1.0, beat.end - beat.start


def render_frame(t: float, total_duration: float) -> Image.Image:
    img = Image.new("RGBA", (W, H), (*BG, 255))
    draw = ImageDraw.Draw(img)
    beat, local_norm, local_time = current_beat(t)
    progress = clamp(t / total_duration)
    draw_background(draw, t)
    draw_top_bar(draw, progress, beat, local_norm)
    draw_title_block(draw, beat, local_norm)
    if beat.kind == "network":
        draw_network_scene(draw, local_time, t)
    elif beat.kind == "handoff":
        draw_handoff_scene(draw, local_time, t)
    else:
        draw_compare_scene(draw, local_time, t)
    draw_chips(draw, beat, local_norm)
    # A few frame-synchronous editorial ticks.
    if int(t * FPS) % 18 < 3:
        draw.rectangle((0, 360, W, 364), fill=alpha(YELLOW, 90))
    vignette = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    vd = ImageDraw.Draw(vignette)
    vd.rectangle((0, 0, W, 120), fill=(0, 0, 0, 70))
    vd.rectangle((0, H - 180, W, H), fill=(0, 0, 0, 85))
    return Image.alpha_composite(img, vignette).convert("RGB")


def render_demo(out_path: Path, frames_dir: Path, *, duration: float = DEFAULT_DURATION, keep_frames: bool = False) -> None:
    frames_dir.mkdir(parents=True, exist_ok=True)
    total_frames = int(round(duration * FPS))
    for frame in range(total_frames):
        img = render_frame(frame / FPS, duration)
        img.save(frames_dir / f"frame_{frame:05d}.png")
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
    subprocess.run(cmd, check=True)
    if not keep_frames:
        for path in frames_dir.glob("frame_*.png"):
            path.unlink()
        try:
            frames_dir.rmdir()
        except OSError:
            pass


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="data/tmp/frontier_editorial_demo/frontier_editorial_demo.mp4")
    parser.add_argument("--duration", type=float, default=DEFAULT_DURATION)
    parser.add_argument("--keep-frames", action="store_true")
    args = parser.parse_args()

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    frames_dir = out_path.with_suffix(".frames")
    render_demo(out_path, frames_dir, duration=args.duration, keep_frames=args.keep_frames)
    print(out_path.resolve())


if __name__ == "__main__":
    main()
