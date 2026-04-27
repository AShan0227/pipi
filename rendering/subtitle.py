"""字幕生成 - 综艺级 ASS

策略：
1. 优先 faster-whisper / whisperx 词级时间戳（精准）
2. 回落 segment 平均切分（简单可靠）

样式系统：speaker 色卡 + fullscreen + golden_quote 多套
"""
from __future__ import annotations

import os
import subprocess
import wave
from pathlib import Path

import pysubs2

from core.state import PipiState, Speaker


DEFAULT_CN_FONT = os.getenv("PIPI_CAPTION_FONT", "PingFang SC")


def _styles(brand: dict):
    colors = brand.get("visual_brand", {}).get("colors", {})
    fontname = DEFAULT_CN_FONT

    def to_ass(hex_color: str) -> str:
        c = hex_color.lstrip("#")
        if len(c) == 6:
            r, g, b = c[0:2], c[2:4], c[4:6]
            return f"&H00{b}{g}{r}".upper()
        return "&H00FFFFFF"

    return {
        "default": pysubs2.SSAStyle(
            fontname=fontname,
            fontsize=72,
            primarycolor=to_ass(colors.get("text", "#FFFFFF")),
            outlinecolor="&H00000000",
            backcolor="&H80000000",
            bold=1, outline=4, shadow=2,
            alignment=2, marginv=120,
        ),
        "old_p": pysubs2.SSAStyle(
            fontname=fontname, fontsize=72,
            primarycolor=to_ass(colors.get("speaker_a", "#2DD4BF")),
            outlinecolor="&H00000000", outline=4, shadow=2, bold=1,
            alignment=2, marginv=120,
        ),
        "xiao_pi": pysubs2.SSAStyle(
            fontname=fontname, fontsize=72,
            primarycolor=to_ass(colors.get("speaker_b", "#FBBF24")),
            outlinecolor="&H00000000", outline=4, shadow=2, bold=1,
            alignment=2, marginv=120,
        ),
        "fullscreen": pysubs2.SSAStyle(
            fontname=fontname, fontsize=140,
            primarycolor=to_ass(colors.get("accent", "#FFD60A")),
            outlinecolor=to_ass(colors.get("primary", "#FF3B30")),
            outline=8, shadow=4, bold=1,
            alignment=5,
        ),
        "golden_quote": pysubs2.SSAStyle(
            fontname=fontname, fontsize=96,
            primarycolor=to_ass(colors.get("accent", "#FFD60A")),
            outlinecolor=to_ass(colors.get("primary", "#FF3B30")),
            backcolor="&HE0000000",
            outline=6, shadow=3, bold=1,
            alignment=5, borderstyle=4,
        ),
    }


def _word_timestamps_whisper(audio_path: str, language: str = "zh") -> list[dict]:
    """用 faster-whisper 做词级时间戳；失败返回 []"""
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        return []

    model_name = os.getenv("WHISPERX_MODEL", "small")
    try:
        model = WhisperModel(model_name, device="cpu", compute_type="int8")
        segments, _info = model.transcribe(
            audio_path, language=language,
            word_timestamps=True, vad_filter=True,
        )
        out = []
        for seg in segments:
            for w in (seg.words or []):
                out.append({"word": w.word, "start": w.start, "end": w.end})
        return out
    except Exception:
        return []


def _pick_speaker_style(speaker: Speaker, dialogue_mode: str) -> str:
    if dialogue_mode == "duo":
        if speaker == Speaker.OLD_P:
            return "old_p"
        if speaker == Speaker.XIAO_PI:
            return "xiao_pi"
    return "default"


def build_ass_from_state(state: PipiState, out_path: Path) -> Path:
    if not state.final_script:
        return out_path

    subs = pysubs2.SSAFile()
    subs.info["PlayResX"] = state.storyboard.resolution[0] if state.storyboard else 1080
    subs.info["PlayResY"] = state.storyboard.resolution[1] if state.storyboard else 1920

    for name, style in _styles(state.brand).items():
        subs.styles[name] = style

    voice_by_seg = {vc.segment_id: vc for vc in state.voice_clips}

    use_whisper = os.getenv("PIPI_WHISPER", "0") == "1"

    cursor_ms = 0
    for seg in state.final_script.segments:
        vc = voice_by_seg.get(seg.seg_id)
        duration = vc.duration if vc else (seg.estimated_duration or 2.0)
        duration_ms = int(duration * 1000)

        if seg.caption_style == "fullscreen":
            style = "fullscreen"
        elif seg.caption_style == "golden_quote":
            style = "golden_quote"
        else:
            style = _pick_speaker_style(seg.speaker, state.dialogue_mode)

        words: list[dict] = []
        if use_whisper and vc:
            words = _word_timestamps_whisper(vc.audio_path)

        if words:
            group_size = 6
            for i in range(0, len(words), group_size):
                group = words[i:i + group_size]
                text = "".join(w["word"] for w in group).strip()
                if not text:
                    continue
                start = cursor_ms + int(group[0]["start"] * 1000)
                end = cursor_ms + int(group[-1]["end"] * 1000)
                subs.events.append(pysubs2.SSAEvent(
                    start=start, end=end, text=text, style=style,
                ))
        else:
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
                subs.events.append(pysubs2.SSAEvent(
                    start=t, end=t + per_chunk, text=chunk.strip(), style=style,
                ))
                t += per_chunk

        cursor_ms += duration_ms + 200

    out_path.parent.mkdir(parents=True, exist_ok=True)
    subs.save(str(out_path), format_="ass")
    return out_path
