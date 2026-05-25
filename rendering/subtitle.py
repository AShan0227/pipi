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
from itertools import pairwise
from pathlib import Path

import pysubs2

from core.segment_alignment import refresh_script_action_units
from core.state import PipiState, Speaker, VoiceClip
from rendering.chinese_boundary import merge_caption_tokens
from rendering.layout import subtitle_y_ratio
from rendering.subtitle_aligners import align_word_timestamps
from rendering.subtitle_director import build_subtitle_cues
from rendering.subtitle_segmenter import (
    SubtitleSegmenterConfig,
)
from rendering.subtitle_segmenter import (
    readability_issues as segmenter_readability_issues,
)
from rendering.subtitle_terms import AI_PROTECTED_TERMS, normalize_ai_terms

DEFAULT_CN_FONT = os.getenv("PIPI_CAPTION_FONT", "Hiragino Sans GB")
DEFAULT_INTER_SEGMENT_GAP_SECONDS = 0.08
MAIN_CAPTION_Y_RATIO = 0.75
MAIN_CAPTION_SAFE_X_RATIO = 0.085
MAIN_CAPTION_FONT_SIZE = 86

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


def _styles(brand: dict, subtitle_cfg: dict | None = None):
    colors = brand.get("visual_brand", {}).get("colors", {})
    fontname = DEFAULT_CN_FONT
    cfg = subtitle_cfg or {}
    try:
        font_size = int(cfg.get("font_size", MAIN_CAPTION_FONT_SIZE))
    except Exception:
        font_size = MAIN_CAPTION_FONT_SIZE
    font_size = max(28, min(120, font_size))
    try:
        outline = int(cfg.get("outline", 6))
    except Exception:
        outline = 6
    try:
        shadow = int(cfg.get("shadow", 2))
    except Exception:
        shadow = 2
    try:
        alignment = int(cfg.get("alignment", 5))
    except Exception:
        alignment = 5
    alignment = alignment if 1 <= alignment <= 9 else 5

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
            fontname=fontname, fontsize=font_size,
            primarycolor=text_color,
            outlinecolor=outline_color, backcolor="&H80000000",
            bold=1, outline=outline, shadow=shadow,
            alignment=alignment, marginl=92, marginr=92, marginv=0,
        ),
        "old_p": pysubs2.SSAStyle(
            fontname=fontname, fontsize=font_size,
            primarycolor=speaker_a_color,
            outlinecolor=outline_color, outline=outline, shadow=shadow, bold=1,
            alignment=alignment, marginl=92, marginr=92, marginv=0,
        ),
        "xiao_pi": pysubs2.SSAStyle(
            fontname=fontname, fontsize=font_size,
            primarycolor=speaker_b_color,
            outlinecolor=outline_color, outline=outline, shadow=shadow, bold=1,
            alignment=alignment, marginl=92, marginr=92, marginv=0,
        ),
        "fullscreen": pysubs2.SSAStyle(
            fontname=fontname, fontsize=font_size,
            primarycolor=text_color,
            outlinecolor=outline_color,
            outline=outline, shadow=shadow, bold=1,
            alignment=alignment,
        ),
        "golden_quote": pysubs2.SSAStyle(
            fontname=fontname, fontsize=font_size,
            primarycolor=text_color,
            outlinecolor=outline_color,
            backcolor="&HE0000000",
            outline=outline, shadow=shadow, bold=1,
            alignment=alignment, borderstyle=4,
        ),
    }

def _word_timestamps_whisper(
    audio_path: str,
    language: str | None = "zh",
    timeout_seconds: float = 30.0,
    *,
    model_name: str | None = None,
    device: str | None = None,
    compute_type: str | None = None,
    backend: str = "faster_whisper",
    fallback_backend: str | None = "faster_whisper",
    stable_ts_options: dict | None = None,
    whisperx_options: dict | None = None,
    funasr_options: dict | None = None,
) -> list[dict]:
    """Word timestamps through the configured local alignment backend."""
    result = align_word_timestamps(
        audio_path,
        backend=backend,
        fallback_backend=fallback_backend,
        language=language,
        timeout_seconds=timeout_seconds,
        model_name=model_name or "small",
        device=device or "cpu",
        compute_type=compute_type or "int8",
        stable_ts_options=stable_ts_options,
        whisperx_options=whisperx_options,
        funasr_options=funasr_options,
    )
    _word_timestamps_whisper.last_backend = result.backend
    _word_timestamps_whisper.last_attempts = result.attempts
    return result.words


_word_timestamps_whisper.last_backend = ""
_word_timestamps_whisper.last_attempts = []


def _alignment_language_for_clip(vc: VoiceClip, default_language: str) -> str | None:
    raw_default = str(default_language or "zh").strip().lower()
    if raw_default in {"auto", "detect", "none"}:
        return None
    clip_language = str(getattr(vc, "tts_language", "") or "").strip().lower()
    if clip_language == "en":
        return "en"
    if clip_language == "zh":
        return "zh"
    if clip_language == "mixed":
        # faster-whisper's language lock can drift on dense mixed English, so
        # allow auto detection for mixed clips unless the user explicitly set zh.
        return None if raw_default in {"auto_mixed", "mixed_auto"} else raw_default
    return raw_default or None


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
    *AI_PROTECTED_TERMS,
    "TrustedAccessforCyber",
    "GPT-5.5-Cyber",
    "OpenAI推出",
    "ActCam零样本控制",
    "UniPool和EMO",
    "企业服务公司",
    "企业基础设施",
    "AI 公司",
    "真实业务流程",
    "模型能力",
    "标题级信号",
    "企业客户",
    "工作流入口",
    "工具权限",
    "事故责任",
    "参数榜",
    "幻觉截图",
    "事故截图",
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
    "Claude Code on your Phone",
    "Claude Code",
    "Hugging Face",
    "Gemini 3.5 Flash",
    "Gemini 3.5",
    "Gemini 3",
    "Google I/O",
    "Google和Microsoft",
    "Google DeepMind",
    "OpenAI和Google",
    "OpenAI for Singapore",
    "Content Credentials",
    "content provenance",
    "Cursor Composer 2.5",
    "Tensor RT-LLM",
    "Chain-of-Thought",
    "GitHub trending",
    "building blocks",
    "foundation model",
    "GCP Vertex AI",
    "Azure OpenAI",
    "DeepSeek R 1",
    "DeepSeek V4",
    "Qwen 3",
    "Qwen 3.7",
    "GPT 5.5-Cyber",
    "但是这个词",
    "在这里",
    "字段名",
    "转折词",
    "The Anthropic Situation",
    "VentureBeat",
    "Latent Space",
    "DeepSeek V4 Drops",
    "GPT 5.5 Arrives",
    "AI助手",
    "开发者入口",
    "模型发布会",
    "产品入口",
    "入口迁移",
    "入口迁移到主窗口",
    "迁移到主窗口",
    "保留版式",
    "生成图片",
    "继续编辑",
    "这个消息",
    "不是说",
    "真实来源",
    "真实素材",
    "同一条时间线",
    "时间线",
    "反复调用",
    "奇怪的位置",
    "主窗口",
    "画面边缘",
    "视频外",
    "主体画面",
    "完整镜头",
    "半截动作",
    "简单更新",
    "为什么",
    "答案引擎",
    "广告模式",
    "参数大战",
    "推理成本",
    "现金流",
    "创业公司",
    "云成本",
    "净留存率",
    "留存率",
    "置信区间",
    "第二层标题",
    "中文提示词",
    "工作流里面",
    "自己的",
    "新的判断框架",
    "判断框架",
    "立刻出戏",
    "画面对上",
    "音画脱节",
    "产品信号",
    "值得看的信号",
    "影响",
    "字幕对齐",
    "口播和字幕对齐",
    "影响口播和字幕对齐",
    "论文阅读",
    "论文翻译",
    "智能翻译",
    "综述草稿",
    "可编辑PPT",
    "可编辑 PPT",
    "术语一致性",
    "证据追溯",
    "本地优先",
    "API稳定性",
    # Film explainer names/phrases. Keep these intact in captions even when
    # the generic news caption length limit is tight.
    "美国精神病人",
    "帕特里克·贝特曼",
    "帕特里克",
    "贝特曼",
    "保罗·艾伦",
    "保罗艾伦",
    "多西娅餐厅",
    "多西亚",
    "八十年代末",
    "纽约华尔街",
    "华尔街",
    # Generic Chinese academic / explainer phrases. These are intentionally
    # lightweight so the local caption path does not need HanLP/LTP at runtime.
    "人工智能",
    "机器学习",
    "深度学习",
    "注意力机制",
    "支持向量机",
    "训练数据",
    "准确率",
    "过拟合",
    "数据不足",
    "实验中",
    "这个实验中",
    "我们发现",
    "我们提出",
    "我们",
    "他们",
    "提出",
    "一种",
    "基于",
    "不足",
    "容易",
]

