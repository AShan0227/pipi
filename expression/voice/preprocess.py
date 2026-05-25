"""TTS 预处理 - 让 TTS 念英文/数字/特殊符号不卡

策略：
1. 常见 AI 圈英文术语 → 按目标语言保留或中文音译
2. 百分数 → 中文 "百分之 X" / 英文 "X percent"
3. 数字 → 按目标语言展开量级
4. 标点规范化
5. 拆开纯字母缩写（"GPT-5" → "G P T 5"）
"""
from __future__ import annotations

import re

from rendering.subtitle_terms import normalize_ai_terms

# AI 圈常见英文 → 中文映射（直接换 vs. 字母拼读）
TERM_MAP = {
    # 公司
    "OpenAI": "OpenAI",   # 已是品牌音
    "Anthropic": "Anthropic",
    "Google": "谷歌",
    "Microsoft": "微软",
    "Amazon": "亚马逊",
    "Apple": "苹果",
    "Meta": "Meta",
    "DeepMind": "DeepMind",
    "Mistral": "Mistral",
    "Sakana": "Sakana",
    "Cohere": "Cohere",
    "Stability AI": "Stability A I",
    "Hugging Face": "Hugging Face",
    "Nvidia": "英伟达",
    "ByteDance": "字节跳动",
    "Alibaba": "阿里巴巴",
    "Tencent": "腾讯",
    "Baidu": "百度",
    "Tsinghua": "清华",

    # 模型
    "GPT-5.5": "G P T 5.5",
    "GPT-5": "G P T 5",
    "GPT-4o": "G P T 4 o",
    "GPT-4": "G P T 4",
    "Claude Opus 4.7": "Claude Opus 4.7",
    "Claude Opus": "Claude Opus",
    "Claude Sonnet": "Claude Sonnet",
    "Claude Haiku": "Claude Haiku",
    "Claude": "Claude",
    "Gemini 3.5 Flash": "Gemini 3.5 Flash",
    "Gemini 3.5": "Gemini 3.5",
    "Gemini 3": "Gemini 3",
    "Gemini": "Gemini",
    "Llama": "Llama",
    "DeepSeek-R1": "DeepSeek R 1",
    "DeepSeek": "DeepSeek",
    "Qwen 3.7": "Qwen 3.7",
    "Qwen": "通义千问",
    "Sora": "Sora",
    "Veo": "Veo",
    "Kling": "可灵",
    "Vidu": "Vidu",
    "Seedance": "即梦",
    "HappyHorse": "Happy Horse",
    "Hailuo": "海螺",
    "MiniMax": "MiniMax",

    # benchmark
    "SWE-bench": "S W E benchmark",
    "Terminal-Bench": "Terminal benchmark",
    "GPQA Diamond": "G P Q A 钻石榜",
    "GPQA": "G P Q A",
    "MMLU": "M M L U",
    "HumanEval": "Human Eval",
    "BigBench": "Big Bench",
    "Chatbot Arena": "Chatbot Arena",
    "Artificial Analysis": "Artificial Analysis 榜",

    # 技术
    "RLHF": "R L H F",
    "RLAIF": "R L A I F",
    "LLM": "大模型",
    "MoE": "M o E",
    "RAG": "R A G",
    "API": "A P I",
    "SDK": "S D K",
    "CLI": "C L I",
    "UI": "U I",
    "Agent": "Agent",
    "Token": "Token",
    "Tokens": "Tokens",
    "Prompt": "提示词",
    "context window": "上下文窗口",
    "Context": "上下文",
    "Tool use": "工具调用",
    "Tool Use": "工具调用",
    "Embedding": "Embedding",
    "Transformer": "Transformer",
    "Diffusion": "扩散模型",

    # 工具
    "Cursor": "Cursor",
    "Copilot": "Copilot",
    "GitHub": "GitHub",
    "VS Code": "V S Code",
    "VSCode": "V S Code",
    "Claude Code": "Claude Code",
    "ChatGPT": "ChatGPT",
    "Codex": "Codex",
    "Cursor Composer 2.5": "Cursor Composer 2.5",
    "Cursor Composer": "Cursor Composer",
    "Transformers": "Transformers",
    "transformers": "Transformers",
    "Stainless": "Stainless",

    # 单位/量
    "B": "B",          # billion - 在数字后单独处理
    "T": "T",
    "ELO": "ELO",
    "Elo": "ELO",
    "TPS": "T P S",
    "MoE-256B": "M o E 256B",

    # 其他
    "X": "推特",
    "Twitter": "推特",
    "TikTok": "TikTok",
    "YouTube": "YouTube",
    "GitHub": "GitHub",
    "Reddit": "Reddit",
    "Hacker News": "Hacker News",
    "arXiv": "arxiv",
    ".env": "点 env",
    "rm -rf": "r m  - r f",
    "node_modules": "node modules",
    "system card": "system card",
    "system prompt": "system prompt",
    "red team": "红队",
    "Red Team": "红队",
    "Pull Request": "P R",
    "PR": "P R",
    "CI/CD": "C I C D",

    # 云/算力/产品
    "AGI": "通用人工智能",
    "ASI": "超级智能",
    "Azure OpenAI": "Azure OpenAI",
    "Azure": "Azure",
    "AWS": "A W S",
    "GCP Vertex AI": "G C P Vertex A I",
    "GCP": "G C P",
    "Cloud": "云",
    "Oracle": "Oracle",
    "CoreWeave": "CoreWeave",
    "Copilot": "Copilot",
    "Replit": "Replit",
    "Vercel": "Vercel",
    "Notion": "Notion",
    "Slack": "Slack",
    "Discord": "Discord",
    "Stripe": "Stripe",
    "Linear": "Linear",
    "OpenRouter": "OpenRouter",
    "Perplexity": "Perplexity",
    "v0": "v 零",
    "Bolt": "Bolt",

    # 商业/法律
    "clause": "条款",
    "Term Sheet": "条款清单",
    "MoU": "M o U",
    "IPO": "I P O",
    "M&A": "并购",
    "TAM": "T A M",
    "ARR": "A R R",
    "CAC": "C A C",
    "LTV": "L T V",
    "ROI": "R O I",
}

