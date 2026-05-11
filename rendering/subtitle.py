"""字幕生成 - 综艺级 ASS + 抖音动态烫字 v3 (2026-04-30)

策略：
1. 优先 faster-whisper 词级时间戳（精准）
2. 回落 segment 平均切分

v3 加入：
- 关键词高亮（数字 / 公司名 / 强语气词 用 accent 色）
- ASS 动画标签：每条字幕进场弹性放大（\t scale 100→100→105）
- 词组断句（每 6-10 字一行，避免长行）
"""
from __future__ import annotations

import os
import re
import subprocess
import wave
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from pathlib import Path

import pysubs2

from core.state import PipiState, Speaker
from rendering.layout import subtitle_y_ratio

DEFAULT_CN_FONT = os.getenv("PIPI_CAPTION_FONT", "Hiragino Sans GB")
DEFAULT_INTER_SEGMENT_GAP_SECONDS = 0.08
MAIN_CAPTION_Y_RATIO = 0.75
MAIN_CAPTION_SAFE_X_RATIO = 0.085
MAIN_CAPTION_FONT_SIZE = 94

# 关键词模式 - 这些词在字幕里会用 accent 色高亮
HIGHLIGHT_PATTERNS = [
    r"\d+(?:\.\d+)?[%％]",                          # 80%
    r"\d+(?:\.\d+)?\s*(?:亿|万|千万|万亿|百万)",     # 400 亿
    r"\d+(?:\.\d+)?[BKMTb]",                        # 100B
    r"\$\d+(?:\.\d+)?[BKM]?",                       # $400
    r"(?:OpenAI|Anthropic|Google|Meta|Microsoft|Apple|Amazon|Tencent|Alibaba|ByteDance|Mistral|Sakana|Cohere|Hugging Face|ElevenLabs|DeepMind|CAISI|xAI)",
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

    text_color = to_ass(colors.get("text", "#FFFFFF"))
    speaker_a_color = to_ass(colors.get("speaker_a", "#2DD4BF"))
    speaker_b_color = to_ass(colors.get("speaker_b", "#FBBF24"))
    outline_color = "&H00000000"

    return {
        "Default": pysubs2.SSAStyle(
            fontname=fontname, fontsize=MAIN_CAPTION_FONT_SIZE,
            primarycolor=text_color,
            outlinecolor=outline_color, backcolor="&H80000000",
            bold=1, outline=6, shadow=2,
            alignment=5, marginl=92, marginr=92, marginv=0,
        ),
        "old_p": pysubs2.SSAStyle(
            fontname=fontname, fontsize=MAIN_CAPTION_FONT_SIZE,
            primarycolor=speaker_a_color,
            outlinecolor=outline_color, outline=6, shadow=2, bold=1,
            alignment=5, marginl=92, marginr=92, marginv=0,
        ),
        "xiao_pi": pysubs2.SSAStyle(
            fontname=fontname, fontsize=MAIN_CAPTION_FONT_SIZE,
            primarycolor=speaker_b_color,
            outlinecolor=outline_color, outline=6, shadow=2, bold=1,
            alignment=5, marginl=92, marginr=92, marginv=0,
        ),
        "fullscreen": pysubs2.SSAStyle(
            fontname=fontname, fontsize=MAIN_CAPTION_FONT_SIZE,
            primarycolor=text_color,
            outlinecolor=outline_color,
            outline=6, shadow=2, bold=1,
            alignment=5,
        ),
        "golden_quote": pysubs2.SSAStyle(
            fontname=fontname, fontsize=MAIN_CAPTION_FONT_SIZE,
            primarycolor=text_color,
            outlinecolor=outline_color,
            backcolor="&HE0000000",
            outline=6, shadow=2, bold=1,
            alignment=5, borderstyle=4,
        ),
    }


_WHISPER_MODEL = None
_WHISPER_LOCK = None
_WHISPER_MODEL_KEY = None


def _get_whisper_model(
    *,
    model_name: str | None = None,
    device: str | None = None,
    compute_type: str | None = None,
):
    """单例 - 复用 model 避免重复加载"""
    global _WHISPER_MODEL, _WHISPER_LOCK, _WHISPER_MODEL_KEY
    if _WHISPER_LOCK is None:
        from threading import Lock
        _WHISPER_LOCK = Lock()
    model_name = model_name or os.getenv("PIPI_WHISPER_MODEL", os.getenv("WHISPERX_MODEL", "tiny"))
    device = device or os.getenv("PIPI_WHISPER_DEVICE", "cpu")
    compute_type = compute_type or os.getenv("PIPI_WHISPER_COMPUTE_TYPE", "int8")
    key = (model_name, device, compute_type)
    if _WHISPER_MODEL is not None and _WHISPER_MODEL_KEY == key:
        return _WHISPER_MODEL
    with _WHISPER_LOCK:
        if _WHISPER_MODEL is not None and _WHISPER_MODEL_KEY == key:
            return _WHISPER_MODEL
        # ctranslate2/onnxruntime can load different OpenMP runtimes on macOS.
        # The local subtitle pass is CPU-light, so prefer a stable single-thread
        # setup over crashing during subtitle generation.
        os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
        os.environ.setdefault("OMP_NUM_THREADS", "1")
        try:
            from faster_whisper import WhisperModel
        except ImportError:
            return None
        try:
            _WHISPER_MODEL = WhisperModel(model_name, device=device, compute_type=compute_type)
            _WHISPER_MODEL_KEY = key
        except Exception:
            _WHISPER_MODEL = None
            _WHISPER_MODEL_KEY = None
        return _WHISPER_MODEL


def _word_timestamps_whisper(
    audio_path: str,
    language: str = "zh",
    timeout_seconds: float = 30.0,
    *,
    model_name: str | None = None,
    device: str | None = None,
    compute_type: str | None = None,
) -> list[dict]:
    """faster-whisper 词级时间戳 - 单例 model + timeout"""
    model = _get_whisper_model(model_name=model_name, device=device, compute_type=compute_type)
    if model is None:
        return []

    def transcribe_words() -> list[dict]:
        segments, _info = model.transcribe(
            audio_path, language=language,
            word_timestamps=True, vad_filter=True, beam_size=1,
        )
        out = []
        for seg in segments:
            for w in (seg.words or []):
                word = str(getattr(w, "word", "") or "").strip()
                if not word:
                    continue
                out.append({"word": word, "start": float(w.start), "end": float(w.end)})
        return out

    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(transcribe_words).result(timeout=timeout_seconds)
    except (Exception, TimeoutError):
        return []


def _pick_speaker_style(speaker: Speaker, dialogue_mode: str) -> str:
    if dialogue_mode == "duo":
        if speaker == Speaker.OLD_P:
            return "old_p"
        if speaker == Speaker.XIAO_PI:
            return "xiao_pi"
    return "Default"


def _highlight_text(text: str, accent_color: str = "&H000AD6FF", reset_tag: str = r"\r") -> str:
    """Keep captions visually uniform; highlights are handled by pacing, not color."""
    return text


def _bounce_in_tag(duration_ms: int) -> str:
    """Subtitle motion is off by default.

    Scaling ASS subtitles every phrase can read as frame jitter in vertical
    videos, especially on top of screenshot/text-heavy shots.
    """
    if os.getenv("PIPI_CAPTION_BOUNCE", "0") != "1":
        return ""
    pop = min(120, duration_ms // 5)
    return f"{{\\fscx96\\fscy96\\t(0,{pop},\\fscx100\\fscy100)}}"


def _hex_to_ass(hex_color: str) -> str:
    c = hex_color.lstrip("#")
    if len(c) == 6:
        r, g, b = c[0:2], c[2:4], c[4:6]
        return f"&H00{b}{g}{r}".upper()
    return "&H000AD6FF"


CAPTION_PROTECTED_PHRASES = [
    "TrustedAccessforCyber",
    "GPT-5.5-Cyber",
    "OpenAI推出",
    "ActCam零样本控制",
    "UniPool和EMO",
    "企业服务公司",
    "企业基础设施",
    "AI 公司",
    "真实业务流程",
    "拼的不是",
    "演示视频",
    "国家安全测试",
    "金融智能体",
    "年化收入",
    "AI 服务公司",
    "服务公司",
    "融资材料",
    "财务模型",
    "智能体",
    "自我改进智能体",
    "安全研究员",
    "验证过的",
    "模型刷榜",
    "模型参数",
    "视频生成",
    "零样本控制",
    "可控生成",
    "可信部署",
    "安全访问",
    "自我评估",
    "开源社区",
    "军备竞赛",
    "技术谎言",
    "学术预印本",
    "来自某个被忽略的",
    "被忽略的",
    "学术预印本的89K",
    "对比数据",
    "亿美元大单",
    "谁才是赢家",
    "赢家",
    "安全会不会成为",
    "下一条我会讲为什么",
    "为什么OpenAI的",
]

_PROTECTED_RE = "|".join(re.escape(p) for p in sorted(CAPTION_PROTECTED_PHRASES, key=len, reverse=True))

TOKEN_RE = re.compile(
    rf"(?:{_PROTECTED_RE})"
    r"|[A-Za-z][A-Za-z0-9.+]*(?:[-'][A-Za-z0-9.+]+)*"
    r"|\d+(?:\.\d+)?(?:[%％A-Za-z]+)?"
    r"|[“”‘’\"'（）()《》〈〉【】\[\]]"
    r"|——|--|—"
    r"|[\u4e00-\u9fff]"
    r"|[，。！？、：；,.!?;:]"
    r"|\s+"
    r"|."
)

HARD_PUNCT = set("。！？!?")
SOFT_PUNCT = set("，、；;：:")
OPENING_QUOTES = set("“‘\"'（(《〈【[")
CLOSING_QUOTES = set("”’\"'）)》〉】]")
CN_GLUE_PREFIX = set("的地得了着过吗呢吧啊呀")
CN_GLUE_SUFFIX = set("第这那每某谁别再但和与及或、")


def _is_ascii_word(token: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9.+]+(?:[-'][A-Za-z0-9.+]+)*", token))


_ASCII_WORD_BOUNDARY_HINTS = [
    "Anthropic", "OpenAI", "DeepSeek", "Claude", "Gemini", "Google", "Meta",
    "Microsoft", "Amazon", "Nvidia", "Hugging", "Face", "GPT",
    "growing", "growth", "revenue", "while", "everyone", "else", "laying",
    "is", "off", "their", "workforce", "year", "month", "model", "models", "agent",
    "agents", "safety", "trust", "source", "video",
]


def _split_oversized_ascii_token(token: str, max_visible: int = 12) -> list[str]:
    if not _is_ascii_word(token) or _visible_len(token) <= max_visible:
        return [token]
    spaced = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", token)
    spaced = re.sub(r"(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])", " ", spaced)
    for hint in sorted(_ASCII_WORD_BOUNDARY_HINTS, key=len, reverse=True):
        spaced = re.sub(f"(?i)({re.escape(hint)})", r" \1 ", spaced)
    spaced = re.sub(r"\b(\d+)\s+x\b", r"\1x", spaced, flags=re.I)
    parts = [part for part in re.split(r"\s+", spaced.strip()) if part]
    if len(parts) <= 1:
        parts = [token[i:i + max_visible] for i in range(0, len(token), max_visible)]

    out: list[str] = []
    for part in parts:
        if _visible_len(part) <= max_visible:
            out.append(part)
            continue
        out.extend(part[i:i + max_visible] for i in range(0, len(part), max_visible))
    return [part for part in out if part]


def _visible_len(text: str) -> int:
    length = 0.0
    for ch in text.replace(" ", ""):
        if ch in "，。！？、：；,.!?;:———-":
            length += 0.25
        elif ch.isascii():
            length += 0.78
        else:
            length += 1.0
    return int(round(length))


def _normalize_caption_text(text: str) -> str:
    out = str(text or "")
    replacements = {
        "TrustedAccessforCyber": "Trusted Access for Cyber",
        "TrustedAccess": "Trusted Access",
        "GPT5.5Cyber": "GPT-5.5-Cyber",
    }
    for old, new in replacements.items():
        out = out.replace(old, new)
    out = out.replace("——", "，").replace("--", "，").replace("—", "，")
    out = re.sub(r"\s+", " ", out).strip()
    out = re.sub(r"([，、：；;:,])\s*([。！？!?])", r"\2", out)
    out = re.sub(r"([。！？!?])\s*([。！？!?])+", r"\1", out)
    out = re.sub(r"([，、：；;:,])\s*$", "", out)
    return out


def _strip_caption_output_punctuation(text: str) -> str:
    """Final display text uses clean speech chunks without punctuation marks."""
    out = str(text or "")
    out = re.sub(r"[，。！？、：；,!?;:]+", "", out)
    out = re.sub(r"(?<![A-Za-z0-9])\.|\.(?![A-Za-z0-9])", "", out)
    out = re.sub(r"[“”‘’\"'（）()《》〈〉【】\[\]]", "", out)
    out = out.replace("——", "").replace("--", "").replace("—", "")
    return re.sub(r"\s+", " ", out).strip()


def _caption_tokens(text: str) -> list[str]:
    tokens: list[str] = []
    for tok in TOKEN_RE.findall(_normalize_caption_text(text)):
        if not tok or tok.isspace():
            continue
        tokens.extend(_split_oversized_ascii_token(tok))
    return tokens


def _join_caption_tokens(tokens: list[str]) -> str:
    text = ""
    for token in tokens:
        if not token:
            continue
        if _is_ascii_word(token):
            if text and _is_ascii_word(text[-1]):
                text += " "
            text += token
        else:
            text += token
    return text.strip()


def _is_punct(token: str) -> bool:
    return token in HARD_PUNCT or token in SOFT_PUNCT or token in {"——", "--", "—"}


def _break_score(tokens: list[str], idx: int, target_len: int) -> float:
    left = _join_caption_tokens(tokens[:idx])
    right = _join_caption_tokens(tokens[idx:])
    left_len = _visible_len(left)
    right_len = _visible_len(right)
    if left_len < 3:
        return -1000

    prev = tokens[idx - 1]
    nxt = tokens[idx] if idx < len(tokens) else ""
    score = -abs(left_len - target_len) * 1.35

    if prev in SOFT_PUNCT or prev in {"——", "--", "—"}:
        score += 14
    if prev in HARD_PUNCT:
        score += 20
    if _is_ascii_word(prev) or re.fullmatch(r"\d+(?:\.\d+)?(?:[%％A-Za-z]+)?", prev):
        score += 2
    if len(prev) >= 2 and not _is_punct(prev):
        score += 2

    if nxt in CLOSING_QUOTES:
        score -= 8
    if prev in OPENING_QUOTES:
        score -= 12
    if prev in CN_GLUE_SUFFIX or nxt in CN_GLUE_PREFIX:
        score -= 10
    if right_len == 1:
        score -= 20
    elif right_len == 2:
        score -= 5
    return score


def _split_long_caption_tokens(tokens: list[str], max_len: int) -> list[list[str]]:
    if _visible_len(_join_caption_tokens(tokens)) <= max_len:
        return [tokens]

    pieces: list[list[str]] = []
    cur = list(tokens)
    while _visible_len(_join_caption_tokens(cur)) > max_len and len(cur) > 1:
        target = max(5, min(max_len, int(_visible_len(_join_caption_tokens(cur)) * 0.55)))
        candidates = range(1, len(cur))
        cut = max(candidates, key=lambda idx: _break_score(cur, idx, target))
        if cut <= 0 or cut >= len(cur):
            break
        left, right = cur[:cut], cur[cut:]
        if _visible_len(_join_caption_tokens(left)) < 3:
            break
        pieces.append(left)
        cur = right
    if cur:
        pieces.append(cur)
    return pieces


def _merge_short_caption_chunks(chunks: list[str], max_len: int) -> list[str]:
    merged: list[str] = []
    for chunk in [c.strip() for c in chunks if c.strip()]:
        if not merged:
            merged.append(chunk)
            continue
        needs_space = bool(
            merged[-1]
            and chunk
            and merged[-1][-1].isascii()
            and merged[-1][-1].isalnum()
            and chunk[0].isascii()
            and chunk[0].isalnum()
        )
        candidate = f"{merged[-1]} {chunk}" if needs_space else merged[-1] + chunk
        prev_ends_soft = merged[-1].endswith(tuple(SOFT_PUNCT))
        if _visible_len(chunk) <= 2 or (
            _visible_len(candidate) <= max_len + 2 and not merged[-1].endswith(tuple(HARD_PUNCT))
            and not prev_ends_soft
        ):
            merged[-1] = candidate
        else:
            merged.append(chunk)
    return merged


def _concat_caption_text(left: str, right: str) -> str:
    needs_space = bool(
        left
        and right
        and left[-1].isascii()
        and left[-1].isalnum()
        and right[0].isascii()
        and right[0].isalnum()
    )
    return f"{left} {right}" if needs_space else left + right


def _repair_orphan_caption_chunks(chunks: list[str], max_len: int) -> list[str]:
    """Avoid tiny dangling subtitle fragments like "这种10" or "员和"."""
    cleaned = [chunk.strip() for chunk in chunks if chunk.strip()]
    repaired: list[str] = []
    idx = 0
    while idx < len(cleaned):
        chunk = cleaned[idx]
        is_orphan = _visible_len(chunk) <= 4 and not _is_punct(chunk)
        if is_orphan and idx + 1 < len(cleaned):
            candidate = _concat_caption_text(chunk, cleaned[idx + 1])
            if _visible_len(candidate) <= max_len + 2:
                repaired.append(candidate)
                idx += 2
                continue
        if is_orphan and repaired:
            candidate = _concat_caption_text(repaired[-1], chunk)
            if _visible_len(candidate) <= max_len + 2:
                repaired[-1] = candidate
                idx += 1
                continue
        repaired.append(chunk)
        idx += 1
    return repaired


def _chunk_caption_text(text: str, max_len: int = 10) -> list[str]:
    """Split captions at natural semantic boundaries before length fallback."""
    tokens = _caption_tokens(text)
    chunks: list[str] = []
    cur: list[str] = []
    for token in tokens:
        cur.append(token)
        cur_text = _join_caption_tokens(cur)
        if token in HARD_PUNCT:
            chunks.append(cur_text)
            cur = []
        elif token in SOFT_PUNCT and _visible_len(cur_text) >= 6:
            chunks.append(cur_text)
            cur = []
        elif _visible_len(cur_text) > max_len:
            pieces = _split_long_caption_tokens(cur, max_len)
            if len(pieces) > 1:
                chunks.extend(_join_caption_tokens(piece) for piece in pieces[:-1])
                cur = pieces[-1]
    if cur:
        chunks.append(_join_caption_tokens(cur))

    merged = _merge_short_caption_chunks(chunks, max_len)
    # Final guard: if merging made any caption too long, split it again.
    out: list[str] = []
    for chunk in merged:
        split = [_join_caption_tokens(piece) for piece in _split_long_caption_tokens(_caption_tokens(chunk), max_len)]
        out.extend(split)
    cleaned = [clean for chunk in out if (clean := _strip_caption_output_punctuation(chunk))]
    return _repair_orphan_caption_chunks(cleaned, max_len)


def _caption_duration_weights(chunks: list[str]) -> list[int]:
    return [max(4, _visible_len(chunk)) for chunk in chunks]


def _env_bool(name: str) -> bool | None:
    raw = os.getenv(name)
    if raw is None:
        return None
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _subtitle_config(state: PipiState) -> dict:
    output_cfg = state.config.get("output", {}) if state.config else {}
    return dict(output_cfg.get("subtitles") or state.config.get("subtitles", {}) or {})


def inter_segment_gap_seconds(state: PipiState) -> float:
    cfg = _subtitle_config(state)
    try:
        value = float(cfg.get("inter_segment_gap_seconds", DEFAULT_INTER_SEGMENT_GAP_SECONDS))
    except Exception:
        value = DEFAULT_INTER_SEGMENT_GAP_SECONDS
    return max(0.0, min(0.35, value))


def _word_timestamps_enabled(state: PipiState) -> bool:
    override = _env_bool("PIPI_WHISPER")
    if override is not None:
        return override
    cfg = _subtitle_config(state)
    return bool(cfg.get("word_timestamps", False))


def _word_timestamp_options(state: PipiState) -> dict:
    cfg = _subtitle_config(state)
    return {
        "language": str(cfg.get("whisper_language") or os.getenv("PIPI_WHISPER_LANGUAGE", "zh")),
        "timeout_seconds": float(cfg.get("whisper_timeout_seconds") or os.getenv("PIPI_WHISPER_TIMEOUT_SECONDS", "45")),
        "model_name": str(cfg.get("whisper_model") or os.getenv("PIPI_WHISPER_MODEL", "tiny")),
        "device": str(cfg.get("whisper_device") or os.getenv("PIPI_WHISPER_DEVICE", "cpu")),
        "compute_type": str(cfg.get("whisper_compute_type") or os.getenv("PIPI_WHISPER_COMPUTE_TYPE", "int8")),
        "max_len": int(cfg.get("max_chars") or 10),
        "pause_ms": int(cfg.get("pause_ms") or 360),
        "min_event_ms": int(cfg.get("min_event_ms") or 420),
    }


def _join_word_text(words: list[dict]) -> str:
    tokens: list[str] = []
    for word in words:
        tokens.extend(_caption_tokens(str(word.get("word") or "")))
    return _strip_caption_output_punctuation(
        _join_caption_tokens(tokens)
    )


def _split_word_group_by_text(group: list[dict], max_len: int) -> list[list[dict]]:
    text = _join_word_text(group)
    if _visible_len(text) <= max_len or len(group) <= 1:
        return [group]
    best_idx = 1
    best_score = -10_000.0
    target = max(5, min(max_len, int(_visible_len(text) * 0.55)))
    for idx in range(1, len(group)):
        left_text = _join_word_text(group[:idx])
        right_text = _join_word_text(group[idx:])
        if _visible_len(left_text) < 2 or _visible_len(right_text) < 2:
            continue
        score = -abs(_visible_len(left_text) - target)
        prev = str(group[idx - 1].get("word") or "")
        if prev[-1:] in SOFT_PUNCT:
            score += 8
        if prev[-1:] in HARD_PUNCT:
            score += 12
        if score > best_score:
            best_score = score
            best_idx = idx
    return [group[:best_idx], *_split_word_group_by_text(group[best_idx:], max_len)]


def _word_caption_events(
    words: list[dict],
    *,
    segment_start_ms: int,
    segment_duration_ms: int,
    max_len: int,
    pause_ms: int,
    min_event_ms: int = 420,
) -> list[tuple[int, int, str]]:
    """Build caption events from real word timestamps and speech pauses."""
    cleaned = [
        {
            "word": _normalize_caption_text(str(word.get("word") or "")),
            "start": max(0, int(float(word.get("start") or 0) * 1000)),
            "end": max(0, int(float(word.get("end") or 0) * 1000)),
        }
        for word in words
        if str(word.get("word") or "").strip()
    ]
    cleaned = [word for word in cleaned if word["end"] >= word["start"]]
    if not cleaned:
        return []

    groups: list[list[dict]] = []
    cur: list[dict] = []
    for word in cleaned:
        if cur:
            prev = cur[-1]
            gap = word["start"] - prev["end"]
            cur_text = _join_word_text(cur)
            candidate_text = _join_word_text([*cur, word])
            prev_text = str(prev.get("word") or "")
            if (
                gap >= pause_ms
                or prev_text[-1:] in HARD_PUNCT
                or (prev_text[-1:] in SOFT_PUNCT and _visible_len(cur_text) >= 5)
                or _visible_len(candidate_text) > max_len
            ):
                groups.extend(_split_word_group_by_text(cur, max_len))
                cur = []
        cur.append(word)
    if cur:
        groups.extend(_split_word_group_by_text(cur, max_len))

    events: list[tuple[int, int, str]] = []
    segment_end_ms = segment_start_ms + segment_duration_ms
    for idx, group in enumerate(groups):
        text = _join_word_text(group)
        if not text:
            continue
        start = segment_start_ms + group[0]["start"]
        raw_end = segment_start_ms + group[-1]["end"]
        next_start = (
            segment_start_ms + groups[idx + 1][0]["start"]
            if idx + 1 < len(groups)
            else segment_end_ms
        )
        gap_to_next = max(0, next_start - raw_end)
        if gap_to_next <= 220:
            end = next_start
        else:
            end = min(raw_end + 140, next_start)
        end = max(end, min(start + max(320, min_event_ms), segment_end_ms))
        end = min(end, segment_end_ms)
        if end > start:
            events.append((start, end, text))
    return events


def _split_duration_by_weights(
    start: int,
    end: int,
    chunks: list[str],
    *,
    min_event_ms: int = 360,
) -> list[tuple[int, int, str]]:
    if not chunks or end <= start:
        return []
    weights = _caption_duration_weights(chunks)
    total = max(1, sum(weights))
    out: list[tuple[int, int, str]] = []
    cursor = start
    duration = end - start
    for idx, chunk in enumerate(chunks):
        if idx == len(chunks) - 1:
            chunk_end = end
        else:
            chunk_end = min(end, max(cursor + min_event_ms, cursor + int(duration * weights[idx] / total)))
        if chunk_end > cursor:
            out.append((cursor, chunk_end, chunk))
        cursor = chunk_end
    return out


def _script_caption_events_from_word_timings(
    script_text: str,
    timing_windows: list[tuple[int, int, str]],
    *,
    segment_start_ms: int,
    segment_duration_ms: int,
    max_len: int,
    min_event_ms: int = 360,
) -> list[tuple[int, int, str]]:
    """Use ASR timing windows but keep the authored script text on screen."""
    chunks = _chunk_caption_text(script_text, max_len=max_len)
    if not chunks or not timing_windows:
        return []
    windows = [(start, end) for start, end, _text in timing_windows if end > start]
    if not windows:
        return []
    if len(windows) >= len(chunks):
        out: list[tuple[int, int, str]] = []
        for idx, chunk in enumerate(chunks):
            start_idx = round(idx * len(windows) / len(chunks))
            end_idx = max(start_idx + 1, round((idx + 1) * len(windows) / len(chunks)))
            end_idx = min(len(windows), end_idx)
            start = windows[start_idx][0]
            end = windows[end_idx - 1][1]
            if end > start:
                out.append((start, end, chunk))
        return out

    out: list[tuple[int, int, str]] = []
    chunk_cursor = 0
    for idx, (start, end) in enumerate(windows):
        next_cursor = round((idx + 1) * len(chunks) / len(windows))
        if idx == len(windows) - 1:
            next_cursor = len(chunks)
        assigned = chunks[chunk_cursor:next_cursor]
        out.extend(_split_duration_by_weights(start, end, assigned, min_event_ms=min_event_ms))
        chunk_cursor = next_cursor
    if chunk_cursor < len(chunks):
        segment_end = segment_start_ms + segment_duration_ms
        out.extend(
            _split_duration_by_weights(
                out[-1][1] if out else segment_start_ms,
                segment_end,
                chunks[chunk_cursor:],
                min_event_ms=min_event_ms,
            )
        )
    return out


def _caption_pos_override(width: int, height: int, style: str, y_ratio: float = MAIN_CAPTION_Y_RATIO) -> str:
    x = width // 2
    y = int(height * y_ratio)
    return f"\\an5\\pos({x},{y})"


def _append_caption_event(
    subs: pysubs2.SSAFile,
    *,
    start: int,
    end: int,
    text: str,
    style: str,
    accent_ass: str,
    width: int,
    height: int,
    y_ratio: float = MAIN_CAPTION_Y_RATIO,
) -> None:
    if end <= start or not text.strip():
        return
    pos_override = _caption_pos_override(width, height, style, y_ratio=y_ratio)
    pos_tag = f"{{{pos_override}}}" if pos_override else ""
    anim_tag = _bounce_in_tag(end - start)
    reset_tag = f"\\r{style}{pos_override}"
    styled = _highlight_text(text.strip(), accent_ass, reset_tag=reset_tag)
    subs.events.append(pysubs2.SSAEvent(
        start=start, end=end, text=pos_tag + anim_tag + styled, style=style,
    ))


def _append_fallback_caption_events(
    subs: pysubs2.SSAFile,
    *,
    text: str,
    style: str,
    start_ms: int,
    duration_ms: int,
    accent_ass: str,
    width: int,
    height: int,
    y_ratio: float = MAIN_CAPTION_Y_RATIO,
    max_len: int = 10,
    min_event_ms: int = 420,
) -> None:
    chunks = _chunk_caption_text(text, max_len=max_len)
    if not chunks:
        return

    t = start_ms
    segment_end = start_ms + duration_ms
    weights = _caption_duration_weights(chunks)
    total_weight = max(1, sum(weights))
    for idx, chunk in enumerate(chunks):
        if idx == len(chunks) - 1:
            end = segment_end
        else:
            span = int(duration_ms * weights[idx] / total_weight)
            end = min(max(t + span, t + max(320, min_event_ms)), segment_end)
        _append_caption_event(
            subs, start=t, end=end, text=chunk, style=style,
            accent_ass=accent_ass, width=width, height=height, y_ratio=y_ratio,
        )
        t = end


def build_ass_from_state(state: PipiState, out_path: Path) -> Path:
    if not state.final_script:
        return out_path

    subs = pysubs2.SSAFile()
    width = state.storyboard.resolution[0] if state.storyboard else 1080
    height = state.storyboard.resolution[1] if state.storyboard else 1920
    safe_x = max(48, int(width * MAIN_CAPTION_SAFE_X_RATIO))
    subs.info["PlayResX"] = width
    subs.info["PlayResY"] = height
    subs.info["WrapStyle"] = "2"
    subs.styles.clear()

    for name, style in _styles(state.brand).items():
        style.marginl = safe_x
        style.marginr = safe_x
        subs.styles[name] = style

    voice_by_seg = {vc.segment_id: vc for vc in state.voice_clips}
    use_whisper = _word_timestamps_enabled(state)
    whisper_options = _word_timestamp_options(state)
    word_segments = 0
    fallback_segments = 0

    accent_hex = state.brand.get("visual_brand", {}).get("colors", {}).get("accent", "#FFD60A")
    accent_ass = _hex_to_ass(accent_hex)
    caption_y = subtitle_y_ratio(state, MAIN_CAPTION_Y_RATIO)

    gap_ms = int(inter_segment_gap_seconds(state) * 1000)
    cursor_ms = 0
    for idx, seg in enumerate(state.final_script.segments):
        vc = voice_by_seg.get(seg.seg_id)
        if vc is None:
            continue

        is_last_script_segment = idx == len(state.final_script.segments) - 1
        trailing_gap_ms = 0 if is_last_script_segment else gap_ms
        duration = vc.duration
        duration_ms = int(duration * 1000)

        if seg.caption_style == "fullscreen":
            style = "fullscreen"
        elif seg.caption_style == "golden_quote":
            style = "golden_quote"
        else:
            style = _pick_speaker_style(seg.speaker, state.dialogue_mode)

        words: list[dict] = []
        if use_whisper and vc:
            words = _word_timestamps_whisper(
                vc.audio_path,
                language=whisper_options["language"],
                timeout_seconds=whisper_options["timeout_seconds"],
                model_name=whisper_options["model_name"],
                device=whisper_options["device"],
                compute_type=whisper_options["compute_type"],
            )

        usable_words = False
        if words:
            first_word_ms = int(words[0]["start"] * 1000)
            last_word_ms = int(words[-1]["end"] * 1000)
            covered_ms = max(0, last_word_ms - first_word_ms)
            usable_words = first_word_ms <= 700 and covered_ms >= duration_ms * 0.65

        if usable_words:
            timing_windows = _word_caption_events(
                words,
                segment_start_ms=cursor_ms,
                segment_duration_ms=duration_ms,
                max_len=whisper_options["max_len"],
                pause_ms=whisper_options["pause_ms"],
                min_event_ms=whisper_options["min_event_ms"],
            )
            group_events = _script_caption_events_from_word_timings(
                seg.text,
                timing_windows,
                segment_start_ms=cursor_ms,
                segment_duration_ms=duration_ms,
                max_len=whisper_options["max_len"],
                min_event_ms=whisper_options["min_event_ms"],
            )
            if not group_events:
                usable_words = False
        if usable_words:
            word_segments += 1
            for start, end, text in group_events:
                _append_caption_event(
                    subs, start=start, end=end, text=text, style=style,
                    accent_ass=accent_ass, width=width, height=height, y_ratio=caption_y,
                )
        else:
            # 兜底：按词组切 + 全段连续覆盖，避免某段语音没有字幕。
            fallback_segments += 1
            _append_fallback_caption_events(
                subs, text=seg.text, style=style, start_ms=cursor_ms,
                duration_ms=duration_ms, accent_ass=accent_ass,
                width=width, height=height, y_ratio=caption_y,
                max_len=whisper_options["max_len"],
                min_event_ms=whisper_options["min_event_ms"],
            )

        cursor_ms += duration_ms + trailing_gap_ms

    out_path.parent.mkdir(parents=True, exist_ok=True)
    subs.save(str(out_path), format_="ass")
    state.add_decision(
        agent="subtitle",
        decision_type="subtitle_timing",
        chosen={
            "word_timestamps_enabled": use_whisper,
            "word_timestamp_segments": word_segments,
            "fallback_segments": fallback_segments,
            "events": len(subs.events),
            "whisper_model": whisper_options["model_name"] if use_whisper else None,
        },
        rationale="优先使用 faster-whisper 词级时间戳；不可用或覆盖不足时回落到脚本文本断句。",
        confidence=0.85 if word_segments else 0.45,
    )
    return out_path
