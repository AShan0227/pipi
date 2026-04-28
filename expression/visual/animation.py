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
import re
import subprocess
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib import animation as mpl_animation
from matplotlib import font_manager

from core.state import PipiState, Shot

# 注册中文字体
_CN_FONTS = [
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
]
for f in _CN_FONTS:
    if Path(f).exists():
        font_manager.fontManager.addfont(f)
        break
plt.rcParams["font.sans-serif"] = ["PingFang SC", "STHeiti", "Hiragino Sans GB", "Arial Unicode MS"]
plt.rcParams["axes.unicode_minus"] = False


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
    unit = data.get("unit", "")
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
    bars = ax.barh(range(n_items), [0] * n_items, color=colors_map[:n_items], edgecolor="none", height=0.7)
    ax.set_yticks(range(n_items))
    ax.set_yticklabels(names, color=theme["text"], fontsize=28, fontweight="bold")
    ax.tick_params(axis="x", colors=theme["text"], labelsize=20)
    ax.set_xlim(0, max(values) * 1.2)
    ax.set_ylim(-0.5, n_items - 0.5)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["bottom"].set_color(theme["text"])
    ax.spines["left"].set_color(theme["text"])
    if title:
        ax.set_title(title, color=theme["text"], fontsize=36, fontweight="bold", pad=20)
    ax.invert_yaxis()
    fig.tight_layout()

    text_labels = [ax.text(0, i, "", color=theme["text"], fontsize=24, fontweight="bold",
                          va="center", ha="left") for i in range(n_items)]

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
            label.set_x(cur_val + max(values) * 0.01)
            if eased > 0.05:
                disp = f"{cur_val:.1f}{unit}" if unit == "%" else f"{cur_val:.0f}{unit}"
                label.set_text(disp)
        return list(bars) + text_labels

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

    big_text = ax.text(0.5, 0.55, "0", color=theme["accent"],
                       fontsize=200, fontweight="bold",
                       ha="center", va="center", transform=ax.transAxes)
    label_text = ax.text(0.5, 0.30, label, color=theme["text"],
                         fontsize=48, fontweight="bold",
                         ha="center", va="center", transform=ax.transAxes)

    total_frames = int(duration * fps)
    grow = int(total_frames * 0.6)

    def update(frame):
        if frame < grow:
            progress = frame / grow
            eased = 1 - (1 - progress) ** 4
        else:
            eased = 1.0
        cur = target * eased
        if isinstance(target, int) or (target == int(target)):
            disp = f"{prefix}{int(cur):,}{unit}"
        else:
            disp = f"{prefix}{cur:.1f}{unit}"
        big_text.set_text(disp)
        # 弹性 scale 后期
        if frame >= grow:
            settle = (frame - grow) / max(total_frames - grow, 1)
            scale = 1 + 0.05 * np.sin(settle * np.pi * 2)
            big_text.set_fontsize(200 * scale)
        return [big_text, label_text]

    anim = mpl_animation.FuncAnimation(fig, update, frames=total_frames, interval=1000/fps, blit=False)
    anim.save(str(out_path), writer="ffmpeg", fps=fps,
              extra_args=["-pix_fmt", "yuv420p", "-vcodec", "libx264"],
              savefig_kwargs={"facecolor": theme["bg"]})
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
    unit = data.get("unit", "")

    # 左
    text_name_a = ax.text(0.25, 0.7, name_a, color=theme["speaker_a"],
                          fontsize=72, fontweight="bold", ha="center", va="center", transform=ax.transAxes)
    text_val_a = ax.text(0.25, 0.4, "0", color=theme["text"],
                         fontsize=140, fontweight="bold", ha="center", va="center", transform=ax.transAxes)

    # 右
    text_name_b = ax.text(0.75, 0.7, name_b, color=theme["speaker_b"],
                          fontsize=72, fontweight="bold", ha="center", va="center", transform=ax.transAxes)
    text_val_b = ax.text(0.75, 0.4, "0", color=theme["text"],
                         fontsize=140, fontweight="bold", ha="center", va="center", transform=ax.transAxes)

    # 中间 VS
    ax.text(0.5, 0.55, "VS", color=theme["primary"],
            fontsize=96, fontweight="bold", ha="center", va="center", transform=ax.transAxes)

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
        text_val_a.set_text(f"{a:.1f}{unit}" if "." in str(val_a) else f"{a:.0f}{unit}")
        text_val_b.set_text(f"{b:.1f}{unit}" if "." in str(val_b) else f"{b:.0f}{unit}")
        return [text_val_a, text_val_b]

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
        # 没数据，回落 image_motion
        from expression.visual.image_motion import render as imr
        return imr(shot, out_path, state)

    chart = data.get("chart", "bar")
    out_p = Path(out_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)

    try:
        if chart == "counter":
            ok = _render_counter(data, theme, out_p, duration, width, height, fps)
        elif chart in ("compare", "vs"):
            ok = _render_compare(data, theme, out_p, duration, width, height, fps)
        else:
            ok = _render_bar_race(data, theme, out_p, duration, width, height, fps)
    except Exception as e:
        state.add_error(agent="visual", severity="warning",
                        message=f"animation 失败: {e}")
        ok = False

    if not ok:
        from expression.visual.image_motion import render as imr
        return imr(shot, out_path, state)
    return out_path
