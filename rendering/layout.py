"""Editorial layout pass for vertical short videos.

This pass runs before ASS subtitles are burned. It turns a full-screen render
into a repeatable column/show layout: main video area, subtitle band, and a
persistent bottom title block.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from core.state import PipiState
from expression.visual.code_video import _hex, _load_font, _text_w, _wrap_text

LOGO_TEXT = "PIPI 播客"


def layout_config(state: PipiState) -> dict[str, Any]:
    output = state.config.get("output", {}) if state.config else {}
    cfg = dict(output.get("layout") or {})
    return cfg


def is_layout_enabled(state: PipiState) -> bool:
    cfg = layout_config(state)
    return bool(cfg.get("enabled")) and state.target_aspect == "portrait"


def subtitle_y_ratio(state: PipiState, default: float) -> float:
    cfg = layout_config(state)
    if not bool(cfg.get("enabled")):
        return default
    try:
        ratio = float(cfg.get("subtitle_y_ratio", default))
    except Exception:
        return default
    return min(0.82, max(0.60, ratio))


def _layout_rects(cfg: dict[str, Any], width: int, height: int) -> dict[str, int]:
    title_h = int(cfg.get("title_height", 430))
    title_y = height - title_h - int(cfg.get("bottom_margin", 34))
    main_x = int(cfg.get("main_x", 46))
    main_y = int(cfg.get("main_y", 142))
    main_w = int(cfg.get("main_width", width - main_x * 2))
    main_h = int(cfg.get("main_height", title_y - main_y - 250))
    main_h = max(880, min(main_h, title_y - main_y - 190))
    return {
        "main_x": main_x,
        "main_y": main_y,
        "main_w": main_w,
        "main_h": main_h,
        "title_y": title_y,
        "title_h": title_h,
    }


def _ffmpeg_color(hex_color: str) -> str:
    c = (hex_color or "#000000").strip().lstrip("#")
    if not re.fullmatch(r"[0-9a-fA-F]{6}", c):
        c = "000000"
    return f"0x{c.upper()}"


def _probe_video_duration(path: Path) -> float | None:
    proc = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=nw=1:nk=1",
            str(path),
        ],
        capture_output=True,
        text=True,
        timeout=20,
    )
    if proc.returncode != 0:
        return None
    try:
        duration = float(proc.stdout.strip())
    except Exception:
        return None
    return duration if duration > 0 else None


def _main_window_filter(rects: dict[str, int]) -> str:
    """Fill the show window with the already layout-safe 9:16 edit."""
    main_w = rects["main_w"]
    main_h = rects["main_h"]
    return (
        f"[0:v]scale={main_w}:{main_h}:force_original_aspect_ratio=increase,"
        f"crop={main_w}:{main_h},setsar=1[main]"
    )


def _clean_title_text(text: object) -> str:
    out = re.sub(r"https?://\S+", "", str(text or ""))
    out = re.sub(r"<[^>]+>", "", out)
    out = re.sub(
        r"[，,。；;\s]*(?:关键数字是|关键数据是|数据点是)[^。！？!?；;]*$",
        "",
        out,
        flags=re.I,
    )
    out = re.sub(
        r"[，,。；;\s]*(?:HN|Hacker\s*News)\s*热度[:：]?[^。！？!?；;]*$",
        "",
        out,
        flags=re.I,
    )
    out = re.sub(r"\b\d[\d,.\s]*\s*points?\b", "", out, flags=re.I)
    out = re.sub(r"\s+([，。！？；：,.!?;:])", r"\1", out)
    out = re.sub(r"\s+", " ", out).strip(" ：:，,。.")
    return out


def _is_title_noise(text: str) -> bool:
    compact = re.sub(r"\s+", "", _clean_title_text(text)).lower()
    if not compact:
        return True
    if compact.startswith(("关键数字是", "关键数据是", "数据点是")):
        return True
    if "hn热度" in compact or "hackernews热度" in compact or "points" in compact:
        return True
    if re.fullmatch(r"[\d,.\-%％万亿千百十kmb]+", compact):
        return True
    return False


def _split_sentences(text: str) -> list[str]:
    return [
        row.strip(" ：:，,。.")
        for row in re.split(r"[。！？!?；;]\s*", text)
        if row.strip(" ：:，,。.")
    ]


def _script_summary_candidates(state: PipiState) -> list[str]:
    candidates: list[str] = []
    if state.final_script and state.final_script.title:
        candidates.append(state.final_script.title)
    if state.final_script and state.final_script.hook:
        candidates.append(state.final_script.hook)
    package = state.story_package or {}
    for key in ("title", "takeaway", "summary"):
        if package.get(key):
            candidates.append(str(package[key]))
    for key in ("core_conflict", "viewer_promise"):
        if package.get(key):
            candidates.append(str(package[key]))
    plan = state.script_plan or {}
    for key in ("title", "recommended_angle", "core_conflict", "viewer_promise"):
        if plan.get(key):
            candidates.append(str(plan[key]))
    if state.final_script:
        for purpose in ("opinion", "takeaway", "utility", "counter", "hook"):
            for seg in state.final_script.segments:
                if (seg.purpose or "").lower() == purpose and seg.text:
                    candidates.append(seg.text)
    if state.selected_topic:
        candidates.extend([state.selected_topic.title, state.selected_topic.angle])
    return [_clean_title_text(item) for item in candidates if _clean_title_text(item)]


def _condense_core_summary(text: str) -> str:
    text = _clean_title_text(text)
    if not text or _is_title_noise(text):
        return ""
    match = re.search(r"真正要讲的是(.+)$", text)
    if match:
        text = match.group(1)
    text = re.sub(r"^(所以|结论是|核心是|问题来了|换句话说)[，,:：\s]*", "", text)
    if (
        ("Anthropic" in text or "Claude" in text)
        and ("Meta" in text or "裁员" in text or "痛苦" in text)
        and ("增长" in text or "10" in text or "分裂" in text or "冰火" in text)
    ):
        return "AI行业冰火两重天"
    if "分裂" in text and "增长" in text and "痛苦" in text:
        return "AI行业冰火两重天"
    if "信任" in text and ("增长" in text or "危机" in text):
        return "AI增长的分水岭，是信任"
    if "可靠性" in text and ("战场" in text or "模型大战" in text or "假象" in text):
        return "可靠性才是真战场"
    if "分化" in text and "增长" in text and ("痛苦" in text or "崩溃" in text):
        return "AI行业大分化：增长和痛苦同台"
    if "部署" in text and "Agent" in text and "混沌测试" in text:
        return "Agent上生产前，先做混沌测试"
    if "不是" in text and "而是" in text:
        after = text.rsplit("而是", 1)[-1].strip(" ：:，,。.")
        if 4 <= len(after) <= 22:
            return after
    if "不是" in text and "是" in text:
        match = re.search(r"不是.+?[，,:：\s]*是(.+)$", text)
        if match:
            after = match.group(1).strip(" ：:，,。.")
            if 4 <= len(after) <= 22:
                return after
    if "Agent" in text and any(token in text for token in ("生产系统", "真实业务", "权限", "动生产")):
        return "Agent开始动生产系统"
    for sentence in _split_sentences(text):
        if _is_title_noise(sentence):
            continue
        if any(token in sentence for token in ("关键", "说明", "真正", "记住", "分水岭", "信任", "别直接")):
            if len(sentence) <= 28:
                return sentence
    sentences = _split_sentences(text)
    for sentence in sentences:
        if len(sentence) <= 24:
            return sentence
    return sentences[0] if sentences else text


def _best_title(state: PipiState) -> str:
    cfg = layout_config(state)
    if cfg.get("core_summary"):
        return _clean_title_text(cfg.get("core_summary"))
    for candidate in _script_summary_candidates(state):
        summary = _condense_core_summary(candidate)
        if 4 <= len(summary) <= 28:
            return summary
    if state.final_script and state.final_script.title:
        return _clean_title_text(state.final_script.title)
    if state.selected_topic and state.selected_topic.title:
        return _clean_title_text(state.selected_topic.title)
    if state.final_script and state.final_script.hook:
        return _clean_title_text(state.final_script.hook)
    return "今日 AI 大事"


def _draw_dots(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int], *, color: tuple[int, int, int, int], step: int = 26) -> None:
    x0, y0, x1, y1 = box
    for y in range(y0 + 8, y1, step):
        offset = 0 if ((y - y0) // step) % 2 == 0 else step // 2
        for x in range(x0 + 8 + offset, x1, step):
            draw.ellipse((x, y, x + 2, y + 2), fill=color)


def _draw_logo(draw: ImageDraw.ImageDraw, state: PipiState, width: int, *, y: int) -> None:
    brand = state.brand.get("visual_brand", {}) if state.brand else {}
    colors = brand.get("colors", {})
    accent = _hex(colors.get("accent", "#7FE8D4"))
    text = _hex(colors.get("text", "#FFFFFF"))
    label = LOGO_TEXT
    font = _load_font(50)
    label_w = _text_w(label, font, draw)
    x = (width - label_w) // 2
    draw.rounded_rectangle((x - 28, y - 10, x + label_w + 28, y + 62), radius=8, fill=(12, 20, 20, 210))
    draw.rectangle((x - 18, y + 45, x + label_w + 18, y + 56), fill=(*accent, 210))
    draw.text((x + 4, y + 4), label, font=font, fill=(*accent, 255))
    draw.text((x, y), label, font=font, fill=(*text, 255))


def _ellipsize_to_width(text: str, font, width: int, draw: ImageDraw.ImageDraw) -> str:
    if _text_w(text, font, draw) <= width:
        return text
    suffix = "..."
    out = text
    while out and _text_w(out + suffix, font, draw) > width:
        out = out[:-1]
    return (out + suffix) if out else suffix


def _title_runs(line: str) -> list[tuple[str, bool]]:
    runs: list[tuple[str, bool]] = []
    for part in re.findall(r"[A-Za-z0-9$%.,:/+\\-]+|[^A-Za-z0-9$%.,:/+\\-]+", line):
        if part:
            runs.append((part, bool(re.fullmatch(r"[A-Za-z0-9$%.,:/+\\-]+", part))))
    return runs or [(line, False)]


def _draw_title_line(
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int],
    line: str,
    *,
    font,
    fill: tuple[int, int, int, int],
) -> None:
    """Draw mixed Chinese/English title text with a shared visual baseline."""
    x, y = xy
    ascii_offset = max(1, int(font.size * 0.055))
    for text, is_ascii in _title_runs(line):
        draw.text((x, y + (ascii_offset if is_ascii else 0)), text, font=font, fill=fill)
        x += _text_w(text, font, draw)


def _fit_title(title: str, draw: ImageDraw.ImageDraw, width: int, height: int, *, max_lines: int = 4):
    title = _clean_title_text(title)
    for size in (78, 74, 70, 66, 62, 58, 54, 50, 46, 42, 38):
        font = _load_font(size)
        lines = [_clean_title_text(line) for line in _wrap_text(title, font, width, draw)]
        line_step = int(size * 1.01)
        widths_ok = all(_text_w(line, font, draw) <= width for line in lines)
        if widths_ok and len(lines) <= max_lines and len(lines) * line_step <= height - 22:
            return font, lines, line_step
    font = _load_font(38)
    lines = [_clean_title_text(line) for line in _wrap_text(title, font, width, draw)]
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = _ellipsize_to_width(lines[-1], font, width, draw)
    else:
        lines = [_ellipsize_to_width(line, font, width, draw) for line in lines]
    return font, lines, int(38 * 1.01)


def _draw_title_block(
    draw: ImageDraw.ImageDraw,
    state: PipiState,
    *,
    x: int,
    y: int,
    width: int,
    height: int,
    title: str | None = None,
) -> None:
    brand = state.brand.get("visual_brand", {}) if state.brand else {}
    colors = brand.get("colors", {})
    text = _hex(colors.get("text", "#FFFFFF"))
    teal = _hex(str(layout_config(state).get("title_accent_1") or "#6EE7D8"))
    green = _hex(str(layout_config(state).get("title_accent_2") or "#52D85A"))
    title = title or _best_title(state)

    font, lines, line_step = _fit_title(title, draw, width, height, max_lines=4)
    line_step = max(int(font.size * 1.02), line_step)
    cur_y = y
    accents = [teal, green, teal]
    for idx, line in enumerate(lines):
        line_w = _text_w(line, font, draw)
        bar_y = cur_y + int(font.size * 0.86)
        draw.rectangle((x + 2, bar_y, x + min(line_w + 22, width), bar_y + 8), fill=(*accents[idx % len(accents)], 205))
        _draw_title_line(draw, (x, cur_y), line, font=font, fill=(*text, 255))
        cur_y += line_step


def _draw_frame_overlay(
    state: PipiState,
    out_path: Path,
    *,
    width: int,
    height: int,
    rects: dict[str, int],
    draw_static_title: bool = True,
) -> None:
    brand = state.brand.get("visual_brand", {}) if state.brand else {}
    colors = brand.get("colors", {})
    bg = _hex(colors.get("bg_dark", "#08090D"))
    text = _hex(colors.get("text", "#FFFFFF"))
    accent = _hex(colors.get("accent", "#7FE8D4"))
    edge = (230, 238, 244, 230)
    muted = (150, 160, 166, 92)

    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    mx, my, mw, mh = rects["main_x"], rects["main_y"], rects["main_w"], rects["main_h"]

    # Faux "code wall" and dotted texture, close to the reference without using
    # copyrighted UI assets.
    for idx in range(0, height, 54):
        shade = 18 + (idx // 54) % 3 * 6
        draw.text((18, idx + 6), "function agent()  score: material  source  render", font=_load_font(19), fill=(shade, shade + 8, shade + 10, 115))
    _draw_dots(draw, (40, 92, width - 40, height - 42), color=(185, 198, 200, 48), step=28)
    draw.rectangle((mx, my, mx + mw, my + mh), fill=(0, 0, 0, 0))

    outer = (24, 42, width - 24, height - 34)
    draw.rounded_rectangle(outer, radius=22, outline=(255, 255, 255, 190), width=4)
    draw.rounded_rectangle((outer[0] + 7, outer[1] + 7, outer[2] - 7, outer[3] - 7), radius=18, outline=(255, 255, 255, 60), width=2)

    _draw_logo(draw, state, width, y=70)

    draw.rounded_rectangle((mx - 8, my - 8, mx + mw + 8, my + mh + 8), radius=20, outline=edge, width=3)
    draw.rounded_rectangle((mx - 1, my - 1, mx + mw + 1, my + mh + 1), radius=14, outline=(255, 255, 255, 70), width=2)

    sub_y0 = my + mh + 22
    sub_y1 = rects["title_y"] - 18
    draw.rounded_rectangle((mx, sub_y0, mx + mw, sub_y1), radius=10, fill=(32, 36, 38, 215), outline=muted, width=1)
    _draw_dots(draw, (mx + 12, sub_y0 + 10, mx + mw - 12, sub_y1 - 10), color=(210, 220, 220, 45), step=24)

    title_y = rects["title_y"]
    panel = (48, title_y - 12, width - 48, height - 58)
    draw.rounded_rectangle(panel, radius=14, fill=(20, 22, 24, 226), outline=(255, 255, 255, 44), width=1)
    draw.rectangle((72, title_y + 14, 170, title_y + 22), fill=(*accent, 210))
    draw.rectangle((184, title_y + 14, 268, title_y + 22), fill=(255, 214, 10, 230))
    draw.rectangle((282, title_y + 14, 326, title_y + 22), fill=(255, 59, 48, 210))
    if draw_static_title:
        badge_font = _load_font(28)
        meta_font = _load_font(24)
        draw.rounded_rectangle((72, title_y + 34, 210, title_y + 72), radius=19, fill=(255, 214, 10, 230))
        draw.text((94, title_y + 39), "本期判断", font=badge_font, fill=(5, 8, 10, 255))
        draw.text((226, title_y + 43), "PIPI SIGNAL", font=meta_font, fill=(*text, 150))
        draw.rectangle((72, title_y + 88, 80, min(height - 116, title_y + 300)), fill=(*accent, 190))
        _draw_title_block(draw, state, x=100, y=title_y + 82, width=width - 172, height=height - title_y - 170)
    draw.rectangle((72, height - 86, width - 72, height - 76), fill=(*accent, 180))
    draw.rectangle((72, height - 72, width - 180, height - 66), fill=(255, 214, 10, 220))
    draw.text((76, height - 126), "PIPI", font=_load_font(30), fill=(*accent, 255))
    draw.text((164, height - 124), "AI NEWS BRIEF", font=_load_font(25), fill=(*text, 185))
    draw.text((width - 256, height - 124), "SOURCE TO CLIP", font=_load_font(21), fill=(255, 214, 10, 180))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path)


def _segment_title_text(state: PipiState, segment: object, previous: str = "") -> str:
    text = _clean_title_text(getattr(segment, "text", "") or "")
    purpose = str(getattr(segment, "purpose", "") or "").lower()
    global_title = _best_title(state)
    if purpose == "hook" and state.final_script and state.final_script.hook:
        text = _clean_title_text(state.final_script.hook)
    if purpose in {"outro", "cta"}:
        return "下一步看真实落地"

    candidates: list[str] = []
    for marker in ("真正的信号是", "真正信号是", "核心是", "重点是", "问题是", "但今天", "但真正"):
        if marker in text:
            candidates.append(text.split(marker, 1)[-1])
    if "不是" in text and "而是" in text:
        candidates.append(text.rsplit("而是", 1)[-1])
    candidates.append(_compress_segment_title(text))
    for clause in re.split(r"[，,。！？!?；;：:]\s*", text):
        clause = clause.strip()
        if 4 <= len(clause) <= 22:
            candidates.append(clause)
    candidates.append(_condense_core_summary(text))
    candidates.append(global_title)

    for candidate in candidates:
        candidate = _compress_segment_title(_clean_title_text(candidate))
        candidate = re.sub(r"^(所以|但是|因为|这说明|换句话说|先看|第一条|第二条|第三条)[，,:：\s]*", "", candidate)
        if not candidate or _is_title_noise(candidate):
            continue
        if len(candidate) > 18:
            candidate = _condense_core_summary(candidate) or candidate[:18]
        if candidate and candidate != previous:
            return candidate
    return global_title if global_title != previous else "换个角度看"


def _compress_segment_title(text: str) -> str:
    clean = _clean_title_text(text)
    lower = clean.lower()
    if "混沌测试" in clean or "chaos" in lower:
        return "Agent先过混沌测试"
    if ("venturebeat" in lower or "报道" in clean) and ("自信" in clean or "代理" in clean or "agent" in lower):
        return "别让Agent自信犯错"
    if ("anthropic" in clean or "Claude" in clean) and ("增长" in clean or "10" in clean):
        return "Anthropic增长靠信任"
    if ("Claude" in clean or "Opus" in clean) and ("前沿" in clean or "frontier" in lower):
        return "Claude继续冲前沿"
    if "DeepSeek" in clean:
        return "开源模型继续追赶"
    if "开发者" in clean and ("答案" in clean or "落地" in clean):
        return "开发者要看落地"
    clean = re.sub(r"^(?:[A-Za-z][A-Za-z0-9 ._-]{2,20})?(?:今天)?(?:报道|显示|提到|写道)[了一个一种]*", "", clean)
    clean = clean.strip(" ：:，,。.")
    if "——" in clean:
        clean = clean.split("——", 1)[0].strip()
    if len(clean) > 18:
        for part in re.split(r"[，,。；;：:]", clean):
            part = part.strip()
            if 4 <= len(part) <= 18:
                return part
    return clean


def _segment_title_timeline(state: PipiState, duration: float) -> list[dict[str, float | str]]:
    if not state.final_script or not state.voice_clips:
        return []
    voice_by_seg = {clip.segment_id: clip for clip in state.voice_clips}
    gap = 0.08
    start = 0.0
    rows: list[dict[str, float | str]] = []
    previous = ""
    segments = list(state.final_script.segments)
    for idx, seg in enumerate(segments):
        clip = voice_by_seg.get(seg.seg_id)
        if clip is None:
            continue
        end = min(duration, start + max(0.4, float(clip.duration)) + (0.0 if idx == len(segments) - 1 else gap))
        title = _segment_title_text(state, seg, previous)
        if end > start:
            rows.append({"start": round(start, 3), "end": round(end, 3), "title": title})
            previous = title
        start = end
        if start >= duration:
            break
    if rows and rows[-1]["end"] < duration:
        rows[-1]["end"] = round(duration, 3)
    return rows


def _draw_dynamic_title_overlay(
    state: PipiState,
    out_path: Path,
    *,
    title: str,
    width: int,
    height: int,
    rects: dict[str, int],
) -> None:
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    title_y = rects["title_y"]
    _draw_title_block(draw, state, x=72, y=title_y + 32, width=width - 144, height=height - title_y - 120, title=title)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path)


def _draw_bottom_title(state: PipiState, out_path: Path, *, width: int, height: int) -> None:
    brand = state.brand.get("visual_brand", {}) if state.brand else {}
    colors = brand.get("colors", {})
    bg = _hex(colors.get("bg_dark", "#08090D"))
    text = _hex(colors.get("text", "#FFFFFF"))
    accent = _hex(colors.get("accent", "#FFD60A"))
    primary = _hex(colors.get("primary", "#FF3B30"))

    img = Image.new("RGBA", (width, height), (*bg, 255))
    draw = ImageDraw.Draw(img)

    # Subtle structure: top rail, label, and large readable title.
    draw.rectangle([(0, 0), (width, 5)], fill=(*accent, 255))
    draw.rectangle([(0, 5), (width, 18)], fill=(*primary, 255))
    draw.rectangle([(0, 18), (width, height)], fill=(*bg, 255))

    label_font = _load_font(34)
    small_font = _load_font(28)

    label = state.brand.get("channel_name", "Pipi") if state.brand else "Pipi"
    draw.text((56, 44), label.upper(), font=label_font, fill=(*accent, 255))
    draw.text((56 + _text_w(label.upper(), label_font, draw) + 18, 49), "AI NEWS BRIEF", font=small_font, fill=(185, 190, 202, 255))

    _draw_title_block(draw, state, x=56, y=112, width=width - 112, height=height - 132)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path)


def apply_editorial_layout(in_path: Path, out_path: Path, state: PipiState) -> bool:
    """Apply the configured show layout to a video while preserving audio."""
    if not is_layout_enabled(state):
        return False
    sb = state.storyboard
    if sb is None:
        return False
    width, height = sb.resolution
    if (width, height) != (1080, 1920):
        return False

    cfg = layout_config(state)
    preset = str(cfg.get("preset") or "frontier")
    if preset != "frontier":
        return False

    fps = int(sb.fps or 30)
    rects = _layout_rects(cfg, width, height)
    overlay_png = out_path.parent / "layout_frame.png"

    duration = _probe_video_duration(in_path)
    if duration is None:
        state.add_error(
            agent="render",
            severity="warning",
            message="layout pass skipped: could not probe input duration",
        )
        return False
    dynamic_titles = bool(cfg.get("dynamic_segment_title", False))
    title_timeline = _segment_title_timeline(state, duration) if dynamic_titles else []
    _draw_frame_overlay(
        state,
        overlay_png,
        width=width,
        height=height,
        rects=rects,
        draw_static_title=not title_timeline,
    )
    title_pngs: list[Path] = []
    for idx, row in enumerate(title_timeline):
        title_png = out_path.parent / f"layout_title_{idx:02d}.png"
        _draw_dynamic_title_overlay(
            state,
            title_png,
            title=str(row["title"]),
            width=width,
            height=height,
            rects=rects,
        )
        title_pngs.append(title_png)

    bg_color = _ffmpeg_color(str(cfg.get("background", "#08090D")))
    filter_complex = (
        f"color=c={bg_color}:s={width}x{height}:r={fps}:d={duration:.3f}[bg];"
        f"{_main_window_filter(rects)};"
        f"[bg][main]overlay={rects['main_x']}:{rects['main_y']}:shortest=1[base];"
        f"[1:v]scale={width}:{height},format=rgba[ui];"
        f"[base][ui]overlay=0:0:shortest=1[vui]"
    )
    previous_label = "vui"
    for idx, row in enumerate(title_timeline):
        input_idx = idx + 2
        out_label = "outv" if idx == len(title_timeline) - 1 else f"vtitle{idx}"
        filter_complex += (
            f";[{input_idx}:v]scale={width}:{height},format=rgba[title{idx}];"
            f"[{previous_label}][title{idx}]overlay=0:0:enable='between(t,{float(row['start']):.3f},{float(row['end']):.3f})'[{out_label}]"
        )
        previous_label = out_label
    if not title_timeline:
        filter_complex += ";[vui]null[outv]"
    cmd = [
        "ffmpeg", "-y",
        "-i", str(in_path),
        "-loop", "1",
        "-t", f"{duration:.3f}",
        "-i", str(overlay_png),
        *[
            item
            for title_png in title_pngs
            for item in ("-loop", "1", "-t", f"{duration:.3f}", "-i", str(title_png))
        ],
        "-filter_complex", filter_complex,
        "-map", "[outv]",
        "-map", "0:a?",
        "-c:v", "libx264",
        "-preset", "fast",
        "-pix_fmt", "yuv420p",
        "-c:a", "copy",
        "-shortest",
        "-t", f"{duration:.3f}",
        "-movflags", "+faststart",
        str(out_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if proc.returncode != 0:
        state.add_error(
            agent="render",
            severity="warning",
            message=f"layout pass failed, fallback to full-screen video: {proc.stderr[:300]}",
        )
        return False
    return True
