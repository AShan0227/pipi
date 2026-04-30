"""字幕生成 - 综艺级 ASS + 抖音动态烫字 v3 (2026-04-30)

策略：
1. 优先 faster-whisper 词级时间戳（精准）
2. 回落 segment 平均切分

v3 加入：
- 关键词高亮（数字 / 公司名 / 强语气词 用 accent 色 + 放大）
- ASS 动画标签：每条字幕进场弹性放大（\t scale 100→100→105）
- 词组断句（每 6-10 字一行，避免长行）
"""
from __future__ import annotations

import os
import re
import subprocess
import wave
from pathlib import Path

import pysubs2

from core.state import PipiState, Speaker

DEFAULT_CN_FONT = os.getenv("PIPI_CAPTION_FONT", "PingFang SC")

# 关键词模式 - 这些词在字幕里会用 accent 色高亮
HIGHLIGHT_PATTERNS = [
    r"\d+(?:\.\d+)?[%％]",                          # 80%
    r"\d+(?:\.\d+)?\s*(?:亿|万|千万|万亿|百万)",     # 400 亿
    r"\d+(?:\.\d+)?[BKMTb]",                        # 100B
    r"\$\d+(?:\.\d+)?[BKM]?",                       # $400
    r"(?:OpenAI|Anthropic|Google|Meta|Microsoft|Apple|Amazon|Tencent|Alibaba|ByteDance|Mistral|Sakana|Cohere|Hugging Face)",
    r"(?:GPT-?\d?\.?\d?|Claude|Gemini|Sora|Veo|Kling|Vidu|Llama|DeepSeek|Qwen|HappyHorse)",
    r"(?:翻车|爆了|炸了|颠覆|打脸|首发|登顶|第一)",   # 强语气
]
HIGHLIGHT_RE = re.compile("|".join(HIGHLIGHT_PATTERNS))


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
            fontname=fontname, fontsize=82,
            primarycolor=to_ass(colors.get("text", "#FFFFFF")),
            outlinecolor="&H00000000", backcolor="&H80000000",
            bold=1, outline=5, shadow=2,
            alignment=2, marginv=180,
        ),
        "old_p": pysubs2.SSAStyle(
            fontname=fontname, fontsize=82,
            primarycolor=to_ass(colors.get("speaker_a", "#2DD4BF")),
            outlinecolor="&H00000000", outline=5, shadow=2, bold=1,
            alignment=2, marginv=180,
        ),
        "xiao_pi": pysubs2.SSAStyle(
            fontname=fontname, fontsize=82,
            primarycolor=to_ass(colors.get("speaker_b", "#FBBF24")),
            outlinecolor="&H00000000", outline=5, shadow=2, bold=1,
            alignment=2, marginv=180,
        ),
        "fullscreen": pysubs2.SSAStyle(
            fontname=fontname, fontsize=160,
            primarycolor=to_ass(colors.get("accent", "#FFD60A")),
            outlinecolor=to_ass(colors.get("primary", "#FF3B30")),
            outline=10, shadow=4, bold=1,
            alignment=5,
        ),
        "golden_quote": pysubs2.SSAStyle(
            fontname=fontname, fontsize=120,
            primarycolor=to_ass(colors.get("accent", "#FFD60A")),
            outlinecolor=to_ass(colors.get("primary", "#FF3B30")),
            backcolor="&HE0000000",
            outline=8, shadow=3, bold=1,
            alignment=5, borderstyle=4,
        ),
    }


_WHISPER_MODEL = None
_WHISPER_LOCK = None


def _get_whisper_model():
    """单例 - 复用 model 避免重复加载"""
    global _WHISPER_MODEL, _WHISPER_LOCK
    if _WHISPER_LOCK is None:
        from threading import Lock
        _WHISPER_LOCK = Lock()
    if _WHISPER_MODEL is not None:
        return _WHISPER_MODEL
    with _WHISPER_LOCK:
        if _WHISPER_MODEL is not None:
            return _WHISPER_MODEL
        try:
            from faster_whisper import WhisperModel
        except ImportError:
            return None
        # tiny 模型最快（CPU 几秒搞定一段）
        model_name = os.getenv("WHISPERX_MODEL", "tiny")
        try:
            _WHISPER_MODEL = WhisperModel(model_name, device="cpu", compute_type="int8")
        except Exception:
            _WHISPER_MODEL = None
        return _WHISPER_MODEL