REPO_NAME_MAP = {
    "huggingface": "Hugging Face",
    "openai": "OpenAI",
    "anthropic": "Anthropic",
    "microsoft": "Microsoft",
    "google": "Google",
    "alibaba": "Alibaba",
    "ruvnet": "",
    "transformers": "Transformers",
    "codex": "Codex",
    "ruflo": "Ruflo",
}

# 数字单位 → 中文
NUM_SUFFIX = {
    "B": "十亿",
    "M": "百万",
    "K": "千",
    "k": "千",
    "T": "万亿",
}

EN_NUM_SUFFIX = {
    "B": "billion",
    "M": "million",
    "K": "thousand",
    "k": "thousand",
    "T": "trillion",
}

EN_CJK_PHRASE_MAP = {
    "亿美元": " hundred million dollars",
    "美元": " dollars",
    "人民币": " RMB",
    "订单": " orders",
    "语言": " languages",
    "显存": " VRAM",
    "参数": " parameters",
    "模型": " model",
    "工具": " tool",
    "接口": " interface",
    "团队": " team",
    "把": " moves ",
    "和": " and ",
    "种": " ",
}


def _contains_cjk(text: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", str(text or "")))


def _preserve_english_terms(target_language: str | None) -> bool:
    return str(target_language or "").lower() in {"en", "mixed"}


def _replace_terms(text: str, *, target_language: str | None = None) -> str:
    """替换术语 - 长 key 优先"""
    preserve_terms = _preserve_english_terms(target_language)
    keys = sorted(TERM_MAP.keys(), key=len, reverse=True)
    for k in keys:
        if not k:
            continue
        replacement = TERM_MAP[k]
        if preserve_terms and _contains_cjk(replacement):
            replacement = k
        # ASCII 术语必须按词边界替换，避免 PRDDeepSeek 被 PR 误切。
        if re.fullmatch(r"[A-Za-z0-9 ._+&/-]+", k):
            pattern = re.compile(rf"(?<![A-Za-z0-9_-]){re.escape(k)}(?![A-Za-z0-9_-])")
            text = pattern.sub(replacement, text)
        elif k in text:
            text = text.replace(k, replacement)
    return text


def _target_is_english(target_language: str | None) -> bool:
    return str(target_language or "").lower() == "en"


def _percent(text: str, *, target_language: str | None = None) -> str:
    """80.9% → 中文百分比 / English percent."""
    english_mode = _target_is_english(target_language)

    def repl(m):
        num = m.group(1)
        if english_mode:
            return f"{num} percent"
        return f"百分之{num}"
    return re.sub(r"(\d+(?:\.\d+)?)%", repl, text)


def _number_with_suffix(text: str, *, target_language: str | None = None) -> str:
    """50B / 1.2T → 按目标语言展开。"""
    english_mode = _target_is_english(target_language)

    def repl(m):
        num, sfx = m.group(1), m.group(2)
        if english_mode:
            unit = EN_NUM_SUFFIX.get(sfx, sfx)
            return f"{num} {unit}"
        try:
            value = float(num)
        except ValueError:
            value = None
        if sfx == "B" and value is not None:
            value *= 10
            display = f"{value:g}"
            return f"{display}亿"
        unit = NUM_SUFFIX.get(sfx, sfx)
        return f"{num}{unit}"
    return re.sub(r"(\d+(?:\.\d+)?)\s*([BKMTk])(?=[^a-zA-Z]|$)", repl, text)


def _spaced_letters(text: str) -> str:
    """连续大写字母（≥2 个）拆开念，避免被读成单词
    GPU → G P U；CEO 保留（已在 TERM_MAP）
    """
    # 已经被 TERM_MAP 处理过的不动
    def repl(m):
        s = m.group(0)
        if len(s) > 6:        # 太长不动
            return s
        return " ".join(s)
    return re.sub(r"\b[A-Z]{2,5}\b", repl, text)


def _normalize_punct(text: str, *, target_language: str | None = None) -> str:
    """统一标点 - TTS 在中文标点上停顿更自然"""
    if str(target_language or "").lower() == "en":
        return (text
                .replace("，", ",")
                .replace("？", "?")
                .replace("！", "!")
                .replace("；", ";")
                .replace("：", ":")
                )
    return (text
            .replace(",", "，")
            .replace("?", "？")
            .replace("!", "！")
            .replace(";", "；")
            .replace(":", "：")
            .replace("---", "——")
            .replace("--", "——")
            )


def _englishize_cjk_fragments(text: str, *, target_language: str | None = None) -> str:
    """Best-effort guard so an English voice is not fed raw Chinese glyphs."""
    if not _target_is_english(target_language):
        return text
    for old, new in sorted(EN_CJK_PHRASE_MAP.items(), key=lambda item: len(item[0]), reverse=True):
        text = text.replace(old, new)
    # Unknown Chinese fragments are safer to omit than to feed to en-US TTS,
    # which often skips or mangles the surrounding words.
    text = re.sub(r"[\u4e00-\u9fff]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _normalize_model_spacing(text: str) -> str:
    """Make mixed Chinese/English model names easier for TTS to parse."""
    text = normalize_ai_terms(text)
    text = re.sub(r"\bAIIDE\b", "AI IDE", text)
    text = re.sub(r"(?i)\bchain\s*-\s*of\s*-\s*thought\b", "Chain-of-Thought", text)
    text = re.sub(r"(?i)\bflashpreview\b", "flash preview", text)
    text = re.sub(r"(?i)\bbuilding\s*blocks\b", "building blocks", text)
    text = re.sub(r"(?i)\bbuildingblocks\b", "building blocks", text)
    text = re.sub(r"(?i)(?<![A-Za-z])(Gemini)\s*(\d(?:\.\d+)?)\s*(Flash|Pro|Preview)\b", r"\1 \2 \3", text)
    text = re.sub(r"(?i)\bImportantcaveat\b", "Important caveat", text)
    text = re.sub(r"(?i)\bThetopicis\b", "The topic is", text)
    text = re.sub(r"(?i)\bison\b", "is on", text)
    text = re.sub(r"(?<=[a-z])\.(?=[A-Z])", ". ", text)
    text = re.sub(r"(?i)(?<![A-Za-z])Git\s+Hub\s*(?=trending)", "GitHub ", text)
    text = re.sub(r"(?i)\bGitHub\s*trending\b", "GitHub trending", text)
    text = re.sub(r"(?<![A-Za-z])Git\s+Hub\b", "GitHub", text)
    text = re.sub(r"(?<![A-Za-z])(Claude)(Opus|Sonnet|Haiku)(?=\d|\b)", r"\1 \2", text)
    text = re.sub(r"(?<![A-Za-z])(Claude\s+(?:Opus|Sonnet|Haiku))(\d)", r"\1 \2", text)
    text = re.sub(r"(?<![A-Za-z])(ChatGPT)(\d)", r"\1 \2", text)
    text = re.sub(r"(?<![A-Za-z])(GPT)(\d)", r"\1 \2", text)
    text = re.sub(r"(?<![A-Za-z])(Qwen)(\d)", r"\1 \2", text)
    text = re.sub(r"(?<![A-Za-z])(Gemini)(\d)", r"\1 \2", text)
    text = re.sub(r"(?<![A-Za-z])(Deep)\s+(Mind)(?![A-Za-z])", r"\1\2", text)
    text = re.sub(r"([\u4e00-\u9fff])([A-Za-z0-9])", r"\1 \2", text)
    text = re.sub(r"([A-Za-z0-9])([\u4e00-\u9fff])", r"\1 \2", text)
    return text


def _humanize_repo_names(text: str) -> str:
    """Make GitHub slugs readable before TTS speaks them.

    zh-CN edge voices often read `huggingface/transformers` as a single noisy
    token. Expanding slugs gives English words room to be pronounced.
    """
    def clean_part(part: str) -> str:
        lowered = part.lower()
        if lowered in REPO_NAME_MAP:
            return REPO_NAME_MAP[lowered]
        words = [w for w in re.split(r"[-_]+", part) if w]
        if not words:
            return part
        return " ".join(w.upper() if len(w) <= 3 else w[:1].upper() + w[1:] for w in words)

    def repl(match: re.Match[str]) -> str:
        owner = clean_part(match.group(1))
        repo = clean_part(match.group(2))
        return " ".join(part for part in (owner, repo) if part).strip()

    return re.sub(r"\b([A-Za-z0-9][A-Za-z0-9_-]{1,39})/([A-Za-z0-9][A-Za-z0-9_.-]{1,80})\b", repl, text)


def _natural_breaks(text: str, purpose: str | None = None) -> str:
    """Insert light punctuation so edge-tts does not run clauses together."""
    text = re.sub(r"^(所以|但是(?!前|后|这个词|两个字|字段|本身)|但(?!是)|先看|再看|记住)(?![，。！？])", r"\1，", text)
    # "不是 X 是 Y" benefits from a light pause, but "不是 X 而是 Y"
    # must stay intact. Otherwise TTS says the contrast as "而，是".
    text = re.sub(r"(不是(?![^，。！？]{0,18}而是)[^，。！？]{2,18})是", r"\1，是", text)
    text = re.sub(r"(说明|意味着|真正变化在|真正的问题是|关键是|问题来了)(?![，。！？])", r"\1，", text)
    text = re.sub(r"(?<![，。！？])\s*(但是(?!前|后|这个词|两个字|字段|本身)|但(?!是)|而是|所以|如果|真正|关键|别只)\s*", r"，\1", text)
    # Do not force a comma before "不是". Phrases like "真不是" and
    # "重点不是" need to stay glued; otherwise Edge TTS sounds like a bad edit.
    text = re.sub(r"，{2,}", "，", text).strip("，")
    if purpose in {"hook", "punchline"}:
        text = re.sub(r"！+", "！", text)
    return text


def _strip_url_etc(text: str) -> str:
    """去掉 URL / @用户名 / # 标签 - TTS 念这些没意义"""
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"@[A-Za-z0-9_.-]+", "", text)
    text = re.sub(r"#\w+", "", text)
    return text


def for_tts(text: str, purpose: str | None = None, target_language: str | None = None) -> str:
    """主入口 - 把段落文字预处理给 TTS"""
    if not text:
        return ""
    text = _strip_url_etc(text)
    text = _humanize_repo_names(text)
    text = _normalize_model_spacing(text)
    text = _replace_terms(text, target_language=target_language)
    text = _percent(text, target_language=target_language)
    text = _number_with_suffix(text, target_language=target_language)
    text = _spaced_letters(text)
    text = _normalize_punct(text, target_language=target_language)
    text = _englishize_cjk_fragments(text, target_language=target_language)
    text = _natural_breaks(text, purpose=purpose)
    # 收尾：去掉多余空白
    text = re.sub(r"\s+", " ", text).strip()
    return text


SUBTITLE_ACRONYM_MAP = {
    "A I": "AI",
    "I D E": "IDE",
    "A G I": "AGI",
    "A S I": "ASI",
    "A P I": "API",
    "A R R": "ARR",
    "A W S": "AWS",
    "C A C": "CAC",
    "C I C D": "CI/CD",
    "C L I": "CLI",
    "E L O": "ELO",
    "G C P": "GCP",
    "G P Q A": "GPQA",
    "G P T": "GPT",
    "G P U": "GPU",
    "H N": "HN",
    "I P O": "IPO",
    "L L M": "LLM",
    "L T V": "LTV",
    "M M L U": "MMLU",
    "M o E": "MoE",
    "M o U": "MoU",
    "P R": "PR",
    "R A G": "RAG",
    "R L A I F": "RLAIF",
    "R L H F": "RLHF",
    "R O I": "ROI",
    "R T": "RT",
    "S D K": "SDK",
    "S W E": "SWE",
    "T A M": "TAM",
    "T P S": "TPS",
    "U I": "UI",
    "V S Code": "VS Code",
}


def for_subtitle(tts_text: str) -> str:
    """Build subtitles from the actual TTS text, but keep acronyms readable.

    PIPI's subtitles should follow the voice track, not the pre-TTS draft. This
    function is intentionally conservative: it only reverses spelled acronyms
    like "G P T" back to "GPT" and normalizes whitespace, leaving localized
    brand/readout choices intact so the audience sees what they hear.
    """
    text = str(tts_text or "")
    for spoken, display in sorted(SUBTITLE_ACRONYM_MAP.items(), key=lambda item: len(item[0]), reverse=True):
        text = re.sub(rf"(?<![A-Za-z0-9]){re.escape(spoken)}(?![A-Za-z0-9])", display, text)
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"([\u4e00-\u9fff])\s+([\u4e00-\u9fff])", r"\1\2", text)
    text = re.sub(r"([\u4e00-\u9fff])\s+([，。！？、：；])", r"\1\2", text)
    return text
