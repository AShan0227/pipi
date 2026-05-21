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
from matplotlib.patches import FancyBboxPatch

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


LABEL_TRANSLATIONS = {
    "government adoption": "政府采用",
    "community agent": "社区 Agent",
    "enterprise readiness": "企业准备度",
    "security confidence": "安全信任",
    "funding signal": "融资信号",
    "hiring pressure": "招聘压力",
    "gpu demand": "算力需求",
    "adoption pull": "企业采用",
    "anthropic growth": "Anthropic增长",
    "layoff pressure": "裁员压力",
    "huggingface/transformers": "Transformers",
    "huggingface transformers": "Transformers",
    "openai/codex": "OpenAI Codex",
    "ruvnet/ruflo": "Ruflo",
    "awesome-chatgpt-repos": "ChatGPT\nRepos",
    "awesome-chatgpt-repositories": "ChatGPT\nRepos",
}


def _clean_label(label: object, *, max_chars: int = 12) -> str:
    text = re.sub(r"\s+", " ", str(label or "").strip())
    text = LABEL_TRANSLATIONS.get(text.lower(), text)
    if text == str(label or "").strip() and re.search(r"[/_-]", text):
        text = re.sub(r"^awesome[-_]", "", text, flags=re.I)
        text = re.sub(r"[/_-]+", " ", text).strip()
    if _weighted_text_len(text) <= max_chars:
        return text
    wrapped = _wrap_timeline_text(text, max_chars=max(6, max_chars)).splitlines()
    return "\n".join(wrapped[:2])


def _clean_anim_title(title: object, *, fallback: str = "关键信号") -> str:
    text = re.sub(r"\s+", " ", str(title or "").strip()) or fallback
    text = re.sub(r"^(先看|再看|最后记住)[，,:：\s]*", "", text)
    text = re.sub(r"\s*/\s*", " ", text)
    text = re.sub(r"\b(stars|forks)\s*[.。…-]*\s*$", "", text, flags=re.I)
    text = re.sub(r"(\d+)\s+月\s+(\d+)\s+日", r"\1月\2日", text)
    text = re.sub(r"\bAI\s+热门", "AI热门", text, flags=re.I)
    text = re.sub(r"\s+", " ", text).strip(" ，,。…")
    lines = _wrap_timeline_text(text, max_chars=16).splitlines()[:2]
    return "\n".join(lines)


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


def _wrap_timeline_text(text: str, *, max_chars: int = 20) -> str:
    text = str(text or "").strip()
    if len(text) <= max_chars and _weighted_text_len(text) <= max_chars:
        return text
    parts = re.split(r"[\s/｜|]+", text)
    if len(parts) >= 2 and all(parts):
        lines: list[str] = []
        cur = ""
        for part in parts:
            trial = f"{cur} / {part}".strip(" /") if cur else part
            if _weighted_text_len(trial) <= max_chars:
                cur = trial
            else:
                if cur:
                    lines.append(cur)
                cur = part
        if cur:
            lines.append(cur)
        return "\n".join(lines[:2])
    return f"{text[:max_chars]}\n{text[max_chars:max_chars * 2]}"