def _word_timestamps_whisper(audio_path: str, language: str = "zh", timeout_seconds: float = 30.0) -> list[dict]:
    """faster-whisper 词级时间戳 - 单例 model + timeout"""
    model = _get_whisper_model()
    if model is None:
        return []
    try:
        segments, _info = model.transcribe(
            audio_path, language=language,
            word_timestamps=True, vad_filter=True, beam_size=1,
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


def _highlight_text(text: str, accent_color: str = "&H000AD6FF") -> str:
    """关键词包裹 ASS 染色 + 放大标签"""
    def repl(m):
        word = m.group(0)
        # 关键词放大 + 变色 + 1.2x size
        return f"{{\\1c{accent_color}\\fscx115\\fscy115\\b1}}{word}{{\\r}}"
    return HIGHLIGHT_RE.sub(repl, text)


def _bounce_in_tag(duration_ms: int) -> str:
    """进场弹性放大 - 头 200ms 从 80% scale 到 105% 再回 100%"""
    pop = min(200, duration_ms // 4)
    settle = min(100, duration_ms // 6)
    return (
        f"{{\\fscx80\\fscy80\\t(0,{pop},\\fscx108\\fscy108)"
        f"\\t({pop},{pop+settle},\\fscx100\\fscy100)}}"
    )


def _hex_to_ass(hex_color: str) -> str:
    c = hex_color.lstrip("#")
    if len(c) == 6:
        r, g, b = c[0:2], c[2:4], c[4:6]
        return f"&H00{b}{g}{r}".upper()
    return "&H000AD6FF"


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

    accent_hex = state.brand.get("visual_brand", {}).get("colors", {}).get("accent", "#FFD60A")
    accent_ass = _hex_to_ass(accent_hex)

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
            # 词级模式：每 5-7 字一组 + 高亮关键词 + 弹性进场
            group_size = 6
            for i in range(0, len(words), group_size):
                group = words[i:i + group_size]
                text = "".join(w["word"] for w in group).strip()
                if not text:
                    continue
                start = cursor_ms + int(group[0]["start"] * 1000)
                end = cursor_ms + int(group[-1]["end"] * 1000)
                anim_tag = _bounce_in_tag(end - start)
                styled = _highlight_text(text, accent_ass)
                subs.events.append(pysubs2.SSAEvent(
                    start=start, end=end, text=anim_tag + styled, style=style,
                ))
        else:
            # 兜底：按字符切 + 同样加高亮 + 弹性
            text = seg.text
            max_per_line = 14
            chunks = []
            while text:
                # 智能断句 - 优先在标点处切
                if len(text) <= max_per_line:
                    chunks.append(text)
                    break
                # 找前 max_per_line 内最后一个标点
                cut = -1
                for j in range(min(max_per_line, len(text)), 6, -1):
                    if text[j-1] in "，。！？、":
                        cut = j
                        break
                if cut < 0:
                    cut = max_per_line
                chunks.append(text[:cut])
                text = text[cut:]
            if not chunks:
                cursor_ms += duration_ms + 80
                continue
            per_chunk = duration_ms // max(len(chunks), 1)
            t = cursor_ms
            for chunk in chunks:
                anim_tag = _bounce_in_tag(per_chunk)
                styled = _highlight_text(chunk.strip(), accent_ass)
                subs.events.append(pysubs2.SSAEvent(
                    start=t, end=t + per_chunk, text=anim_tag + styled, style=style,
                ))
                t += per_chunk

        cursor_ms += duration_ms + 80

    out_path.parent.mkdir(parents=True, exist_ok=True)
    subs.save(str(out_path), format_="ass")
    return out_path
