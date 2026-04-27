"""字幕生成 - 综艺级 ASS

策略：
1. 直接从 final_script.segments 生成 ASS（最快）
2. 或者用 WhisperX 从配音音频转录得到精确词级时间戳（更准）

当前：方案 1（用 segment 时间累加）。WhisperX 留 hook，未来切换。
"""
from __future__ import annotations

from pathlib import Path

import pysubs2

from core.state import PipiState, Speaker

# ASS 样式（综艺感）
def _styles(brand: dict):
    colors = brand.get("visual_brand", {}).get("colors", {})

    def to_ass(hex_color: str) -> str:
        c = hex_color.lstrip("#")
        if len(c) == 6:
            r, g, b = c[0:2], c[2:4], c[4:6]
            # ASS 用 BGR + alpha 00
            return f"&H00{b}{g}{r}".upper()
        return "&H00FFFFFF"

    return {
        "default": pysubs2.SSAStyle(
            fontname="PingFang SC",
            fontsize=72,
            primarycolor=to_ass(colors.get("text", "#FFFFFF")),
            outlinecolor="&H00000000",
            backcolor="&H80000000",
            bold=1, outline=4, shadow=2,
            alignment=2,  # bottom center
            marginv=120,
        ),
        "old_p": pysubs2.SSAStyle(
            fontname="PingFang SC", fontsize=72,
            primarycolor=to_ass(colors.get("speaker_a", "#2DD4BF")),
            outlinecolor="&H00000000", outline=4, shadow=2, bold=1,
            alignment=2, marginv=120,
        ),
        "xiao_pi": pysubs2.SSAStyle(
            fontname="PingFang SC", fontsize=72,
            primarycolor=to_ass(colors.get("speaker_b", "#FBBF24")),
            outlinecolor="&H00000000", outline=4, shadow=2, bold=1,
            alignment=2, marginv=120,
        ),
        "fullscreen": pysubs2.SSAStyle(
            fontname="PingFang SC", fontsize=140,
            primarycolor=to_ass(colors.get("accent", "#FFD60A")),
            outlinecolor=to_ass(colors.get("primary", "#FF3B30")),
            outline=8, shadow=4, bold=1,
            alignment=5,  # 中心
        ),
        "golden_quote": pysubs2.SSAStyle(
            fontname="PingFang SC", fontsize=96,
            primarycolor=to_ass(colors.get("accent", "#FFD60A")),
            outlinecolor=to_ass(colors.get("primary", "#FF3B30")),
            backcolor="&HE0000000",
            outline=6, shadow=3, bold=1,
            alignment=5, borderstyle=4,
        ),
    }


def build_ass_from_state(state: PipiState, out_path: Path) -> Path:
    if not state.final_script:
        return out_path

    subs = pysubs2.SSAFile()
    subs.info["PlayResX"] = state.storyboard.resolution[0] if state.storyboard else 1080
    subs.info["PlayResY"] = state.storyboard.resolution[1] if state.storyboard else 1920

    for name, style in _styles(state.brand).items():
        subs.styles[name] = style

    voice_by_seg = {vc.segment_id: vc for vc in state.voice_clips}
    cursor_ms = 0
    for seg in state.final_script.segments:
        vc = voice_by_seg.get(seg.seg_id)
        duration = vc.duration if vc else (seg.estimated_duration or 2.0)
        duration_ms = int(duration * 1000)

        # 选样式
        style = "default"
        if seg.caption_style == "fullscreen":
            style = "fullscreen"
        elif seg.caption_style == "golden_quote":
            style = "golden_quote"
        elif state.dialogue_mode == "duo":
            if seg.speaker == Speaker.OLD_P:
                style = "old_p"
            elif seg.speaker == Speaker.XIAO_PI:
                style = "xiao_pi"

        # 长文本切分，每行不超过 18 个字
        text = seg.text
        max_per_line = 18
        chunks = []
        while text:
            chunks.append(text[:max_per_line])
            text = text[max_per_line:]
        if not chunks:
            cursor_ms += duration_ms + 200
            continue

        per_chunk = duration_ms // max(len(chunks), 1)
        t = cursor_ms
        for chunk in chunks:
            evt = pysubs2.SSAEvent(
                start=t,
                end=t + per_chunk,
                text=chunk.strip(),
                style=style,
            )
            subs.events.append(evt)
            t += per_chunk

        cursor_ms += duration_ms + 200  # 段间停顿

    out_path.parent.mkdir(parents=True, exist_ok=True)
    subs.save(str(out_path), format_="ass")
    return out_path