def _timeline_event_font(events: list[str]) -> int:
    wrapped = [_wrap_timeline_text(text) for text in events]
    longest = max((_weighted_text_len(line) for text in wrapped for line in text.splitlines()), default=1.0)
    if any("\n" in text for text in wrapped):
        return 28 if longest <= 20 else 25
    if longest > 22:
        return 25
    if longest > 17:
        return 28
    return 32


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
    """Editorial meter bars for numeric comparisons.

    Keep this closer to a short-video motion graphic than a raw chart: thin
    rails, compact labels, and no giant saturated rectangles.
    """
    items = list(data.get("data", {}).items())[:4]
    title = str(data.get("title", "") or "关键数字")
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

    fig, ax = plt.subplots(figsize=(width / 100, height / 100), dpi=100)
    fig.patch.set_facecolor(theme["bg"])
    ax.set_facecolor(theme["bg"])
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    # Subtle grid texture so the animation feels integrated with the PIPI frame.
    for y in np.linspace(0.16, 0.84, 8):
        ax.plot([0.08, 0.92], [y, y], color=theme["text"], alpha=0.035, linewidth=1)
    for x in np.linspace(0.10, 0.90, 7):
        ax.plot([x, x], [0.14, 0.86], color=theme["speaker_a"], alpha=0.035, linewidth=1)

    colors_map = [theme["speaker_a"], theme["accent"], theme["primary"], theme["speaker_b"]]
    total_frames = max(1, int(duration * fps))
    max_value = max(values) or 1.0

    title_lines = _clean_anim_title(title, fallback="关键信号").splitlines()[:2]
    ax.text(
        0.12, 0.86, "\n".join(title_lines),
        color=theme["text"], fontsize=31 if len(title_lines) == 1 else 27,
        fontweight="bold", ha="left", va="top", linespacing=1.06,
        transform=ax.transAxes, **_font_kwargs(),
    )
    ax.plot([0.12, 0.58], [0.765, 0.765], color=theme["accent"], linewidth=4.5, solid_capstyle="round")

    row_ys = np.linspace(0.62, 0.32, n_items)
    bar_x = 0.41
    bar_w = 0.34
    bar_h = 0.028
    labels = []
    value_labels = []
    fills = []
    tracks = []
    for idx, (name, value, y) in enumerate(zip(names, values, row_ys)):
        color = colors_map[idx % len(colors_map)]
        label = _clean_label(name, max_chars=10)
        labels.append(
            ax.text(
                0.36, y, label,
                color=theme["text"], alpha=0.94, fontsize=max(17, min(22, _bar_label_font(names))),
                fontweight="bold", ha="right", va="center", linespacing=0.94,
                transform=ax.transAxes, **_font_kwargs(),
            )
        )
        track = FancyBboxPatch(
            (bar_x, y - bar_h / 2),
            bar_w,
            bar_h,
            boxstyle="round,pad=0.004,rounding_size=0.018",
            transform=ax.transAxes,
            facecolor=(1, 1, 1, 0.10),
            edgecolor=(1, 1, 1, 0.16),
            linewidth=1,
        )
        fill = FancyBboxPatch(
            (bar_x, y - bar_h / 2),
            0.002,
            bar_h,
            boxstyle="round,pad=0.004,rounding_size=0.018",
            transform=ax.transAxes,
            facecolor=color,
            edgecolor=color,
            linewidth=0,
            alpha=0.92,
        )
        ax.add_patch(track)
        ax.add_patch(fill)
        tracks.append(track)
        fills.append(fill)
        value_labels.append(
            ax.text(
                0.80, y, "",
                color=color, fontsize=27, fontweight="bold",
                ha="left", va="center", transform=ax.transAxes, **_font_kwargs(),
            )
        )

    grow_frames = max(1, int(total_frames * 0.68))

    def update(frame):
        if frame < grow_frames:
            progress = frame / grow_frames
            eased = 1 - (1 - progress) ** 3
        else:
            eased = 1.0
        for idx, (fill, val, label) in enumerate(zip(fills, values, value_labels)):
            local = max(0.0, min(1.0, eased * 1.12 - idx * 0.08))
            cur_val = val * local
            fill.set_width(max(0.002, bar_w * (cur_val / max_value)))
            if eased > 0.05:
                disp = f"{cur_val:.1f}{unit}" if unit == "%" else f"{cur_val:.0f}{unit}"
                label.set_text(disp)
                label.set_alpha(0.45 + 0.55 * local)
        return [*tracks, *fills, *labels, *value_labels]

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
    """Sequential signal stack for process/timeline facts."""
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
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    title = _clean_anim_title(data.get("title") or "关键时间线", fallback="关键时间线")
    ax.text(
        0.10, 0.84, title,
        color=theme["text"], fontsize=31 if "\n" in title else 35,
        fontweight="bold", ha="left", va="top",
        linespacing=1.06, transform=ax.transAxes, **_font_kwargs(),
    )
    ax.plot([0.10, 0.64], [0.762, 0.762], color=theme["accent"], linewidth=5, solid_capstyle="round")

    for y in np.linspace(0.18, 0.82, 6):
        ax.plot([0.08, 0.92], [y, y], color=theme["text"], alpha=0.035, linewidth=1)
    for x in np.linspace(0.14, 0.86, 5):
        ax.plot([x, x], [0.16, 0.80], color=theme["speaker_a"], alpha=0.03, linewidth=1)

    ys = np.linspace(0.63, 0.28, min(len(events), 4))
    events = events[:4]
    rail, = ax.plot([0.16, 0.16], [ys[0], ys[-1]], color=theme["text"], alpha=0.16, linewidth=4,
                    solid_capstyle="round", transform=ax.transAxes)
    dots = []
    cards = []
    labels = []
    event_font = _timeline_event_font([event for _, event in events])
    for idx, ((when, event), y) in enumerate(zip(events, ys)):
        color = [theme["accent"], theme["speaker_a"], theme["speaker_b"], theme["primary"]][idx % 4]
        dot = ax.scatter([0.16], [y], s=210, color=color,
                         edgecolor=theme["bg"], linewidth=2.5,
                         transform=ax.transAxes, zorder=3)
        dots.append(dot)
        when_text = _clean_label(when, max_chars=12) if when else ""
        event_text = _clean_label(event, max_chars=15)
        card = FancyBboxPatch(
            (0.22, y - 0.055), 0.64, 0.11,
            boxstyle="round,pad=0.018,rounding_size=0.028",
            transform=ax.transAxes,
            facecolor=(0.06, 0.08, 0.11, 0.80),
            edgecolor=(*color, 0.38),
            linewidth=1.6,
        )
        ax.add_patch(card)
        cards.append(card)
        if when_text:
            labels.append(ax.text(
                0.255, y + 0.022, when_text, color=color,
                fontsize=18 if "\n" in when_text else 21, fontweight="bold",
                ha="left", va="center", linespacing=1.0,
                transform=ax.transAxes, **_font_kwargs(),
            ))
        labels.append(ax.text(
            0.255, y - (0.020 if when_text else 0.0), event_text, color=theme["text"],
            fontsize=max(20, event_font - 6), fontweight="bold",
            ha="left", va="center", linespacing=1.02,
            transform=ax.transAxes, **_font_kwargs(),
        ))

    total_frames = max(1, int(duration * fps))

    def update(frame):
        progress = min(1.0, frame / max(total_frames * 0.65, 1))
        visible_count = int(np.ceil(progress * len(events)))
        rail.set_alpha(min(0.35, 0.08 + progress * 0.35))
        for idx, dot in enumerate(dots):
            dot.set_alpha(1.0 if idx < visible_count else 0.15)
        for idx, card in enumerate(cards):
            card.set_alpha(0.88 if idx < visible_count else 0.18)
        label_cursor = 0
        for event_idx, (when, _event) in enumerate(events):
            count = 2 if when else 1
            for label in labels[label_cursor:label_cursor + count]:
                label.set_alpha(1.0 if event_idx < visible_count else 0.18)
            label_cursor += count
        return [rail, *dots, *cards, *labels]

    anim = mpl_animation.FuncAnimation(fig, update, frames=total_frames, interval=1000/fps, blit=False)
    anim.save(str(out_path), writer="ffmpeg", fps=fps,
              extra_args=["-pix_fmt", "yuv420p", "-vcodec", "libx264"],
              savefig_kwargs={"facecolor": theme["bg"]})
    plt.close(fig)
    return True


