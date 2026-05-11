"""TTS 预处理 - 让中文 TTS 念英文/数字/特殊符号不卡

策略：
1. 常见 AI 圈英文术语 → 中文音译/原义
2. 百分数 → "百分之 X"
3. 数字 → 中文数字（带量级）
4. 标点规范化
5. 拆开纯字母缩写（"GPT-5" → "G P T 5"）
"""
from __future__ import annotations

import re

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
    "Hugging Face": "抱抱脸",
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
    "Gemini 3": "Gemini 3",
    "Gemini": "Gemini",
    "Llama": "Llama",
    "DeepSeek-R1": "DeepSeek R 1",
    "DeepSeek": "DeepSeek",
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
    "Azure": "Azure",
    "AWS": "A W S",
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

# 数字单位 → 中文
NUM_SUFFIX = {
    "B": "十亿",
    "M": "百万",
    "K": "千",
    "k": "千",
    "T": "万亿",
}


def _replace_terms(text: str) -> str:
    """替换术语 - 长 key 优先"""
    keys = sorted(TERM_MAP.keys(), key=len, reverse=True)
    for k in keys:
        if not k:
            continue
        # ASCII 术语必须按词边界替换，避免 PRDDeepSeek 被 PR 误切。
        if re.fullmatch(r"[A-Za-z0-9 ._+&/-]+", k):
            pattern = re.compile(rf"(?<![A-Za-z0-9_-]){re.escape(k)}(?![A-Za-z0-9_-])")
            text = pattern.sub(TERM_MAP[k], text)
        elif k in text:
            text = text.replace(k, TERM_MAP[k])
    return text


def _percent(text: str) -> str:
    """80.9% → 百分之八十点九 (TTS 友好)"""
    def repl(m):
        num = m.group(1)
        return f"百分之{num}"
    return re.sub(r"(\d+(?:\.\d+)?)%", repl, text)


def _number_with_suffix(text: str) -> str:
    """50B / 130亿 → 处理"""
    def repl(m):
        num, sfx = m.group(1), m.group(2)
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


def _normalize_punct(text: str) -> str:
    """统一标点 - TTS 在中文标点上停顿更自然"""
    return (text
            .replace(",", "，")
            .replace("?", "？")
            .replace("!", "！")
            .replace(";", "；")
            .replace(":", "：")
            .replace("---", "——")
            .replace("--", "——")
            )


def _normalize_model_spacing(text: str) -> str:
    """Make mixed Chinese/English model names easier for TTS to parse."""
    text = re.sub(r"(?<![A-Za-z])(Claude)(Opus|Sonnet|Haiku)(?=\d|\b)", r"\1 \2", text)
    text = re.sub(r"(?<![A-Za-z])(Claude\s+(?:Opus|Sonnet|Haiku))(\d)", r"\1 \2", text)
    text = re.sub(r"(?<![A-Za-z])(ChatGPT)(\d)", r"\1 \2", text)
    text = re.sub(r"(?<![A-Za-z])(GPT)(\d)", r"\1 \2", text)
    text = re.sub(r"([\u4e00-\u9fff])([A-Za-z0-9])", r"\1 \2", text)
    text = re.sub(r"([A-Za-z0-9])([\u4e00-\u9fff])", r"\1 \2", text)
    return text


def _natural_breaks(text: str, purpose: str | None = None) -> str:
    """Insert light punctuation so edge-tts does not run clauses together."""
    text = re.sub(r"^(所以|但是|但|先看|再看|记住)(?![，。！？])", r"\1，", text)
    text = re.sub(r"(不是[^，。！？]{2,18})是", r"\1，是", text)
    text = re.sub(r"(说明|意味着|真正变化在|真正的问题是|关键是|问题来了)(?![，。！？])", r"\1，", text)
    text = re.sub(r"(?<![，。！？])\s*(但是|但|而是|所以|如果|这里|真正|关键|别只|不是)\s*", r"，\1", text)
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


def for_tts(text: str, purpose: str | None = None) -> str:
    """主入口 - 把段落文字预处理给 TTS"""
    if not text:
        return ""
    text = _strip_url_etc(text)
    text = _normalize_model_spacing(text)
    text = _replace_terms(text)
    text = _percent(text)
    text = _number_with_suffix(text)
    text = _spaced_letters(text)
    text = _normalize_punct(text)
    text = _natural_breaks(text, purpose=purpose)
    # 收尾：去掉多余空白
    text = re.sub(r"\s+", " ", text).strip()
    return text