_PROTECTED_RE = "|".join(re.escape(p) for p in sorted(CAPTION_PROTECTED_PHRASES, key=len, reverse=True))

TOKEN_RE = re.compile(
    rf"(?:{_PROTECTED_RE})"
    r"|[A-Za-z][A-Za-z0-9.+]*(?:[-'][A-Za-z0-9.+]+)*"
    r"|\d{1,3}(?:,\d{3})+(?:\.\d+)?(?:[%％A-Za-z]+|[万亿]?(?:美元|人民币|元)|(?:万|亿|千|百)?(?:次|个|条|颗|秒|分钟|小时|天|年))?"
    r"|\d+(?:\.\d+)?(?:[%％A-Za-z]+|[万亿]?(?:美元|人民币|元)|(?:万|亿|千|百)?(?:次|个|条|颗|秒|分钟|小时|天|年))?"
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
CN_GLUE_SUFFIX = set("第这那每某谁别再但和与及或、把被对在从给用按")
CN_KEEP_TOGETHER_PAIRS = {
    "模型", "发布", "开始", "转向", "推出", "上线", "开发", "文档", "企业", "业务",
    "系统", "成本", "真正", "信号", "热点", "台前", "低延", "来源", "截图",
    "证据", "能力", "基础", "设施", "社区", "反应", "关键", "反复", "调用",
    "单次", "失败", "重试", "不是", "并不", "真实", "世界", "发布会",
    "我们", "他们", "提出", "一种", "基于", "注意", "机制", "训练", "数据",
    "不足", "容易", "过拟", "拟合", "准确", "实验", "发现", "一个", "一些",
    "这个", "那个", "尽量", "继续", "消息", "保留", "版式", "编辑",
    "生成", "图片", "入口", "迁移", "视频", "时间", "时间线", "位置", "字幕",
    "断句", "口播", "配音", "语音", "播放", "停顿", "合理", "专业", "论文",
    "阅读", "翻译", "综述", "草稿", "术语", "一致", "一致性", "追溯", "证据链",
    "工作台", "本地", "优先", "格式", "复杂", "素材", "剪辑", "画面",
    "能继续", "又往", "会断", "会卡", "简单", "更新", "滚动", "名字", "品牌", "半截", "动作",
    "为什么", "什么", "判断", "框架", "立刻", "出戏", "对上", "影响",
    "窗口", "边缘", "主体", "断在", "卡在", "放在", "落在", "停在", "留在",
    "藏在", "写在", "放到", "卡到", "落到", "讲到", "说到", "提到", "回到",
    "接到", "给到", "放进", "接进", "走进", "塞进", "写成", "做成", "变成",
    "切成", "拆成", "合成", "说成", "看成", "当成", "交给", "发给", "留给",
    "拍成", "断成", "压到", "降到", "扩到", "挪到", "归到", "切到", "喝到",
    "困在", "意识", "识到", "自己", "文字", "留存", "区间", "提示",
    "前面", "后面", "自然", "答案", "引擎", "网页", "主窗口",
    "字幕模块", "精修", "强制", "对齐", "时间戳",
}
CN_BAD_LINE_END = set("开转推上发布模企基真信热低证来反调单失重不并真世一尽继消生编格复字口配语播停合专论阅翻综草术一追工本优视时素剪画能又滚名品半主边窗断卡放落停留藏写讲说提回接给走塞做变切拆合看当交发简更")
CN_BAD_LINE_START = set("始向出线布会型业础正号点迟据源复用次败试是实界个量续息成辑式杂频幕音顿理业文读译述稿语致溯作地先间材辑面续往动字牌截体缘口在到进成给单新")
CN_MOVE_PREFIXES_TO_PREVIOUS = ("不是说", "不是", "不会", "不能", "并不是", "并不", "反复")
CN_BOUNDARY_STARTERS = (
    "但是", "所以", "因此", "而是", "然后", "不过", "同时", "接下来", "也就是说",
    "换句话说", "如果", "虽然", "当", "在", "基于", "为了", "通过", "根据",
)
CN_CLAUSE_SUBJECT_STARTERS = (
    "我们", "他们", "它", "这", "这个", "模型", "系统", "方法", "用户", "结果", "数据",
)
CN_COVERB_OR_INCOMPLETE_ENDINGS = (
    "基于", "为了", "由于", "通过", "对于", "关于", "随着", "按照", "根据",
    "把", "被", "对", "给", "从", "在", "用", "往", "和", "与", "及", "或",
)
CN_RESULT_COMPLEMENT_SUFFIXES = (
    "断在", "卡在", "放在", "落在", "停在", "留在", "藏在", "写在", "困在",
    "放到", "卡到", "落到", "讲到", "说到", "提到", "回到", "接到", "给到",
    "压到", "降到", "扩到", "挪到", "归到", "切到", "喝到", "意识到",
    "放进", "接进", "走进", "塞进",
    "写成", "做成", "变成", "切成", "拆成", "合成", "说成", "看成", "当成",
    "拍成", "断成",
    "交给", "发给", "留给",
)
CN_TRAILING_PREFIX_TO_NEXT = ("尽量",)
CN_MODAL_OR_INCOMPLETE_ENDINGS = (
    "会", "不会", "不能", "要", "不要", "想", "能", "应该", "可以", "需要",
    "就", "将", "不该", "不应",
)
CN_WEAK_LINE_STARTERS = (
    "和", "与", "及", "或", "但", "而", "再", "也", "都", "就", "被", "把",
    "对", "给", "从", "在", "用",
)
CN_COMPLETE_SHORT_ENDINGS = (
    "踩了刹车", "立刻出戏", "音画脱节", "完全不同", "产品信号", "值得看的信号",
    "几毛钱", "表面看", "先看", "再看", "别只盯", "稳定性", "模型了", "有3条",
    "是输了",
)


def _is_ascii_word(token: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9.+]+(?:[-'][A-Za-z0-9.+]+)*", token))


_ASCII_WORD_BOUNDARY_HINTS = [
    "Anthropic", "OpenAI", "DeepSeek", "Claude", "Gemini", "Google", "Meta",
    "Microsoft", "Amazon", "Nvidia", "Hugging", "Face", "GPT",
    "growing", "growth", "revenue", "while", "everyone", "else", "laying",
    "is", "off", "their", "workforce", "year", "month", "model", "models", "agent",
    "agents", "safety", "trust", "source", "video", "foundation", "building", "blocks",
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
    return round(length)


def _normalize_caption_text(text: str) -> str:
    out = str(text or "")
    replacements = {
        "TrustedAccessforCyber": "Trusted Access for Cyber",
        "TrustedAccess": "Trusted Access",
        "GPT5.5Cyber": "GPT-5.5-Cyber",
        "Google Deep Mind": "Google DeepMind",
        "GitHubtrending": "GitHub trending",
        "Git Hubtrending": "GitHub trending",
        "Git Hub trending": "GitHub trending",
        "buildingblocks": "building blocks",
        "buildingbl ocks": "building blocks",
        "Chain-of-T hought": "Chain-of-Thought",
        "chain-of-t hought": "Chain-of-Thought",
        "Importantcaveat": "Important caveat",
        "Thetopicis": "The topic is",
    }
    for old, new in replacements.items():
        out = out.replace(old, new)
    out = normalize_ai_terms(out)
    out = re.sub(r"(?i)\bchain\s*-\s*of\s*-\s*thought\b", "Chain-of-Thought", out)
    out = re.sub(r"(?i)\bAPI\s+稳定性", "API稳定性", out)
    out = re.sub(r"(?i)(?<![A-Za-z])(Gemini)\s*(\d(?:\.\d+)?)\s*(Flash|Pro|Preview)\b", r"\1 \2 \3", out)
    out = re.sub(r"(?i)\bison\b", "is on", out)
    out = re.sub(r"(?<=[a-z])\.(?=[A-Z])", ". ", out)
    out = re.sub(r"(?<=[a-z0-9])(?=GitHub\s+trending\b)", " ", out)
    out = out.replace("——", "，").replace("--", "，").replace("—", "，")
    out = re.sub(r"(?<=\d)，(?=\d{3}(?:\D|$))", ",", out)
    out = re.sub(r"\s+", " ", out).strip()
    out = re.sub(r"([，、：；;:,])\s*([。！？!?])", r"\2", out)
    out = re.sub(r"([。！？!?])\s*([。！？!?])+", r"\1", out)
    out = re.sub(r"([，、：；;:,])\s*$", "", out)
    return out


def _strip_caption_output_punctuation(text: str) -> str:
    """Final display text uses clean speech chunks without punctuation marks."""
    out = str(text or "")
    out = re.sub(r"(?<=\d)[,，](?=\d{3}(?:\D|$))", "", out)
    out = re.sub(r"(?<=[A-Za-z0-9])[，。！？、：；,!?;:]+(?=[A-Za-z0-9])", " ", out)
    out = re.sub(r"[，。！？、：；,!?;:]+", "", out)
    out = re.sub(r"(?<![A-Za-z0-9])\.|\.(?![A-Za-z0-9])", "", out)
    out = re.sub(r"[“”‘’\"'（）()《》〈〉【】\[\]]", "", out)
    out = out.replace("——", "").replace("--", "").replace("—", "")
    return re.sub(r"\s+", " ", out).strip()


def _split_caption_token(token: str) -> list[str]:
    if token in CAPTION_PROTECTED_PHRASES and _visible_len(token) <= 14:
        return [token]
    if " " in token and _visible_len(token) > 13:
        parts: list[str] = []
        for part in re.split(r"\s+", token.strip()):
            if part:
                parts.extend(_split_oversized_ascii_token(part, max_visible=10))
        return parts or [token]
    return _split_oversized_ascii_token(token, max_visible=10)


def _caption_tokens(text: str) -> list[str]:
    raw_tokens: list[str] = []
    for tok in TOKEN_RE.findall(_normalize_caption_text(text)):
        if not tok or tok.isspace():
            continue
        raw_tokens.append(tok)
    raw_tokens = merge_caption_tokens(raw_tokens, protected_phrases=CAPTION_PROTECTED_PHRASES)
    tokens: list[str] = []
    for tok in raw_tokens:
        tokens.extend(_split_caption_token(tok))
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


def _starts_with_any(text: str, prefixes: tuple[str, ...]) -> bool:
    return any(text.startswith(prefix) for prefix in prefixes)


def _ends_with_any(text: str, suffixes: tuple[str, ...]) -> bool:
    return any(text.endswith(suffix) for suffix in suffixes)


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

    right_head = "".join(tokens[idx:idx + 3])
    left_tail = "".join(tokens[max(0, idx - 3):idx])
    if _starts_with_any(right, CN_BOUNDARY_STARTERS):
        score += 10
    if left.startswith(("如果", "当", "只要")) and (
        _starts_with_any(right, CN_CLAUSE_SUBJECT_STARTERS) or "就" in right[:3]
    ):
        score += 16
    if left.startswith("虽然") and (
        right.startswith("但是") or _starts_with_any(right, CN_CLAUSE_SUBJECT_STARTERS)
    ):
        score += 12
    if (
        left.endswith(("中", "时", "后", "后面", "之后", "以前", "之前"))
        and left_len >= 5
        and right_len >= 4
    ):
        score += 7
    if _ends_with_any(left, ("不足", "完成", "结束", "之后", "以后")) and right_len >= 4:
        score += 7

    if nxt in CLOSING_QUOTES:
        score -= 8
    if prev in OPENING_QUOTES:
        score -= 12
    if prev in CN_GLUE_SUFFIX or nxt in CN_GLUE_PREFIX:
        score -= 10
    if prev + nxt in CN_KEEP_TOGETHER_PAIRS:
        score -= 24
    if prev in CN_COVERB_OR_INCOMPLETE_ENDINGS or _ends_with_any(left, CN_COVERB_OR_INCOMPLETE_ENDINGS):
        score -= 24
    if _ends_with_any(left, CN_RESULT_COMPLEMENT_SUFFIXES):
        score -= 30
    if _ends_with_any(left, CN_MODAL_OR_INCOMPLETE_ENDINGS):
        score -= 18
    if prev in {"的", "地", "得"}:
        score -= 18
    if re.fullmatch(r"\d+(?:\.\d+)?(?:[%％A-Za-z]+)?", prev) and nxt == "的":
        score -= 24
    if left_tail in {"如果", "虽然", "因为", "由于"} or right_head.startswith(("的", "地", "得")):
        score -= 18
    if prev in CN_BAD_LINE_END:
        score -= 8
    if nxt in CN_BAD_LINE_START:
        score -= 8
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


def _has_cjk(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in text)


def _is_ascii_caption_orphan(text: str) -> bool:
    compact = text.replace(" ", "")
    return (
        bool(compact)
        and " " not in text.strip()
        and compact.isascii()
        and any(ch.isalnum() for ch in compact)
        and _visible_len(text) <= 8
    )


def _is_intentional_short_caption(text: str) -> bool:
    """Allow compact but complete spoken beats to stand alone."""
    if _visible_len(text) < 3:
        return False
    return _ends_with_any(text, CN_COMPLETE_SHORT_ENDINGS)


def _ends_with_protected_caption_phrase(text: str) -> bool:
    """Do not peel characters off known complete domain phrases."""
    return any(
        text.endswith(phrase)
        for phrase in CAPTION_PROTECTED_PHRASES
        if _visible_len(phrase) >= 3
    )


def _should_merge_adjacent_caption(left: str, right: str, max_len: int) -> bool:
    """Merge subtitle fragments that read like a machine split.

    This is deliberately conservative: it only merges when the combined visual
    length still fits short-video captions, and it targets awkward starts such
    as "和/但/再", single English brand words, or particles like "的/了".
    """
    if not left or not right:
        return False
    candidate = _concat_caption_text(left, right)
    limit = max_len + (5 if _is_ascii_caption_orphan(left) else 3)
    if _visible_len(candidate) > limit:
        return False
    if (
        right[:1].isascii()
        and right[:1].isupper()
        and (_ends_with_any(left, ("先看", "来看", "再看")) or left == "看")
    ):
        return True
    if _is_ascii_caption_orphan(left):
        return True
    if left[-1:] + right[:1] in CN_KEEP_TOGETHER_PAIRS:
        return True
    if _ends_with_any(left, CN_RESULT_COMPLEMENT_SUFFIXES):
        return True
    if _ends_with_any(left, CN_MODAL_OR_INCOMPLETE_ENDINGS):
        return True
    if _visible_len(left) >= 4 and right[:1].isascii() and right[:1].isupper():
        return False
    if _starts_with_any(right, CN_BOUNDARY_STARTERS) and _visible_len(left) >= 5:
        return False
    if right.startswith("把") and _visible_len(candidate) > max_len + 2:
        return False
    if _starts_with_any(right, CN_WEAK_LINE_STARTERS):
        return True
    if right[:1] in CN_GLUE_PREFIX:
        return True
    if _ends_with_any(left, CN_COVERB_OR_INCOMPLETE_ENDINGS):
        return True
    if _has_cjk(left) and _visible_len(left) <= 4 and _visible_len(candidate) <= max_len + 2:
        return True
    return False


def _move_leading_particle_to_previous(left: str, right: str, max_len: int) -> tuple[str, str] | None:
    """Move leading particles such as "的故事" off the next cue when possible."""
    if not left or not right or right[:1] not in CN_GLUE_PREFIX:
        return None
    best: tuple[str, str] | None = None
    max_take = min(4, len(right) - 1)
    for take in range(1, max_take + 1):
        moved = right[:take]
        remain = right[take:].strip()
        if not remain or _visible_len(remain) < 3:
            continue
        candidate = _concat_caption_text(left, moved)
        if _visible_len(candidate) <= max_len + 2:
            best = (candidate, remain)
    return best


def _move_possessive_noun_to_previous(left: str, right: str, max_len: int) -> tuple[str, str] | None:
    """Keep mixed brand possessives readable: "Claude Code的 / 故事"."""
    if not left or not right or not left.endswith("的"):
        return None
    if not any(ch.isascii() and ch.isalnum() for ch in left):
        return None
    if len(right) < 3 or not all("\u4e00" <= ch <= "\u9fff" for ch in right[:2]):
        return None
    noun_candidates = ("云成本", "基础设施", "开发者入口", "故事")
    moved = next((noun for noun in noun_candidates if right.startswith(noun)), right[:2])
    remain = right[2:].strip()
    if moved != right[:2]:
        remain = right[len(moved):].strip()
    candidate = _concat_caption_text(left, moved)
    if remain and _visible_len(remain) >= 3 and _visible_len(candidate) <= max_len + 3:
        return candidate, remain
    return None


def _move_leading_connector_to_previous(left: str, right: str, max_len: int) -> tuple[str, str] | None:
    """Avoid starting a cue with weak connectors like "和" when it fits."""
    if not left or not right or right[:1] not in {"和", "与", "及", "或"}:
        return None
    moved_left = left + right[0]
    trimmed_right = right[1:].strip()
    if trimmed_right and _visible_len(trimmed_right) >= 3 and _visible_len(moved_left) <= max_len + 2:
        return moved_left, trimmed_right
    return None


def _move_leading_result_marker_to_previous(left: str, right: str, max_len: int) -> tuple[str, str] | None:
    """Avoid cues that begin with "被/把" plus a result complement.

    For example, keep "Google会被卡到 / 广告模式里" instead of
    "Google会 / 被卡到广告模式里".
    """
    if not left or not right or right[:1] not in {"被", "把"}:
        return None
    tokens = _caption_tokens(right)
    if len(tokens) < 3:
        return None
    best: tuple[str, str] | None = None
    for take in range(2, min(len(tokens), 6)):
        moved = _join_caption_tokens(tokens[:take])
        remain = _join_caption_tokens(tokens[take:]).strip()
        if not moved.startswith(right[0]) or not remain or _visible_len(remain) < 3:
            continue
        if not _ends_with_any(moved, CN_RESULT_COMPLEMENT_SUFFIXES):
            continue
        candidate = _concat_caption_text(left, moved)
        if _visible_len(candidate) <= max_len + 2:
            best = (candidate, remain)
    return best


def _move_leading_location_phrase_to_previous(left: str, right: str, max_len: int) -> tuple[str, str] | None:
    """Keep short location/domain phrases with their subject.

    "开发者社区 / 在现金流上踩了刹车" reads like a machine split. If the
    leading "在...上/里/中" phrase fits with the previous subject, move it
    left and leave the action as the next cue.
    """
    if not left or not right.startswith("在"):
        return None
    tokens = _caption_tokens(right)
    if len(tokens) < 4:
        return None
    best: tuple[str, str] | None = None
    locative_endings = ("上", "里", "中", "内", "前", "后", "外")
    for take in range(2, min(len(tokens), 7)):
        moved = _join_caption_tokens(tokens[:take])
        remain = _join_caption_tokens(tokens[take:]).strip()
        if not remain or _visible_len(remain) < 3:
            continue
        if not moved.endswith(locative_endings):
            continue
        candidate = _concat_caption_text(left, moved)
        if _visible_len(candidate) <= max_len + 2:
            best = (candidate, remain)
    return best


def _move_trailing_suffix_to_next(left: str, right: str, max_len: int) -> tuple[str, str] | None:
    """Move incomplete result complements such as "压到" to the next cue."""
    if not left or not right:
        return None
    for suffix in sorted((*CN_RESULT_COMPLEMENT_SUFFIXES, *CN_TRAILING_PREFIX_TO_NEXT), key=len, reverse=True):
        if not left.endswith(suffix):
            continue
        trimmed_left = left[:-len(suffix)].strip()
        moved_right = suffix + right
        if trimmed_left and _visible_len(trimmed_left) >= 3 and _visible_len(moved_right) <= max_len + 3:
            return trimmed_left, moved_right
    return None


def _borrow_prefix_to_orphan(left: str, right: str, max_len: int) -> tuple[str, str] | None:
    """Grow a tiny lead-in without swallowing the whole next subtitle."""
    if not left or not right or (_visible_len(left) > 4 and not _is_ascii_caption_orphan(left)):
        return None
    if _starts_with_any(right, CN_BOUNDARY_STARTERS):
        return None
    right_tokens = _caption_tokens(right)
    best: tuple[str, str] | None = None
    limit = max_len + (1 if _is_ascii_caption_orphan(left) else 0)
    for take in range(1, len(right_tokens)):
        moved = _join_caption_tokens(right_tokens[:take])
        remain = _join_caption_tokens(right_tokens[take:])
        candidate = _concat_caption_text(left, moved)
        if _visible_len(candidate) > limit:
            break
        if _visible_len(candidate) >= 5 and _visible_len(remain) >= 3:
            best = (candidate, remain)
    return best


def _repair_orphan_caption_chunks(chunks: list[str], max_len: int) -> list[str]:
    """Avoid tiny dangling subtitle fragments like "这种10" or "员和"."""
    cleaned = [chunk.strip() for chunk in chunks if chunk.strip()]
    repaired: list[str] = []
    idx = 0
    while idx < len(cleaned):
        chunk = cleaned[idx]
        is_orphan = (
            (_visible_len(chunk) <= 4 or _is_ascii_caption_orphan(chunk))
            and not _is_punct(chunk)
            and not _is_intentional_short_caption(chunk)
        )
        if is_orphan and idx + 1 < len(cleaned):
            next_chunk = cleaned[idx + 1]
            starts_new_acronym = bool(
                _visible_len(chunk) >= 4
                and next_chunk[:1].isascii()
                and next_chunk[:1].isupper()
            )
            if _starts_with_any(next_chunk, CN_BOUNDARY_STARTERS) or starts_new_acronym:
                repaired.append(chunk)
                idx += 1
                continue
            candidate = _concat_caption_text(chunk, next_chunk)
            next_has_ascii = any(ch.isascii() and ch.isalnum() for ch in next_chunk)
            candidate_limit = max_len + (3 if next_has_ascii else 2)
            if _visible_len(candidate) <= candidate_limit:
                repaired.append(candidate)
                idx += 2
                continue
            if borrowed := _borrow_prefix_to_orphan(chunk, next_chunk, max_len):
                repaired.append(borrowed[0])
                cleaned[idx + 1] = borrowed[1]
                idx += 1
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


def _repair_bad_caption_boundaries(chunks: list[str], max_len: int) -> list[str]:
    """Move one Chinese character when a common word was split across cues."""
    repaired = [chunk.strip() for chunk in chunks if chunk.strip()]
    idx = 0
    while idx < len(repaired) - 1:
        left = repaired[idx]
        right = repaired[idx + 1]
        if not left or not right:
            idx += 1
            continue
        pair = left[-1] + right[0]
        generic_bad_split = left[-1] in CN_BAD_LINE_END and right[0] in CN_BAD_LINE_START
        word_split = pair in CN_KEEP_TOGETHER_PAIRS or (
            generic_bad_split and not _ends_with_protected_caption_phrase(left)
        )
        if moved := _move_leading_particle_to_previous(left, right, max_len):
            repaired[idx], repaired[idx + 1] = moved
            idx = max(0, idx - 1)
            continue
        if moved := _move_possessive_noun_to_previous(left, right, max_len):
            repaired[idx], repaired[idx + 1] = moved
            idx = max(0, idx - 1)
            continue
        if moved := _move_leading_connector_to_previous(left, right, max_len):
            repaired[idx], repaired[idx + 1] = moved
            idx = max(0, idx - 1)
            continue
        if moved := _move_leading_result_marker_to_previous(left, right, max_len):
            repaired[idx], repaired[idx + 1] = moved
            idx = max(0, idx - 1)
            continue
        if moved := _move_leading_location_phrase_to_previous(left, right, max_len):
            repaired[idx], repaired[idx + 1] = moved
            idx = max(0, idx - 1)
            continue
        if _should_merge_adjacent_caption(left, right, max_len):
            repaired[idx] = _concat_caption_text(left, right)
            del repaired[idx + 1]
            idx = max(0, idx - 1)
            continue
        if moved := _move_trailing_suffix_to_next(left, right, max_len):
            repaired[idx], repaired[idx + 1] = moved
            idx = max(0, idx - 1)
            continue
        short_left = _visible_len(left) <= 4
        if word_split or short_left:
            prefix_moved = False
            for prefix in CN_MOVE_PREFIXES_TO_PREVIOUS:
                if right.startswith(prefix):
                    moved_left = left + prefix
                    trimmed_right = right[len(prefix):].strip()
                    if trimmed_right and _visible_len(moved_left) <= max_len + 2 and _visible_len(trimmed_right) >= 3:
                        repaired[idx] = moved_left
                        repaired[idx + 1] = trimmed_right
                        idx = max(0, idx - 1)
                        prefix_moved = True
                        break
            if prefix_moved:
                continue
            if short_left and not word_split:
                idx += 1
                continue
            moved_right = left[-1] + right
            trimmed_left = left[:-1].strip()
            if trimmed_left and _visible_len(trimmed_left) >= 3 and _visible_len(moved_right) <= max_len + 2:
                repaired[idx] = trimmed_left
                repaired[idx + 1] = moved_right
                idx = max(0, idx - 1)
                continue
            moved_left = left + right[0]
            trimmed_right = right[1:].strip()
            if trimmed_right and _visible_len(moved_left) <= max_len + 2 and _visible_len(trimmed_right) >= 3:
                repaired[idx] = moved_left
                repaired[idx + 1] = trimmed_right
                idx = max(0, idx - 1)
                continue
            idx += 1
            continue
        idx += 1
    return [chunk for chunk in repaired if chunk]


def _repair_caption_event_boundaries(
    events: list[tuple[int, int, str]],
    *,
    max_len: int,
) -> list[tuple[int, int, str]]:
    """Repair text boundaries in word-timestamped events without moving time.

    Word timestamps decide the timing windows, but the display text can still
    split a common Chinese word across two adjacent cues, for example
    "在反 / 复调用". This keeps the audio timing and only moves text between
    adjacent cue labels.
    """
    repaired = [(start, end, str(text or "").strip()) for start, end, text in events if end > start and str(text or "").strip()]
    idx = 0
    while idx < len(repaired) - 1:
        start, end, left = repaired[idx]
        next_start, next_end, right = repaired[idx + 1]
        if not left or not right:
            idx += 1
            continue
        pair = left[-1] + right[0]
        generic_bad_split = left[-1] in CN_BAD_LINE_END and right[0] in CN_BAD_LINE_START
        word_split = pair in CN_KEEP_TOGETHER_PAIRS or (
            generic_bad_split and not _ends_with_protected_caption_phrase(left)
        )
        if moved := _move_leading_particle_to_previous(left, right, max_len):
            repaired[idx] = (start, end, moved[0])
            repaired[idx + 1] = (next_start, next_end, moved[1])
            idx = max(0, idx - 1)
            continue
        if moved := _move_possessive_noun_to_previous(left, right, max_len):
            repaired[idx] = (start, end, moved[0])
            repaired[idx + 1] = (next_start, next_end, moved[1])
            idx = max(0, idx - 1)
            continue
        if moved := _move_leading_connector_to_previous(left, right, max_len):
            repaired[idx] = (start, end, moved[0])
            repaired[idx + 1] = (next_start, next_end, moved[1])
            idx = max(0, idx - 1)
            continue
        if moved := _move_leading_result_marker_to_previous(left, right, max_len):
            repaired[idx] = (start, end, moved[0])
            repaired[idx + 1] = (next_start, next_end, moved[1])
            idx = max(0, idx - 1)
            continue
        if moved := _move_leading_location_phrase_to_previous(left, right, max_len):
            repaired[idx] = (start, end, moved[0])
            repaired[idx + 1] = (next_start, next_end, moved[1])
            idx = max(0, idx - 1)
            continue
        if _should_merge_adjacent_caption(left, right, max_len):
            repaired[idx] = (start, next_end, _concat_caption_text(left, right))
            del repaired[idx + 1]
            idx = max(0, idx - 1)
            continue
        if moved := _move_trailing_suffix_to_next(left, right, max_len):
            repaired[idx] = (start, end, moved[0])
            repaired[idx + 1] = (next_start, next_end, moved[1])
            idx = max(0, idx - 1)
            continue
        short_left = _visible_len(left) <= 4
        if word_split or short_left:
            prefix_moved = False
            for prefix in CN_MOVE_PREFIXES_TO_PREVIOUS:
                if right.startswith(prefix):
                    moved_left = left + prefix
                    trimmed_right = right[len(prefix):].strip()
                    if trimmed_right and _visible_len(moved_left) <= max_len + 2 and _visible_len(trimmed_right) >= 3:
                        repaired[idx] = (start, end, moved_left)
                        repaired[idx + 1] = (next_start, next_end, trimmed_right)
                        idx = max(0, idx - 1)
                        prefix_moved = True
                        break
            if prefix_moved:
                continue
            if short_left and not word_split:
                idx += 1
                continue
            moved_right = left[-1] + right
            trimmed_left = left[:-1].strip()
            if trimmed_left and _visible_len(trimmed_left) >= 3 and _visible_len(moved_right) <= max_len + 2:
                repaired[idx] = (start, end, trimmed_left)
                repaired[idx + 1] = (next_start, next_end, moved_right)
                idx = max(0, idx - 1)
                continue
            moved_left = left + right[0]
            trimmed_right = right[1:].strip()
            if trimmed_right and _visible_len(moved_left) <= max_len + 2 and _visible_len(trimmed_right) >= 3:
                repaired[idx] = (start, end, moved_left)
                repaired[idx + 1] = (next_start, next_end, trimmed_right)
                idx = max(0, idx - 1)
                continue
            idx += 1
            continue
        idx += 1
    return repaired

def _split_internal_turning_point_chunks(chunks: list[str], max_len: int) -> list[str]:
    """Split chunks that swallowed contrast markers after punctuation cleanup."""
    markers = ("而是", "但是", "所以")
    out: list[str] = []
    for chunk in [c.strip() for c in chunks if c.strip()]:
        split_done = False
        if _visible_len(chunk) >= max(8, max_len - 2):
            for marker in markers:
                pos = chunk.find(marker)
                if pos <= 1:
                    continue
                if marker == "但是" and chunk[pos:].startswith(("但是前", "但是后")):
                    continue
                left = chunk[:pos].strip()
                right = chunk[pos:].strip()
                if _visible_len(left) >= 3 and _visible_len(right) >= 3:
                    out.extend([left, right])
                    split_done = True
                    break
        if not split_done:
            out.append(chunk)
    return out


def _best_overlong_caption_cut(chunk: str, max_len: int) -> int | None:
    """Find a final-pass semantic cut for chunks that are still too long."""
    if _visible_len(chunk) <= max_len + 2:
        return None
    candidates: list[tuple[float, int]] = []

    def add_cut(cut: int, bonus: float = 0.0) -> None:
        if cut <= 0 or cut >= len(chunk):
            return
        left = chunk[:cut].strip()
        right = chunk[cut:].strip()
        if not left or not right:
            return
        left_len = _visible_len(left)
        right_len = _visible_len(right)
        if left_len < 3 or right_len < 3:
            return
        score = abs(left_len - right_len) * 0.7
        if _is_ascii_caption_orphan(left) and right.startswith(("这次", "把")):
            score += 5
        if left_len > max_len + 2:
            score += (left_len - max_len - 2) * 6
        if right_len > max_len + 2:
            score += (right_len - max_len - 2) * 6
        if _starts_with_any(right, ("这次", "但是", "然后", "而不是", "不是")):
            score -= 2.5
        if right.startswith("把"):
            score -= 0.8
        if _ends_with_any(left, ("但是", "然后", "把")):
            score += 8
        candidates.append((score - bonus, cut))

    for marker in ("这次把", "这次反复", "这次"):
        pos = chunk.find(marker)
        if pos > 0:
            add_cut(pos, bonus=1.0)
            add_cut(pos + len("这次"), bonus=0.7)
    for starter in ("表面看", "先看", "再看", "最后记住", "关键不是热闹", "真正刺眼的是"):
        if chunk.startswith(starter) and len(chunk) > len(starter):
            add_cut(len(starter), bonus=2.2)
    for marker in ("会比", "然后", "而不是", "不是", "一个", "往", "被", "把"):
        pos = chunk.find(marker)
        if pos > 0:
            cut = pos + len(marker) if marker == "会比" else pos
            add_cut(cut, bonus=0.5)
    if not candidates:
        return None
    return min(candidates, key=lambda item: item[0])[1]


def _split_overlong_caption_chunks(chunks: list[str], max_len: int) -> list[str]:
    """Final tightening pass for text-only caption chunks.

    Earlier passes protect words and phrase boundaries. This last pass only
    touches chunks that still exceed the visual comfort limit by more than two
    characters, and it prefers discourse boundaries like "这次 / 把 / 但是".
    """
    prepared = [chunk.strip() for chunk in chunks if chunk.strip()]
    idx = 0
    while idx < len(prepared) - 1:
        chunk = prepared[idx]
        nxt = prepared[idx + 1]
        if (
            _visible_len(chunk) > max_len + 2
            and chunk.endswith("但是")
            and nxt.startswith(("前面", "后面"))
        ):
            prepared[idx] = chunk[:-2].strip()
            prepared[idx + 1] = "但是" + nxt
            idx = max(0, idx - 1)
            continue
        idx += 1

    out: list[str] = []
    stack = list(reversed([chunk for chunk in prepared if chunk]))
    while stack:
        chunk = stack.pop()
        cut = _best_overlong_caption_cut(chunk, max_len)
        if cut is None:
            out.append(chunk)
            continue
        left = chunk[:cut].strip()
        right = chunk[cut:].strip()
        if right:
            stack.append(right)
        if left:
            stack.append(left)
    return [chunk for chunk in out if chunk]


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
    cleaned = _repair_bad_caption_boundaries(cleaned, max_len)
    cleaned = _split_internal_turning_point_chunks(cleaned, max_len)
    cleaned = _repair_orphan_caption_chunks(cleaned, max_len)
    cleaned = _repair_bad_caption_boundaries(cleaned, max_len)
    cleaned = _split_internal_turning_point_chunks(cleaned, max_len)
    cleaned = _repair_orphan_caption_chunks(cleaned, max_len)
    cleaned = _split_overlong_caption_chunks(cleaned, max_len)
    cleaned = _repair_orphan_caption_chunks(cleaned, max_len)
    return _repair_bad_caption_boundaries(cleaned, max_len)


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
    backend = str(
        cfg.get("alignment_backend")
        or cfg.get("backend")
        or os.getenv("PIPI_SUBTITLE_ALIGNMENT_BACKEND", "faster_whisper")
    )
    return {
        "backend": backend,
        "fallback_backend": str(
            cfg.get("alignment_fallback_backend")
            or os.getenv("PIPI_SUBTITLE_ALIGNMENT_FALLBACK", "faster_whisper")
        ),
        "language": str(cfg.get("whisper_language") or os.getenv("PIPI_WHISPER_LANGUAGE", "zh")),
        "timeout_seconds": float(cfg.get("whisper_timeout_seconds") or os.getenv("PIPI_WHISPER_TIMEOUT_SECONDS", "45")),
        "model_name": str(cfg.get("whisper_model") or os.getenv("PIPI_WHISPER_MODEL", "small")),
        "device": str(cfg.get("whisper_device") or os.getenv("PIPI_WHISPER_DEVICE", "cpu")),
        "compute_type": str(cfg.get("whisper_compute_type") or os.getenv("PIPI_WHISPER_COMPUTE_TYPE", "int8")),
        "max_len": int(cfg.get("max_chars") or 10),
        "pause_ms": int(cfg.get("pause_ms") or 300),
        "min_event_ms": int(cfg.get("min_event_ms") or 520),
        "max_event_ms": int(cfg.get("max_event_ms") or 2200),
        "stable_ts_options": dict(cfg.get("stable_ts") or {}),
        "whisperx_options": dict(cfg.get("whisperx") or {}),
        "funasr_options": dict(cfg.get("funasr") or {}),
    }


def _caption_y_ratio_from_config(state: PipiState, default: float) -> float:
    cfg = _subtitle_config(state)
    for key in ("subtitle_y_ratio", "caption_y_ratio", "y_ratio"):
        if key not in cfg:
            continue
        try:
            return min(0.98, max(0.10, float(cfg[key])))
        except Exception:
            return default
    position = str(cfg.get("position") or "").strip().lower()
    if position in {"lower_black_bar", "bottom_bar", "bottom_black_bar"}:
        return min(0.96, max(0.78, float(cfg.get("bottom_bar_y_ratio", 0.90))))
    return subtitle_y_ratio(state, default)


def _caption_alignment_from_config(state: PipiState) -> int:
    cfg = _subtitle_config(state)
    position = str(cfg.get("position") or "").strip().lower()
    if position in {"lower_black_bar", "bottom_bar", "bottom_black_bar", "bottom"}:
        return 2
    try:
        alignment = int(cfg.get("alignment", 5))
    except Exception:
        alignment = 5
    return alignment if 1 <= alignment <= 9 else 5


def _word_timestamp_source_from_backend(backend: str | None) -> str:
    normalized = str(backend or "").strip().lower()
    if normalized in {"edge_boundary", "azure_word_boundary", "tts_native"}:
        return "tts_native"
    if normalized in {"whisperx", "forced_alignment"}:
        return "forced_alignment"
    if normalized:
        return "asr_word_timestamps"
    return "duration_fallback"


def _segment_visual_context(state: PipiState, segment_id: str) -> str:
    storyboard = state.storyboard
    if not storyboard:
        return "default"
    engines = {
        str(getattr(shot, "visual_engine", "") or "")
        for shot in storyboard.shots
        if getattr(shot, "segment_id", None) == segment_id
    }
    if engines & {"screenshot", "screen_capture"}:
        return "screenshot"
    if engines & {"broll", "clip_search", "open_video"}:
        return "video"
    if engines & {"animation", "code_video", "html_anim"}:
        return "data-card"
    return "default"


def _join_word_text(words: list[dict]) -> str:
    tokens: list[str] = []
    for word in words:
        tokens.extend(_caption_tokens(str(word.get("word") or "")))
    return _strip_caption_output_punctuation(
        _join_caption_tokens(tokens)
    )


def _timing_windows_are_text_compatible(
    script_text: str,
    timing_windows: list[tuple[int, int, str]],
    chunks: list[str],
) -> bool:
    """Reject word timing windows that are too coarse for script remapping.

    Real ASR backends sometimes return sentence-level spans or omit middle
    words. Mapping authored chunks onto those windows creates believable-looking
    but wrong subtitle timing. Prefer duration fallback in that case.
    """
    if not timing_windows or not chunks:
        return False
    normalized_script = _strip_caption_output_punctuation(script_text).replace(" ", "")
    window_text = "".join(_strip_caption_output_punctuation(text).replace(" ", "") for *_timing, text in timing_windows)
    if normalized_script and window_text:
        shared = sum(1 for ch in normalized_script if ch in window_text)
        if shared < max(3, int(len(normalized_script) * 0.38)):
            return False
    max_chunk_len = max((_visible_len(text) for *_timing, text in timing_windows), default=0)
    # Sentence-level windows are useful for coarse speech span, but not for
    # assigning sub-chunk switch points.
    if len(timing_windows) <= len(chunks) + 1 and max_chunk_len > max(_visible_len(chunk) for chunk in chunks):
        return False
    if len(timing_windows) < max(2, len(chunks) // 2) and max_chunk_len > 12:
        return False
    return True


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
    if not _timing_windows_are_text_compatible(script_text, timing_windows, chunks):
        return _repair_caption_event_boundaries(_split_duration_by_weights(
            segment_start_ms,
            segment_start_ms + segment_duration_ms,
            chunks,
            min_event_ms=min_event_ms,
        ), max_len=max_len)

    def by_speech_span() -> list[tuple[int, int, str]]:
        return _repair_caption_event_boundaries(_split_duration_by_weights(
            max(segment_start_ms, windows[0][0]),
            min(segment_start_ms + segment_duration_ms, windows[-1][1]),
            chunks,
            min_event_ms=min_event_ms,
        ), max_len=max_len)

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
        if any(
            _visible_len(text) >= 8 and (end - start) / max(1, _visible_len(text)) < 80
            for start, end, text in out
        ):
            return by_speech_span()
        if any(right[0] - left[1] > 900 for left, right in pairwise(out)):
            return by_speech_span()
        return _repair_caption_event_boundaries(out, max_len=max_len)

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
    expected_text = "".join(_strip_caption_output_punctuation(chunk).replace(" ", "") for chunk in chunks)
    actual_text = "".join(_strip_caption_output_punctuation(text).replace(" ", "") for *_timing, text in out)
    if expected_text and actual_text != expected_text:
        return by_speech_span()
    if any(
        _visible_len(text) >= 8 and (end - start) / max(1, _visible_len(text)) < 80
        for start, end, text in out
    ):
        return by_speech_span()
    if any(right[0] - left[1] > 900 for left, right in pairwise(out)):
        return by_speech_span()
    return _repair_caption_event_boundaries(out, max_len=max_len)


def _caption_pos_override(
    width: int,
    height: int,
    style: str,
    y_ratio: float = MAIN_CAPTION_Y_RATIO,
    alignment: int = 5,
) -> str:
    x = width // 2
    y = int(height * y_ratio)
    return f"\\an{alignment}\\pos({x},{y})"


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
    alignment: int = 5,
) -> None:
    if end <= start or not text.strip():
        return
    pos_override = _caption_pos_override(width, height, style, y_ratio=y_ratio, alignment=alignment)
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
    alignment: int = 5,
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
            alignment=alignment,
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

    subtitle_cfg = _subtitle_config(state)
    for name, style in _styles(state.brand, subtitle_cfg).items():
        style.marginl = safe_x
        style.marginr = safe_x
        subs.styles[name] = style

    voice_by_seg = {vc.segment_id: vc for vc in state.voice_clips}
    use_whisper = _word_timestamps_enabled(state)
    whisper_options = _word_timestamp_options(state)
    segmenter_config = SubtitleSegmenterConfig(
        max_chars=whisper_options["max_len"],
        pause_ms=whisper_options["pause_ms"],
        min_event_ms=whisper_options["min_event_ms"],
        max_event_ms=whisper_options["max_event_ms"],
    )
    word_segments = 0
    cached_word_segments = 0
    fallback_segments = 0
    tts_display_mismatch_segments = 0
    reason_counts: dict[str, int] = {}
    visual_context_counts: dict[str, int] = {}
    readability_issue_records: list[dict] = []
    subtitle_director_issue_records: list[dict] = []
    subtitle_director_attempt_records: list[dict] = []
    subtitle_director_passed_segments = 0

    accent_hex = state.brand.get("visual_brand", {}).get("colors", {}).get("accent", "#FFD60A")
    accent_ass = _hex_to_ass(accent_hex)
    caption_y = _caption_y_ratio_from_config(state, MAIN_CAPTION_Y_RATIO)
    caption_alignment = _caption_alignment_from_config(state)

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
        authored_display_text = getattr(vc, "display_text", "") or vc.text or seg.text
        if bool(subtitle_cfg.get("prefer_script_text")):
            subtitle_text = seg.text or authored_display_text
        else:
            subtitle_text = getattr(vc, "subtitle_text", "") or authored_display_text
        tts_text = getattr(vc, "tts_text", "") or subtitle_text
        if tts_text != subtitle_text:
            tts_display_mismatch_segments += 1

        if seg.caption_style == "fullscreen":
            style = "fullscreen"
        elif seg.caption_style == "golden_quote":
            style = "golden_quote"
        else:
            style = _pick_speaker_style(seg.speaker, state.dialogue_mode)

        words: list[dict] = []
        if use_whisper and vc:
            if vc.word_timestamps:
                words = [dict(word) for word in vc.word_timestamps]
                cached_word_segments += 1
                if not vc.word_timestamp_source:
                    vc.word_timestamp_source = _word_timestamp_source_from_backend(vc.alignment_backend or "cached")
            else:
                align_language = _alignment_language_for_clip(vc, whisper_options["language"])
                words = _word_timestamps_whisper(
                    vc.audio_path,
                    language=align_language,
                    timeout_seconds=whisper_options["timeout_seconds"],
                    model_name=whisper_options["model_name"],
                    device=whisper_options["device"],
                    compute_type=whisper_options["compute_type"],
                    backend=whisper_options["backend"],
                    fallback_backend=whisper_options["fallback_backend"],
                    stable_ts_options=whisper_options["stable_ts_options"],
                    whisperx_options=whisper_options["whisperx_options"],
                    funasr_options=whisper_options["funasr_options"],
                )
                if words:
                    vc.word_timestamps = [dict(word) for word in words]
                    vc.alignment_backend = str(getattr(_word_timestamps_whisper, "last_backend", "") or whisper_options["backend"])
                    vc.word_timestamp_source = _word_timestamp_source_from_backend(vc.alignment_backend)

        usable_words = False
        if words:
            first_word_ms = int(words[0]["start"] * 1000)
            last_word_ms = int(words[-1]["end"] * 1000)
            covered_ms = max(0, last_word_ms - first_word_ms)
            usable_words = first_word_ms <= 700 and covered_ms >= duration_ms * 0.65

        visual_context = _segment_visual_context(state, seg.seg_id)
        visual_context_counts[visual_context] = visual_context_counts.get(visual_context, 0) + 1
        director_result = build_subtitle_cues(
            script_text=subtitle_text,
            word_timestamps=words if usable_words else [],
            segment_start_ms=cursor_ms,
            segment_duration_ms=duration_ms,
            config=segmenter_config,
            visual_context=visual_context,  # type: ignore[arg-type]
        )
        cues = director_result.cues
        if director_result.passed:
            subtitle_director_passed_segments += 1
        for attempt in director_result.attempt_dicts():
            subtitle_director_attempt_records.append({"segment_id": seg.seg_id, **attempt})
        for issue in director_result.issue_dicts():
            subtitle_director_issue_records.append({"segment_id": seg.seg_id, **issue})
        if usable_words and any("word_timestamps" in cue.reason for cue in cues):
            word_segments += 1
        else:
            fallback_segments += 1

        for cue in cues:
            reason_counts[cue.reason] = reason_counts.get(cue.reason, 0) + 1
            _append_caption_event(
                subs, start=cue.start_ms, end=cue.end_ms, text=cue.text, style=style,
                accent_ass=accent_ass, width=width, height=height, y_ratio=caption_y,
                alignment=caption_alignment,
            )
        readability_issue_records.extend(segmenter_readability_issues(cues, segmenter_config))

        cursor_ms += duration_ms + trailing_gap_ms

    refreshed_action_units = refresh_script_action_units(state, stage="subtitle", add_decision=False)
    action_unit_source_counts: dict[str, int] = {}
    for unit in refreshed_action_units:
        action_unit_source_counts[unit.timing_source] = action_unit_source_counts.get(unit.timing_source, 0) + 1

    out_path.parent.mkdir(parents=True, exist_ok=True)
    subs.save(str(out_path), format_="ass")
    state.add_decision(
        agent="subtitle",
        decision_type="subtitle_timing",
        chosen={
            "word_timestamps_enabled": use_whisper,
            "word_timestamp_segments": word_segments,
            "cached_word_timestamp_segments": cached_word_segments,
            "fallback_segments": fallback_segments,
            "events": len(subs.events),
            "whisper_model": whisper_options["model_name"] if use_whisper else None,
            "segmenter": "rendering.subtitle_segmenter",
            "reason_counts": reason_counts,
            "visual_context_counts": visual_context_counts,
            "readability_issue_count": len(readability_issue_records),
            "readability_issues_sample": readability_issue_records[:6],
            "subtitle_director_passed_segments": subtitle_director_passed_segments,
            "subtitle_director_hard_issue_count": len(subtitle_director_issue_records),
            "subtitle_director_issues_sample": subtitle_director_issue_records[:6],
            "subtitle_director_attempts_sample": subtitle_director_attempt_records[:8],
            "tts_display_mismatch_segments": tts_display_mismatch_segments,
            "alignment_backend_requested": whisper_options["backend"] if use_whisper else None,
            "alignment_backend_used": getattr(_word_timestamps_whisper, "last_backend", "") if use_whisper else None,
            "alignment_attempts": getattr(_word_timestamps_whisper, "last_attempts", [])[:6] if use_whisper else [],
            "action_units": len(refreshed_action_units),
            "action_unit_timing_sources": action_unit_source_counts,
        },
        rationale="字幕导演先按词级时间戳、停顿、保护词和画面类型切 cue；ASS 层只负责样式和位置。",
        confidence=0.85 if word_segments else 0.45,
    )
    return out_path