def _render_market_squeeze(data: dict, theme: dict, out_path: Path,
                           duration: float, width: int, height: int, fps: int) -> bool:
    """Render a no-text rhythm bridge for abstract concepts.

    PIPI's evidence should come from real screenshots/video plus captions.
    When the director asks for a vague concept animation, avoid making a fake
    "explanation card"; use motion only to bridge two real-material shots.
    """
    total_frames = max(1, int(duration * fps))

    fig_w, fig_h = width / 100, height / 100
    fig, ax = plt.subplots(figsize=(fig_w, fig_h), dpi=100)
    fig.patch.set_facecolor(theme["bg"])
    ax.set_facecolor(theme["bg"])
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    for y in np.linspace(0.18, 0.80, 7):
        ax.plot([0.10, 0.90], [y, y], color=theme["speaker_a"], alpha=0.025, linewidth=1.0)
    for x in np.linspace(0.16, 0.84, 6):
        ax.plot([x, x], [0.16, 0.82], color=theme["accent"], alpha=0.020, linewidth=1.0)

    rails = [
        ax.plot([], [], color=theme["accent"], linewidth=5, alpha=0.78, solid_capstyle="round",
                transform=ax.transAxes)[0],
        ax.plot([], [], color=theme["speaker_a"], linewidth=4, alpha=0.58, solid_capstyle="round",
                transform=ax.transAxes)[0],
        ax.plot([], [], color=theme["text"], linewidth=2, alpha=0.18, solid_capstyle="round",
                transform=ax.transAxes)[0],
    ]
    dots = [
        ax.scatter([0.5], [0.5], s=0, color=[theme["accent"]], alpha=0.85, transform=ax.transAxes),
        ax.scatter([0.5], [0.5], s=0, color=[theme["speaker_a"]], alpha=0.70, transform=ax.transAxes),
    ]

    def update(frame: int):
        p = min(1.0, frame / max(1, total_frames - 1))
        ease = 1 - (1 - p) ** 3
        x0 = 0.18 + 0.08 * np.sin(p * np.pi)
        x1 = 0.82 - 0.06 * np.sin(p * np.pi)
        rails[0].set_data([x0, x0 + (x1 - x0) * ease], [0.54, 0.54])
        rails[1].set_data([0.28, 0.28 + 0.44 * min(1.0, max(0.0, p * 1.4 - 0.16))], [0.44, 0.44])
        rails[2].set_data([0.20, 0.80], [0.62 - 0.10 * ease, 0.38 + 0.10 * ease])
        dots[0].set_offsets([[x0 + (x1 - x0) * ease, 0.54]])
        dots[1].set_offsets([[0.28 + 0.44 * min(1.0, max(0.0, p * 1.4 - 0.16)), 0.44]])
        dots[0].set_sizes([160 + 220 * np.sin(p * np.pi)])
        dots[1].set_sizes([90 + 150 * min(1.0, max(0.0, p * 1.5 - 0.2))])
        return [*rails, *dots]

    anim = mpl_animation.FuncAnimation(fig, update, frames=total_frames, interval=1000 / fps, blit=False)
    anim.save(str(out_path), writer="ffmpeg", fps=fps,
              extra_args=["-pix_fmt", "yuv420p", "-vcodec", "libx264"],
              savefig_kwargs={"facecolor": theme["bg"]})
    plt.close(fig)
    return True


