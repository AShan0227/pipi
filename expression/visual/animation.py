"""Animation 视觉引擎 - matplotlib 动态数据可视化

适合：数据/榜单/对比/数字/时间线
- 动画条形图（bar race）
- 数字翻滚 counter
- 折线图增长
- 对比表 side-by-side
- Pie 切片旋入

输入：visual_prompt 含数据（JSON 或语义描述），由 director 给出
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

_mpl_cache = Path(os.getenv("MPLCONFIGDIR", os.getenv("TMPDIR", "/tmp") + "/pipi-matplotlib"))
_mpl_cache.mkdir(parents=True, exist_ok=True)
os.environ.setdefault("MPLCONFIGDIR", str(_mpl_cache))

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib import animation as mpl_animation
from matplotlib import font_manager

from core.state import PipiState, Shot

# 注册中文字体
_CN_FONTS = [
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
]
_CN_FONT_PROP = None
for f in _CN_FONTS:
    if Path(f).exists():
        font_manager.fontManager.addfont(f)
        _CN_FONT_PROP = font_manager.FontProperties(fname=f)
        break
plt.rcParams["font.family"] = ["Hiragino Sans GB", "Heiti TC", "Arial Unicode MS", "sans-serif"]
plt.rcParams["font.sans-serif"] = ["Hiragino Sans GB", "Heiti TC", "Arial Unicode MS"]
plt.rcParams["axes.unicode_minus"] = False


def _font_kwargs() -> dict:
    return {"fontproperties": _CN_FONT_PROP} if _CN_FONT_PROP else {}


def _hex(c: str) -> tuple:
    c = c.lstrip("#")
    if len(c) == 6:
        return tuple(int(c[i:i+2], 16) / 255 for i in (0, 2, 4))
    return (1, 1, 1)


def _theme(brand: dict) -> dict:
    colors = brand.get("visual_brand", {}).get("colors", {})
    return {
        "bg": _hex(colors.get("bg_dark", "#0A0A0A")),
        "primary": _hex(colors.get("primary", "#FF3B30")),
        "accent": _hex(colors.get("accent", "#FFD60A")),
        "text": _hex(colors.get("text", "#FFFFFF")),
        "speaker_a": _hex(colors.get("speaker_a", "#2DD4BF")),
        "speaker_b": _hex(colors.get("speaker_b", "#FBBF24")),
    }


def _compact_unit(unit: str) -> str:
    unit = str(unit or "")
    # Long units belong in the title/label. Repeating them after every bar
    # tends to clip at the right edge on 9:16 frames.
    return unit if len(unit) <= 4 else ""


def _weighted_text_len(text: str) -> float:
    total = 0.0
    for ch in str(text or ""):
        if "\u4e00" <= ch <= "\u9fff":
            total += 1.0
        elif ch.isdigit():
            total += 0.56
        elif ch in ",.，. ":
            total += 0.24
        else:
            total += 0.62
    return max(1.0, total)


def _counter_font_size(display_text: str, *, width: int) -> int:
    # Keep the largest number inside the fixed PIPI frame after the layout pass.
    budget = width * 0.54
    return max(82, min(138, int(budget / _weighted_text_len(display_text) * 1.18)))


def _wrap_compare_label(label: str, *, max_chars: int = 8) -> str:
    text = str(label or "").strip()
    if len(text) <= max_chars:
        return text
    # Mixed product+Chinese labels look better split after the product token.
    match = re.match(r"([A-Za-z0-9.+_-]{2,})([\u4e00-\u9fff].+)", text)
    if match and len(match.group(2)) <= max_chars:
        return f"{match.group(1)}\n{match.group(2)}"
    parts = re.split(r"[\s/｜|]+", text)
    if len(parts) >= 2 and all(parts):
        lines: list[str] = []
        cur = ""
        for part in parts:
            if len(cur + part) <= max_chars:
                cur = f"{cur} {part}".strip()
            else:
                if cur:
                    lines.append(cur)
                cur = part
        if cur:
            lines.append(cur)
        return "\n".join(lines[:2])
    return f"{text[:max_chars]}\n{text[max_chars:max_chars * 2]}"


def _compare_label_font(label_a: str, label_b: str) -> int:
    longest = max(_weighted_text_len(label_a), _weighted_text_len(label_b))
    if longest > 14:
        return 20
    if longest > 10:
        return 22
    return 25


def _wrap_bar_label(label: str, *, max_chars: int = 10) -> str:
    text = str(label or "").strip()
    if len(text) <= max_chars:
        return text
    parts = re.split(r"[\s/｜|_-]+", text)
    if len(parts) >= 2 and all(parts):
        lines: list[str] = []
        cur = ""
        for part in parts:
            if len((cur + part).strip()) <= max_chars:
                cur = f"{cur} {part}".strip()
            else:
                if cur:
                    lines.append(cur)
                cur = part[:max_chars]
        if cur:
            lines.append(cur)
        return "\n".join(lines[:2])
    return f"{text[:max_chars]}\n{text[max_chars:max_chars * 2]}"


def _bar_label_font(names: list[str]) -> int:
    longest = max((_weighted_text_len(n) for n in names), default=1.0)
    if longest > 18:
        return 19
    if longest > 13:
        return 22
    return 26


# ============== 数据解析 ==============

def _parse_data(prompt: str) -> dict | None:
    """从 visual_prompt 抽数据
    支持：
    - 'GPT-5: 80%, Claude: 87%, Gemini: 75%'
    - 'OpenAI 估值 5000 亿，Anthropic 1500 亿，xAI 200 亿'
    - JSON: {"chart": "bar", "data": {"A": 80, "B": 87}}
    """
    if not prompt:
        return None

    # JSON
    try:
        if prompt.strip().startswith("{"):
            return json.loads(prompt)
    except Exception:
        pass

    # 抽 'name: number%' 模式
    pattern = r"([A-Za-z\u4e00-\u9fa5][A-Za-z0-9\u4e00-\u9fa5\-\.]{0,15})[\s:：]+(\d+(?:\.\d+)?)\s*[%％亿万千万亿]?"
    matches = re.findall(pattern, prompt)
    if len(matches) >= 2:
        # 启发式：是否带 % → bar；否则 → bar with units
        has_pct = "%" in prompt or "％" in prompt
        return {
            "chart": "bar",
            "title": "",
            "unit": "%" if has_pct else "",
            "data": {name.strip(): float(val) for name, val in matches[:6]},
        }
    return None


# ============== 动画类型 ==============

def _render_bar_race(data: dict, theme: dict, out_path: Path,
                    duration: float, width: int, height: int, fps: int) -> bool:
    """条形图增长动画"""
    items = list(data.get("data", {}).items())
    title = data.get("title", "")
    unit = _compact_unit(data.get("unit", ""))
    if len(items) < 2:
        return False

    names = [str(k) for k, _ in items]
    values = []
    for _, v in items:
        try:
            values.append(float(v))
        except (TypeError, ValueError):
            values.append(0.0)
    n_items = len(items)

    fig_w, fig_h = width / 100, height / 100
    fig, ax = plt.subplots(figsize=(fig_w, fig_h), dpi=100)
    fig.patch.set_facecolor(theme["bg"])
    ax.set_facecolor(theme["bg"])

    # 配色：从 primary 到 accent 渐变
    colors_map = [theme["primary"], theme["accent"], theme["speaker_a"], theme["speaker_b"], (0.5, 0.7, 1.0), (0.9, 0.5, 0.9)]

    total_frames = int(duration * fps)
    max_value = max(values) or 1.0
    bars = ax.barh(range(n_items), [0] * n_items, color=colors_map[:n_items], edgecolor="none", height=0.58)
    ax.set_yticks(range(n_items))
    ax.set_yticklabels([])
    ax.set_xticks([])
    ax.tick_params(axis="y", length=0)
    ax.tick_params(axis="x", length=0)
    ax.set_xlim(-max_value * 0.22, max_value * 1.28)
    ax.set_ylim(-0.5, n_items - 0.5)
    for spine in ax.spines.values():
        spine.set_visible(False)
    if title:
        ax.set_title(title, color=theme["text"], fontsize=34, fontweight="bold", pad=18, **_font_kwargs())
    ax.invert_yaxis()
    fig.subplots_adjust(left=0.16, right=0.88, top=0.70, bottom=0.24)

    label_font = _bar_label_font(names)
    name_labels = [
        ax.text(-max_value * 0.19, i, _wrap_bar_label(name), color=theme["text"],
                fontsize=label_font, fontweight="bold", va="center", ha="left",
                linespacing=1.05, **_font_kwargs())
        for i, name in enumerate(names)
    ]
    text_labels = [
        ax.text(0, i, "", color=theme["text"], fontsize=22, fontweight="bold",
                va="center", ha="left", **_font_kwargs())
        for i in range(n_items)
    ]

    # 增长动画（前 70% 时间）+ 保持（后 30%）
    grow_frames = int(total_frames * 0.7)

    def update(frame):
        if frame < grow_frames:
            progress = frame / grow_frames
            # 缓动函数 - ease out cubic
            eased = 1 - (1 - progress) ** 3
        else:
            eased = 1.0
        for i, (bar, val, label) in enumerate(zip(bars, values, text_labels)):
            cur_val = val * eased
            bar.set_width(cur_val)
            label.set_x(min(cur_val + max_value * 0.02, max_value * 1.13))
            if eased > 0.05:
                disp = f"{cur_val:.1f}{unit}" if unit == "%" else f"{cur_val:.0f}{unit}"
                label.set_text(disp)
        return list(bars) + name_labels + text_labels

    anim = mpl_animation.FuncAnimation(fig, update, frames=total_frames, interval=1000/fps, blit=False)
    anim.save(str(out_path), writer="ffmpeg", fps=fps,
              extra_args=["-pix_fmt", "yuv420p", "-vcodec", "libx264"],
              savefig_kwargs={"facecolor": theme["bg"]})
    plt.close(fig)
    return True


def _render_counter(data: dict, theme: dict, out_path: Path,
                   duration: float, width: int, height: int, fps: int) -> bool:
    """大数字翻滚 - 适合"4000 亿"这种爆点数据"""
    target = data.get("target", 0)
    label = data.get("label", "")
    unit = data.get("unit", "")
    prefix = data.get("prefix", "")
    if target == 0 and "data" in data and data["data"]:
        target = list(data["data"].values())[0]
        label = list(data["data"].keys())[0]
    try:
        target = float(target)
    except (TypeError, ValueError):
        target = 0.0

    fig, ax = plt.subplots(figsize=(width/100, height/100), dpi=100)
    fig.patch.set_facecolor(theme["bg"])
    ax.set_facecolor(theme["bg"])
    ax.axis("off")

    def display_for(value: float) -> str:
        if isinstance(target, int) or (target == int(target)):
            return f"{prefix}{int(value):,}{unit}"
        return f"{prefix}{value:.1f}{unit}"

    final_display = display_for(target)
    big_font_size = _counter_font_size(final_display, width=width)
    big_text = ax.text(0.5, 0.55, "0", color=theme["accent"],
                       fontsize=big_font_size, fontweight="bold",
                       ha="center", va="center", transform=ax.transAxes, **_font_kwargs())
    label_text = ax.text(0.5, 0.30, label, color=theme["text"],
                         fontsize=36, fontweight="bold",
                         ha="center", va="center", transform=ax.transAxes, **_font_kwargs())

    total_frames = int(duration * fps)
    grow = int(total_frames * 0.6)

    def update(frame):
        if frame < grow:
            progress = frame / grow
            eased = 1 - (1 - progress) ** 4
        else:
            eased = 1.0
        cur = target * eased
        big_text.set_text(display_for(cur))
        return [big_text, label_text]

    anim = mpl_animation.FuncAnimation(fig, update, frames=total_frames, interval=1000/fps, blit=False)
    anim.save(str(out_path), writer="ffmpeg", fps=fps,
              extra_args=["-pix_fmt", "yuv420p", "-vcodec", "libx264"],
              savefig_kwargs={"facecolor": theme["bg"]})
    plt.close(fig)
    return True


def _format_fact_value(value: float, unit: str) -> str:
    unit = {
        "次对比": "次",
        "次比较": "次",
        "次分析": "次",
        "次评测": "次",
        "comparisons": "次",
        "comparison": "次",
        "models": "个",
        "model": "个",
        "languages": "种",
        "language": "种",
    }.get(str(unit or ""), str(unit or ""))
    if value >= 1000:
        number = f"{int(round(value)):,}"
    elif value == int(value):
        number = f"{int(value)}"
    else:
        number = f"{value:.1f}"
    return f"{number}{unit}"


def _fact_value_font(display_text: str, *, width: int, columns: int) -> int:
    budget = width * (0.27 if columns == 2 else 0.48)
    return max(38, min(78, int(budget / _weighted_text_len(display_text) * 0.98)))


def _render_fact_grid(data: dict, theme: dict, out_path: Path,
                      duration: float, width: int, height: int, fps: int) -> bool:
    """Animated fact chips for non-comparable numeric facts."""
    raw_facts = data.get("facts") or []
    if not raw_facts and isinstance(data.get("data"), dict):
        raw_facts = [
            {"label": key, "value": value, "unit": data.get("unit", "")}
            for key, value in data.get("data", {}).items()
        ]
    facts = []
    for item in raw_facts[:4]:
        if not isinstance(item, dict):
            continue
        try:
            value = float(item.get("value") or item.get("target") or 0)
        except (TypeError, ValueError):
            value = 0.0
        if value <= 0:
            continue
        facts.append(
            {
                "label": str(item.get("label") or item.get("name") or "关键数字")[:12],
                "value": value,
                "unit": str(item.get("unit") or ""),
            }
        )
    if len(facts) < 2:
        return False

    fig, ax = plt.subplots(figsize=(width / 100, height / 100), dpi=100)
    fig.patch.set_facecolor(theme["bg"])
    ax.set_facecolor(theme["bg"])
    ax.axis("off")

    title = str(data.get("title") or "关键数字")[:20]
    ax.text(
        0.5,
        0.76,
        title,
        color=theme["text"],
        fontsize=42,
        fontweight="bold",
        ha="center",
        va="center",
        transform=ax.transAxes,
        **_font_kwargs(),
    )

    columns = 2 if len(facts) > 2 else 1
    rows = 2 if columns == 2 else len(facts)
    box_w = 0.36 if columns == 2 else 0.68
    box_h = 0.18 if columns == 2 else 0.16
    x0s = [0.10, 0.54] if columns == 2 else [0.16]
    y_start = 0.56 if rows == 2 else 0.54
    y_gap = 0.23 if columns == 2 else 0.20
    colors = [theme["primary"], theme["accent"], theme["speaker_a"], theme["speaker_b"]]

    boxes = []
    value_texts = []
    label_texts = []
    for idx, fact in enumerate(facts):
        col = idx % columns
        row = idx // columns
        x = x0s[col]
        y = y_start - row * y_gap
        color = colors[idx % len(colors)]
        rect = plt.Rectangle(
            (x, y),
            box_w,
            box_h,
            transform=ax.transAxes,
            facecolor=(0.06, 0.08, 0.11),
            edgecolor=color,
            linewidth=3,
            alpha=0.95,
        )
        ax.add_patch(rect)
        boxes.append(rect)
        display = _format_fact_value(fact["value"], fact["unit"])
        value_font = _fact_value_font(display, width=width, columns=columns)
        value_texts.append(
            ax.text(
                x + box_w / 2,
                y + box_h * 0.58,
                "0",
                color=theme["text"],
                fontsize=value_font,
                fontweight="bold",
                ha="center",
                va="center",
                transform=ax.transAxes,
                **_font_kwargs(),
            )
        )
        label_texts.append(
            ax.text(
                x + box_w / 2,
                y + box_h * 0.23,
                fact["label"],
                color=color,
                fontsize=25,
                fontweight="bold",
                ha="center",
                va="center",
                transform=ax.transAxes,
                **_font_kwargs(),
            )
        )

    total_frames = max(1, int(duration * fps))
    grow = max(1, int(total_frames * 0.65))

    def update(frame):
        progress = min(1.0, frame / grow)
        eased = 1 - (1 - progress) ** 3
        artists = [*boxes, *value_texts, *label_texts]
        for idx, (fact, value_text, box, label_text) in enumerate(zip(facts, value_texts, boxes, label_texts)):
            local = max(0.0, min(1.0, eased * 1.15 - idx * 0.08))
            cur = fact["value"] * local
            value_text.set_text(_format_fact_value(cur, fact["unit"]))
            box.set_alpha(0.45 + local * 0.50)
            label_text.set_alpha(0.55 + local * 0.45)
            value_text.set_alpha(0.65 + local * 0.35)
        return artists

    anim = mpl_animation.FuncAnimation(fig, update, frames=total_frames, interval=1000 / fps, blit=False)
    anim.save(
        str(out_path),
        writer="ffmpeg",
        fps=fps,
        extra_args=["-pix_fmt", "yuv420p", "-vcodec", "libx264"],
        savefig_kwargs={"facecolor": theme["bg"]},
    )
    plt.close(fig)
    return True


def _render_compare(data: dict, theme: dict, out_path: Path,
                   duration: float, width: int, height: int, fps: int) -> bool:
    """两边对比卡 - VS 形式"""
    items = list(data.get("data", {}).items())
    if len(items) != 2:
        return _render_bar_race(data, theme, out_path, duration, width, height, fps)

    fig, ax = plt.subplots(figsize=(width/100, height/100), dpi=100)
    fig.patch.set_facecolor(theme["bg"])
    ax.set_facecolor(theme["bg"])
    ax.axis("off")

    name_a, val_a_raw = items[0]
    name_b, val_b_raw = items[1]
    try:
        val_a = float(val_a_raw)
    except (TypeError, ValueError):
        val_a = 0.0
    try:
        val_b = float(val_b_raw)
    except (TypeError, ValueError):
        val_b = 0.0
    name_a = str(name_a)
    name_b = str(name_b)
    unit = _compact_unit(data.get("unit", ""))

    title = str(data.get("title") or "关键对比")[:30]
    ax.text(0.5, 0.76, title, color=theme["text"],
            fontsize=42, fontweight="bold", ha="center", va="center",
            transform=ax.transAxes, **_font_kwargs())

    # Use fixed panels instead of free-floating huge text. The previous layout
    # allowed long labels and values to collide after the show-frame crop.
    panel_w = 0.32
    panel_h = 0.34
    panel_y = 0.30
    panels = [(0.08, panel_y, theme["speaker_a"]), (0.60, panel_y, theme["speaker_b"])]
    for x, y, color in panels:
        rect = plt.Rectangle(
            (x, y),
            panel_w,
            panel_h,
            transform=ax.transAxes,
            facecolor=(0.06, 0.08, 0.11),
            edgecolor=color,
            linewidth=3,
            alpha=0.96,
        )
        ax.add_patch(rect)

    def clean_name(value: str) -> str:
        return value.replace("models", "模型").replace("model", "模型")[:18]

    label_a = _wrap_compare_label(clean_name(name_a))
    label_b = _wrap_compare_label(clean_name(name_b))
    name_font = _compare_label_font(label_a, label_b)
    value_font = 76 if unit else 88
    unit_font = 28

    left_x = 0.24
    right_x = 0.76

    text_name_a = ax.text(left_x, 0.56, label_a, color=theme["speaker_a"],
                          fontsize=name_font, fontweight="bold", ha="center", va="center",
                          linespacing=1.05,
                          transform=ax.transAxes, **_font_kwargs())
    text_val_a = ax.text(left_x, 0.44, "0", color=theme["text"],
                         fontsize=value_font, fontweight="bold", ha="center", va="center",
                         transform=ax.transAxes, **_font_kwargs())
    unit_a = ax.text(left_x, 0.36, unit, color=theme["text"], alpha=0.72,
                     fontsize=unit_font, ha="center", va="center",
                     transform=ax.transAxes, **_font_kwargs())

    text_name_b = ax.text(right_x, 0.56, label_b, color=theme["speaker_b"],
                          fontsize=name_font, fontweight="bold", ha="center", va="center",
                          linespacing=1.05,
                          transform=ax.transAxes, **_font_kwargs())
    text_val_b = ax.text(right_x, 0.44, "0", color=theme["text"],
                         fontsize=value_font, fontweight="bold", ha="center", va="center",
                         transform=ax.transAxes, **_font_kwargs())
    unit_b = ax.text(right_x, 0.36, unit, color=theme["text"], alpha=0.72,
                     fontsize=unit_font, ha="center", va="center",
                     transform=ax.transAxes, **_font_kwargs())

    ax.text(0.5, 0.47, "VS", color=theme["primary"],
            fontsize=36, fontweight="bold", ha="center", va="center",
            bbox={"boxstyle": "round,pad=0.24", "facecolor": theme["bg"], "edgecolor": theme["primary"], "linewidth": 2},
            transform=ax.transAxes, **_font_kwargs())

    total_frames = int(duration * fps)
    grow = int(total_frames * 0.6)

    def update(frame):
        if frame < grow:
            progress = frame / grow
            eased = 1 - (1 - progress) ** 3
        else:
            eased = 1.0
        a = val_a * eased
        b = val_b * eased
        text_val_a.set_text(f"{a:.1f}" if "." in str(val_a) else f"{a:.0f}")
        text_val_b.set_text(f"{b:.1f}" if "." in str(val_b) else f"{b:.0f}")
        return [text_name_a, text_name_b, text_val_a, text_val_b, unit_a, unit_b]

    anim = mpl_animation.FuncAnimation(fig, update, frames=total_frames, interval=1000/fps, blit=False)
    anim.save(str(out_path), writer="ffmpeg", fps=fps,
              extra_args=["-pix_fmt", "yuv420p", "-vcodec", "libx264"],
              savefig_kwargs={"facecolor": theme["bg"]})
    plt.close(fig)
    return True


def _render_timeline(data: dict, theme: dict, out_path: Path,
                     duration: float, width: int, height: int, fps: int) -> bool:
    """Vertical timeline for list-shaped event data."""
    raw_items = data.get("data") or data.get("events") or []
    if isinstance(raw_items, dict):
        raw_items = [{"year": k, "event": v} for k, v in raw_items.items()]
    if not isinstance(raw_items, list) or not raw_items:
        return False

    events: list[tuple[str, str]] = []
    for item in raw_items[:6]:
        if isinstance(item, dict):
            when = item.get("year") or item.get("date") or item.get("time") or item.get("label") or ""
            event = item.get("event") or item.get("text") or item.get("title") or item.get("summary") or ""
        else:
            when = ""
            event = str(item)
        event = str(event).strip()
        if event:
            events.append((str(when).strip(), event))
    if not events:
        return False

    fig, ax = plt.subplots(figsize=(width/100, height/100), dpi=100)
    fig.patch.set_facecolor(theme["bg"])
    ax.set_facecolor(theme["bg"])
    ax.axis("off")

    title = data.get("title") or "关键时间线"
    ax.text(0.5, 0.76, title, color=theme["text"],
            fontsize=44, fontweight="bold", ha="center", va="center",
            transform=ax.transAxes, **_font_kwargs())

    x = 0.22
    y_top = 0.66
    y_bottom = 0.24
    ys = np.linspace(y_top, y_bottom, len(events))
    line, = ax.plot([x, x], [y_top, y_bottom], color=theme["primary"], linewidth=6,
                    solid_capstyle="round", transform=ax.transAxes)
    dots = []
    labels = []
    for idx, ((when, event), y) in enumerate(zip(events, ys)):
        dot = ax.scatter([x], [y], s=360, color=theme["accent"],
                         edgecolor=theme["text"], linewidth=2,
                         transform=ax.transAxes, zorder=3)
        dots.append(dot)
        labels.append(ax.text(x + 0.08, y + 0.025, when, color=theme["accent"],
                              fontsize=30, fontweight="bold", ha="left", va="center",
                              transform=ax.transAxes, **_font_kwargs()))
        labels.append(ax.text(x + 0.08, y - 0.025, event[:28], color=theme["text"],
                              fontsize=34, fontweight="bold", ha="left", va="center",
                              transform=ax.transAxes, **_font_kwargs()))

    total_frames = max(1, int(duration * fps))

    def update(frame):
        progress = min(1.0, frame / max(total_frames * 0.65, 1))
        visible_count = int(np.ceil(progress * len(events)))
        line.set_alpha(min(1.0, progress * 1.3))
        for idx, dot in enumerate(dots):
            dot.set_alpha(1.0 if idx < visible_count else 0.15)
        for idx, label in enumerate(labels):
            event_idx = idx // 2
            label.set_alpha(1.0 if event_idx < visible_count else 0.2)
        return [line, *dots, *labels]

    anim = mpl_animation.FuncAnimation(fig, update, frames=total_frames, interval=1000/fps, blit=False)
    anim.save(str(out_path), writer="ffmpeg", fps=fps,
              extra_args=["-pix_fmt", "yuv420p", "-vcodec", "libx264"],
              savefig_kwargs={"facecolor": theme["bg"]})
    plt.close(fig)
    return True


# ============== 主入口 ==============

def render(shot: Shot, out_path: str, state: PipiState) -> str:
    sb = state.storyboard
    width, height = sb.resolution if sb else (1080, 1920)
    fps = sb.fps if sb else 30
    duration = max(shot.duration, 0.5)
    theme = _theme(state.brand)

    data = _parse_data(shot.visual_prompt or "") or _parse_data(shot.caption_overlay or "")
    if not data:
        # 没有可解析数据时，保持结构化卡片，不再回落到抽象 AI 图。
        from expression.visual.code_video import render as cv
        shot.asset_status = "ready_fallback_code_video"
        return cv(shot, out_path, state, force_fallback=True)

    chart = data.get("chart", "bar")
    out_p = Path(out_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)

    try:
        if chart == "counter":
            ok = _render_counter(data, theme, out_p, duration, width, height, fps)
        elif chart in {"fact_grid", "facts"}:
            ok = _render_fact_grid(data, theme, out_p, duration, width, height, fps)
        elif chart in {"timeline", "process"}:
            ok = _render_timeline(data, theme, out_p, duration, width, height, fps)
        elif isinstance(data.get("data"), list):
            ok = _render_timeline(data, theme, out_p, duration, width, height, fps)
        elif chart in ("compare", "vs"):
            ok = _render_compare(data, theme, out_p, duration, width, height, fps)
        else:
            ok = _render_bar_race(data, theme, out_p, duration, width, height, fps)
    except Exception as e:
        state.add_error(agent="visual", severity="warning",
                        message=f"animation 失败: {e}")
        ok = False

    if not ok:
        from expression.visual.code_video import render as cv
        shot.asset_status = "ready_fallback_code_video"
        return cv(shot, out_path, state, force_fallback=True)
    return out_path
