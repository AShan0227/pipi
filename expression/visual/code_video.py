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
import json
import re
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from core.state import PipiState, Shot
from core.visual_spec import VisualSpec, compact_text, parse_visual_spec, public_visual_spec

ALLOWED_COMPONENTS = {"data_card", "timeline_card"}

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


def _render_black_hold(shot: Shot, out_path: str, state: PipiState) -> str:
    from expression.visual import blank

    blank.render(shot, out_path, state)
    shot.asset_status = "ready_text_card_disabled_blank"
    shot.caption_overlay = ""
    return out_path


def _can_render_code_card(shot: Shot, spec: VisualSpec | None) -> bool:
    visible = " ".join(
        str(part or "")
        for part in [
            shot.caption_overlay,
            shot.visual_prompt,
            spec.title if spec else "",
            spec.subtitle if spec else "",
            spec.body if spec else "",
            " ".join(f"{k} {v}" for k, v in ((spec.metrics or {}) if spec else {}).items()),
            " ".join(str(item or "") for item in ((spec.items or []) if spec else [])),
        ]
    )
    if spec:
        return spec.component in ALLOWED_COMPONENTS and _is_data_card(visible)
    return _is_data_card(visible)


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

    spec = parse_visual_spec(shot.visual_prompt)
    if force_fallback or not _can_render_code_card(shot, spec):
        return _render_black_hold(shot, out_path, state)

    # 取 caption_overlay 优先；fallback 时用 visual_prompt/segment id 生成明确卡片，不留空画面。
    caption = (shot.caption_overlay or "").strip()
    if spec:
        spec = public_visual_spec(spec)
    fallback_title = caption or (spec.title if spec else "") or _clean_fallback_text(shot.visual_prompt) or "背景补充画面"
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
    bar_color = _component_accent(spec.component, primary) if spec else primary
    draw.rectangle([(0, 0), (width, 80)], fill=bar_color)
    draw.text((40, 22), state.brand.get("channel_name", "Pipi"), font=brand_font, fill=text_color)

    # 主文字 - 上半部分（避开下方字幕区）
    if spec:
        _draw_visual_spec_card(
            draw,
            width,
            height,
            spec,
            text_color=text_color,
            accent=_hex(spec.accent) if spec.accent else accent,
            primary=primary,
        )
    elif (caption and is_data) or force_fallback:
        # 留底部 25% 给字幕
        usable_h = int(height * 0.65)
        usable_top = 100
        usable_bottom = usable_top + usable_h

        title_size = max(60, min(width // 10, 180))
        font_title = _load_font(title_size)
        wrapped = _wrap_text(fallback_title, font_title, width - 160, draw)
        total_h = sum(_text_h(line, font_title, draw) for line in wrapped) + (len(wrapped) - 1) * 24
        while (len(wrapped) > 3 or total_h > usable_h) and title_size > 54:
            title_size = int(title_size * 0.88)
            font_title = _load_font(title_size)
            wrapped = _wrap_text(fallback_title, font_title, width - 160, draw)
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

        if force_fallback:
            meta_font = _load_font(34)
            meta = "背景补充"
            draw.rounded_rectangle(
                [(80, usable_bottom + 30), (80 + _text_w(meta, meta_font, draw) + 44, usable_bottom + 92)],
                radius=31,
                fill=accent,
            )
            draw.text((102, usable_bottom + 44), meta, font=meta_font, fill=(0, 0, 0))

    # 非数据卡也给出明确结构，避免只剩黄色斜线背景。
    else:
        title_font = _load_font(58)
        body_font = _load_font(36)
        card_x0, card_y0 = 86, 250
        card_x1, card_y1 = width - 86, int(height * 0.66)
        draw.rounded_rectangle(
            [(card_x0, card_y0), (card_x1, card_y1)],
            radius=24,
            fill=(18, 22, 30),
            outline=primary,
            width=3,
        )
        label = "背景补充"
        draw.text((card_x0 + 44, card_y0 + 42), label, font=body_font, fill=accent)
        y = card_y0 + 112
        for line in _wrap_text(fallback_title, title_font, card_x1 - card_x0 - 88, draw)[:5]:
            draw.text((card_x0 + 44, y), line, font=title_font, fill=text_color)
            y += _text_h(line, title_font, draw) + 18
        source = "Pipi 背景补充"
        draw.line([(card_x0 + 44, card_y1 - 104), (card_x1 - 44, card_y1 - 104)], fill=(75, 82, 96), width=2)
        draw.text((card_x0 + 44, card_y1 - 74), source, font=body_font, fill=(170, 176, 190))

    # 底部水印
    wm_font = _load_font(28)
    wm = brand.get("watermark", "@Pipi")
    draw.text((width - 200, height - 60), wm, font=wm_font, fill=(180, 180, 180))

    out_p = Path(out_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    png_path = out_p.with_suffix(".png")
    img.save(png_path)

    # PNG → mp4。卡片类画面保持静态，避免短视频成片出现轻微抖动。
    cmd = [
        "ffmpeg", "-y",
        "-loop", "1", "-framerate", str(fps),
        "-i", str(png_path),
        "-vf", f"scale={width}:{height},setsar=1,fps={fps}",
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
    for token in _wrap_tokens(text):
        sep = "" if _is_cjk_token(token) or not cur or cur.endswith((" ", "/", "-")) else " "
        test = cur + sep + token if cur else token
        if _text_w(test, font, draw) > max_w:
            if cur:
                lines.append(cur)
                cur = token
            else:
                cur = token
            if _text_w(cur, font, draw) > max_w:
                pieces = _split_overwide_token(cur, font, max_w, draw)
                lines.extend(pieces[:-1])
                cur = pieces[-1] if pieces else ""
        else:
            cur = test
    if cur:
        lines.append(cur)
    return lines or [""]


def _wrap_tokens(text: str) -> list[str]:
    """Token-aware wrapping: Chinese can wrap per char; English words stay whole."""
    return re.findall(r"[A-Za-z0-9][A-Za-z0-9._/+&-]*|[\u4e00-\u9fff]|[^\s]", text)


def _is_cjk_token(token: str) -> bool:
    return bool(re.fullmatch(r"[\u4e00-\u9fff]", token))


def _split_overwide_token(token: str, font, max_w: int, draw) -> list[str]:
    pieces: list[str] = []
    cur = ""
    for ch in token:
        test = cur + ch
        if cur and _text_w(test, font, draw) > max_w:
            pieces.append(cur)
            cur = ch
        else:
            cur = test
    if cur:
        pieces.append(cur)
    return pieces or [token]


def _component_label(component: str) -> str:
    return {
        "source_card": "原始来源",
        "data_card": "关键数字",
        "compare_card": "对比判断",
        "quote_card": "关键原话",
        "takeaway_card": "重点判断",
        "reaction_card": "观众反应",
        "timeline_card": "时间线",
        "transition_card": "节奏转场",
        "process_card": "逻辑推进",
        "material_gap_card": "背景补充",
    }.get(component, "资料卡")


def _draw_wrapped(
    draw,
    text: str,
    font,
    x: int,
    y: int,
    max_w: int,
    *,
    fill: tuple,
    max_lines: int = 3,
    line_gap: int = 16,
) -> int:
    lines = _wrap_text(text, font, max_w, draw)[:max_lines]
    for line in lines:
        draw.text((x, y), line, font=font, fill=fill)
        y += _text_h(line, font, draw) + line_gap
    return y


def _metric_pairs(metrics: dict) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for key, value in (metrics or {}).items():
        if value is None or value == "":
            continue
        pairs.append((str(key)[:14], str(value)[:18]))
    return pairs[:4]


def _normalise_items(items: list) -> list[str]:
    out: list[str] = []
    for item in items or []:
        if isinstance(item, dict):
            label = item.get("label") or item.get("title") or item.get("text") or item.get("name")
            value = item.get("value") or item.get("summary") or item.get("body")
            text = f"{label}: {value}" if label and value else label or value
        else:
            text = item
        if text:
            out.append(compact_text(str(text), 44))
    return out[:4]


def _draw_chip(draw, box: tuple[int, int, int, int], label: str, value: str, *, accent: tuple, text_color: tuple) -> None:
    x0, y0, x1, y1 = box
    draw.rounded_rectangle([box], radius=20, fill=(28, 34, 45), outline=(72, 82, 105), width=2)
    label_font = _load_font(26)
    value_font = _load_font(40)
    draw.text((x0 + 22, y0 + 16), label, font=label_font, fill=(170, 176, 190))
    draw.text((x0 + 22, y0 + 54), value, font=value_font, fill=accent if value else text_color)


def _component_accent(component: str, fallback: tuple) -> tuple:
    return {
        "source_card": (255, 214, 10),
        "data_card": (57, 214, 196),
        "compare_card": (142, 139, 255),
        "quote_card": (255, 159, 67),
        "takeaway_card": (255, 107, 107),
        "reaction_card": (64, 210, 136),
        "timeline_card": (90, 169, 255),
        "transition_card": (126, 232, 212),
        "process_card": (90, 169, 255),
        "material_gap_card": (255, 214, 10),
    }.get(component, fallback)


def _draw_component_label(draw, text: str, x: int, y: int, *, font, accent: tuple) -> None:
    draw.rounded_rectangle(
        [(x, y), (x + _text_w(text, font, draw) + 38, y + 50)],
        radius=25,
        fill=accent,
    )
    draw.text((x + 19, y + 10), text, font=font, fill=(5, 8, 12))


def _extract_big_token(spec: VisualSpec) -> str:
    for text in [spec.title, spec.subtitle, spec.body]:
        match = re.search(r"\d+(?:\.\d+)?\s*(?:[%％+]|[A-Za-z]+|亿|万|个|国|次)?", text or "")
        if match:
            return match.group(0).replace(" ", "")
    for value in (spec.metrics or {}).values():
        match = re.search(r"\d+(?:\.\d+)?\s*(?:[%％+]|[A-Za-z]+|亿|万|个|国|次)?", str(value))
        if match:
            return match.group(0).replace(" ", "")
    return ""


def _compare_parts(spec: VisualSpec) -> tuple[str, str]:
    body = spec.body or spec.subtitle or spec.title
    if "不是" in body and "而是" in body:
        before = body.split("不是", 1)[1].split("而是", 1)[0]
        after = body.split("而是", 1)[1]
        return compact_text(before, 30), compact_text(after, 30)
    if "，" in body:
        parts = [p.strip() for p in body.split("，") if p.strip()]
        if len(parts) >= 2:
            return compact_text(parts[0], 30), compact_text(parts[-1], 30)
    return "表层变化", compact_text(spec.title or body, 30)


def _draw_source_visual_spec(draw, width: int, height: int, spec: VisualSpec, *, text_color: tuple, accent: tuple, primary: tuple) -> None:
    card_x0, card_y0 = 74, 176
    card_x1, card_y1 = width - 74, int(height * 0.69)
    muted = (168, 176, 190)
    panel = (18, 22, 30)
    inner_x = card_x0 + 44
    inner_w = card_x1 - card_x0 - 88
    draw.rounded_rectangle([(card_x0, card_y0), (card_x1, card_y1)], radius=18, fill=panel, outline=primary, width=3)
    draw.rectangle([(card_x0, card_y0), (card_x0 + 10, card_y1)], fill=accent)
    label_font = _load_font(30)
    title_font = _load_font(56)
    body_font = _load_font(32)
    small_font = _load_font(26)
    draw.text((inner_x, card_y0 + 36), compact_text(spec.kicker or "来源说明", 16), font=label_font, fill=accent)
    y = card_y0 + 94
    for line in _wrap_text(compact_text(spec.title or "原始来源", 52), title_font, inner_w, draw)[:3]:
        draw.text((inner_x, y), line, font=title_font, fill=text_color)
        y += _text_h(line, title_font, draw) + 14
    y += 18
    draw.rounded_rectangle([(inner_x, y), (card_x1 - 44, min(card_y1 - 118, y + 190))], radius=16, fill=(24, 29, 39))
    _draw_wrapped(draw, compact_text(spec.body or spec.subtitle, 110), body_font, inner_x + 28, y + 24, inner_w - 56, fill=(222, 226, 235), max_lines=4, line_gap=10)
    footer = spec.source_name or ""
    if spec.source_url:
        domain = re.sub(r"^https?://", "", spec.source_url).split("/", 1)[0]
        footer = f"{footer} · {domain}" if footer else domain
    draw.text((inner_x, card_y1 - 72), compact_text(footer or "source-backed card", 48), font=small_font, fill=muted)


def _draw_data_visual_spec(draw, width: int, height: int, spec: VisualSpec, *, text_color: tuple, accent: tuple) -> None:
    label_font = _load_font(34)
    title_font = _load_font(58)
    body_font = _load_font(32)
    big_font = _load_font(150)
    x0, x1 = 82, width - 82
    y0 = 178
    _draw_component_label(draw, spec.kicker or "关键信号", x0, y0, font=label_font, accent=accent)
    big = _extract_big_token(spec)
    y = y0 + 96
    if big:
        draw.text((x0, y), big, font=big_font, fill=accent)
        y += _text_h(big, big_font, draw) + 28
    for line in _wrap_text(compact_text(spec.title or "关键数字", 46), title_font, x1 - x0, draw)[:3]:
        draw.text((x0, y), line, font=title_font, fill=text_color)
        y += _text_h(line, title_font, draw) + 14
    if spec.body:
        y += 24
        draw.line([(x0, y), (x1, y)], fill=(70, 82, 102), width=3)
        y += 30
        _draw_wrapped(draw, compact_text(spec.body, 92), body_font, x0, y, x1 - x0, fill=(214, 220, 232), max_lines=3, line_gap=10)


def _draw_compare_visual_spec(draw, width: int, height: int, spec: VisualSpec, *, text_color: tuple, accent: tuple) -> None:
    label_font = _load_font(32)
    title_font = _load_font(54)
    body_font = _load_font(34)
    x0, x1 = 72, width - 72
    y0, y1 = 178, int(height * 0.69)
    left, right = _compare_parts(spec)
    _draw_component_label(draw, spec.kicker or "真正的差别", x0, y0, font=label_font, accent=accent)
    title_y = y0 + 88
    _draw_wrapped(draw, compact_text(spec.title or "对比判断", 40), title_font, x0, title_y, x1 - x0, fill=text_color, max_lines=2, line_gap=12)
    panel_y = y0 + 250
    gap = 28
    panel_w = (x1 - x0 - gap) // 2
    for idx, (name, value, color) in enumerate([("以前", left, (34, 39, 52)), ("现在", right, accent)]):
        px = x0 + idx * (panel_w + gap)
        fill = color if idx == 1 else (34, 39, 52)
        text_fill = (5, 8, 12) if idx == 1 else text_color
        draw.rounded_rectangle([(px, panel_y), (px + panel_w, y1 - 18)], radius=22, fill=fill)
        draw.text((px + 28, panel_y + 30), name, font=body_font, fill=text_fill)
        _draw_wrapped(draw, value, _load_font(42), px + 28, panel_y + 94, panel_w - 56, fill=text_fill, max_lines=4, line_gap=12)


def _draw_takeaway_visual_spec(draw, width: int, height: int, spec: VisualSpec, *, text_color: tuple, accent: tuple) -> None:
    x0, x1 = 76, width - 76
    y0 = 176
    label_font = _load_font(32)
    title_font = _load_font(76)
    body_font = _load_font(34)
    _draw_component_label(draw, spec.kicker or _component_label(spec.component), x0, y0, font=label_font, accent=accent)
    y = y0 + 112
    title = compact_text(spec.title or "重点判断", 42)
    lines = _wrap_text(title, title_font, x1 - x0, draw)[:3]
    while len(lines) > 2 and title_font.size > 58:
        title_font = _load_font(int(title_font.size * 0.9))
        lines = _wrap_text(title, title_font, x1 - x0, draw)[:3]
    for line in lines:
        draw.text((x0, y), line, font=title_font, fill=text_color)
        y += _text_h(line, title_font, draw) + 18
    y += 28
    draw.rectangle([(x0, y), (x1, y + 8)], fill=accent)
    y += 44
    body = compact_text(spec.body or spec.subtitle, 108)
    if body:
        _draw_wrapped(draw, body, body_font, x0, y, x1 - x0, fill=(220, 225, 235), max_lines=4, line_gap=12)
    # bottom rhythm mark, not a content card
    draw.text((x0, int(height * 0.66)), "PIPI TAKE", font=_load_font(26), fill=(100, 110, 128))


def _draw_visual_spec_card(
    draw,
    width: int,
    height: int,
    spec: VisualSpec,
    *,
    text_color: tuple,
    accent: tuple,
    primary: tuple,
) -> None:
    accent = _component_accent(spec.component, accent)
    if spec.component == "source_card":
        _draw_source_visual_spec(draw, width, height, spec, text_color=text_color, accent=accent, primary=primary)
        return
    if spec.component == "data_card":
        _draw_data_visual_spec(draw, width, height, spec, text_color=text_color, accent=accent)
        return
    if spec.component == "compare_card":
        _draw_compare_visual_spec(draw, width, height, spec, text_color=text_color, accent=accent)
        return
    if spec.component in {"takeaway_card", "quote_card", "reaction_card"}:
        _draw_takeaway_visual_spec(draw, width, height, spec, text_color=text_color, accent=accent)
        return

    card_x0, card_y0 = 72, 170
    card_x1, card_y1 = width - 72, int(height * 0.69)
    inner_x = card_x0 + 46
    inner_w = card_x1 - card_x0 - 92
    muted = (170, 176, 190)
    panel = (18, 22, 30)
    panel_2 = (24, 29, 39)

    draw.rounded_rectangle(
        [(card_x0, card_y0), (card_x1, card_y1)],
        radius=26,
        fill=panel,
        outline=primary,
        width=3,
    )
    draw.rectangle([(card_x0, card_y0), (card_x0 + 12, card_y1)], fill=accent)

    kicker_font = _load_font(32)
    title_font = _load_font(62)
    subtitle_font = _load_font(38)
    body_font = _load_font(34)
    small_font = _load_font(28)

    kicker = compact_text(spec.kicker or _component_label(spec.component), 18)
    draw.text((inner_x, card_y0 + 40), kicker, font=kicker_font, fill=accent)

    y = card_y0 + 96
    title = compact_text(spec.title or "资料补充", 54)
    title_lines = _wrap_text(title, title_font, inner_w, draw)[:3]
    while len(title_lines) > 2 and title_font.size > 48:
        title_font = _load_font(int(title_font.size * 0.9))
        title_lines = _wrap_text(title, title_font, inner_w, draw)[:3]
    for line in title_lines[:3]:
        draw.text((inner_x, y), line, font=title_font, fill=text_color)
        y += _text_h(line, title_font, draw) + 18

    if spec.subtitle:
        y += 6
        y = _draw_wrapped(
            draw,
            compact_text(spec.subtitle, 74),
            subtitle_font,
            inner_x,
            y,
            inner_w,
            fill=muted,
            max_lines=2,
            line_gap=12,
        )

    pairs = _metric_pairs(spec.metrics)
    items = _normalise_items(spec.items)
    has_structured_body = bool(pairs or items)

    if pairs:
        y += 20
        chip_w = (inner_w - 20) // 2
        chip_h = 118
        for idx, (label, value) in enumerate(pairs):
            col = idx % 2
            row = idx // 2
            x0 = inner_x + col * (chip_w + 20)
            y0 = y + row * (chip_h + 18)
            _draw_chip(
                draw,
                (x0, y0, x0 + chip_w, y0 + chip_h),
                label,
                value,
                accent=accent,
                text_color=text_color,
            )
        y += ((len(pairs) + 1) // 2) * (chip_h + 18)

    if items:
        y += 16
        for item in items:
            if y > card_y1 - 160:
                break
            draw.rounded_rectangle(
                [(inner_x, y), (inner_x + 18, y + 18)],
                radius=9,
                fill=accent,
            )
            y = _draw_wrapped(
                draw,
                item,
                body_font,
                inner_x + 34,
                y - 10,
                inner_w - 34,
                fill=text_color,
                max_lines=2,
                line_gap=8,
            )
            y += 10

    body = spec.body or ""
    if body and not has_structured_body:
        y += 28
        body_box_y1 = min(card_y1 - 126, y + 230)
        draw.rounded_rectangle(
            [(inner_x, y), (card_x1 - 46, body_box_y1)],
            radius=22,
            fill=panel_2,
        )
        _draw_wrapped(
            draw,
            compact_text(body, 118),
            body_font,
            inner_x + 30,
            y + 28,
            inner_w - 60,
            fill=text_color,
            max_lines=4,
            line_gap=12,
        )

    footer = spec.source_name or ""
    if spec.source_url:
        domain = re.sub(r"^https?://", "", spec.source_url).split("/", 1)[0]
        footer = f"{footer} · {domain}" if footer else domain
    if footer:
        draw.line([(inner_x, card_y1 - 106), (card_x1 - 46, card_y1 - 106)], fill=(75, 82, 96), width=2)
        draw.text((inner_x, card_y1 - 74), compact_text(footer, 44), font=small_font, fill=muted)


def _clean_fallback_text(text: str | None) -> str:
    raw = text or ""
    try:
        if raw.strip().startswith("{"):
            payload = json.loads(raw)
            if payload.get("visual_spec") == "pipi.v1":
                return str(payload.get("title") or payload.get("kicker") or "结构化资料卡")[:64]
            title = payload.get("title") or payload.get("label")
            if title:
                return str(title)[:64]
            chart = str(payload.get("chart") or "").lower()
            if chart in {"bar", "compare", "vs"}:
                return "数据对比资料卡"
            if chart == "counter":
                return "关键数字资料卡"
            if chart == "timeline":
                return "时间线资料卡"
            return "数据资料卡"
    except Exception:
        pass

    cleaned = re.sub(r"https?://\S+", "", raw)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -:：")

    # If the prompt is already Chinese, keep it. If it is an English generation
    # prompt, do not leak that prompt into the final video; show a human-facing
    # material card instead.
    if re.search(r"[\u4e00-\u9fff]", cleaned):
        return cleaned[:96]

    lowered = raw.lower()
    topic_labels = [
        (("github", "repo", "repository"), "GitHub 项目资料画面"),
        (("arxiv", "paper", "research", "benchmark", "model"), "论文与模型资料画面"),
        (("news", "blog", "article", "report"), "新闻资料画面"),
        (("funding", "revenue", "financial", "startup"), "融资与商业资料画面"),
        (("agent", "workflow", "automation"), "智能体流程示意"),
        (("chart", "data", "timeline", "ranking"), "数据资料卡"),
        (("video", "scene", "surreal", "3d", "image"), "AI 演示资料补充"),
    ]
    for keywords, label in topic_labels:
        if any(keyword in lowered for keyword in keywords):
            return label

    return "资料补充画面"