def _render_concept_motion(data: dict, theme: dict, out_path: Path,
                           duration: float, width: int, height: int, fps: int) -> bool:
    title = str(data.get("title") or data.get("summary") or data.get("chart") or "观点转场").strip()
    if not title:
        return False
    return _render_market_squeeze(
        {
            "title": title,
            "top": data.get("top") or data.get("kicker") or "信号",
            "bottom": data.get("bottom") or data.get("subtitle") or "变化",
            "middle": data.get("middle") or data.get("body") or title,
        },
        theme,
        out_path,
        duration,
        width,
        height,
        fps,
    )


# ============== 主入口 ==============

def render(shot: Shot, out_path: str, state: PipiState) -> str:
    sb = state.storyboard
    width, height = sb.resolution if sb else (1080, 1920)
    fps = sb.fps if sb else 30
    duration = max(shot.duration, 0.5)
    theme = _theme(state.brand)

    data = _parse_data(shot.visual_prompt or "") or _parse_data(shot.caption_overlay or "")
    if not data:
        data = {
            "chart": "concept_motion",
            "title": str(shot.caption_overlay or shot.visual_prompt or "观点转场")[:24],
            "middle": str(shot.visual_prompt or shot.caption_overlay or "观点转场")[:32],
        }

    chart = data.get("chart", "bar")
    out_p = Path(out_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)

    try:
        if chart == "counter":
            ok = _render_counter(data, theme, out_p, duration, width, height, fps)
        elif chart in {"bar", "bar_race", "rank"}:
            ok = _render_bar_race(data, theme, out_p, duration, width, height, fps)
        elif chart in {"fact_grid", "facts"}:
            ok = _render_fact_grid(data, theme, out_p, duration, width, height, fps)
        elif chart in {"timeline", "process", "signal_stack"}:
            ok = _render_timeline(data, theme, out_p, duration, width, height, fps)
        elif isinstance(data.get("data"), list):
            ok = _render_timeline(data, theme, out_p, duration, width, height, fps)
        elif chart in ("compare", "vs"):
            ok = _render_compare(data, theme, out_p, duration, width, height, fps)
        elif chart in {"market_squeeze", "squeeze", "pressure"}:
            ok = _render_market_squeeze(data, theme, out_p, duration, width, height, fps)
        else:
            ok = _render_concept_motion(data, theme, out_p, duration, width, height, fps)
    except Exception as e:
        state.add_error(agent="visual", severity="warning",
                        message=f"animation 失败: {e}")
        ok = False

    if not ok:
        ok = _render_concept_motion(data, theme, out_p, duration, width, height, fps)
    if not ok:
        raise RuntimeError("animation data could not be rendered without text-card fallback")
    return out_path
