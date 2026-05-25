"""News freshness, relevance, and authority filters for source items."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

from core.state import SourceItem


AI_KEYWORDS = {
    "ai",
    "artificial intelligence",
    "llm",
    "gpt",
    "claude",
    "gemini",
    "deepseek",
    "openai",
    "anthropic",
    "deepmind",
    "xai",
    "nvidia",
    "agent",
    "agents",
    "model",
    "neural",
    "machine learning",
    "diffusion",
    "multimodal",
    "inference",
    "transformer",
    "rag",
    "mcp",
    "codex",
}

STRONG_AI_KEYWORDS = {
    "openai",
    "anthropic",
    "claude",
    "chatgpt",
    "gpt",
    "gemini",
    "deepseek",
    "deepmind",
    "nvidia",
    "mistral",
    "llama",
    "qwen",
    "kimi",
    "xai",
    "grok",
    "perplexity",
    "huggingface",
    "copilot",
    "codex",
    "alphafold",
    "alphaevolve",
    "sakana ai",
}

AI_PHRASES = {
    "artificial intelligence",
    "machine learning",
    "large language model",
    "language model",
    "foundation model",
    "neural network",
    "generative ai",
    "生成式 ai",
    "生成式ai",
    "人工智能",
    "大模型",
    "智能体",
    "多模态",
}

GENERIC_AI_TOKENS = {
    "ai",
    "llm",
    "agent",
    "agents",
    "model",
    "models",
    "neural",
    "diffusion",
    "multimodal",
    "inference",
    "transformer",
    "rag",
    "mcp",
}

NON_NEWS_DISTRACTORS = {
    "aiアニメ",
    "アニメ",
    "anime",
    "music",
    "song",
    "cover",
    "mv",
    "ost",
    "diary",
    "日記",
    "vlog",
    "gameplay",
    "minecraft",
    "trailer",
    "episode",
    "nirvana",
    "涅槃",
    "木魚",
    "sutra",
}

OFFICIAL_DOMAINS = {
    "openai.com",
    "anthropic.com",
    "deepmind.google",
    "googleblog.com",
    "blog.google",
    "ai.google",
    "nvidia.com",
    "microsoft.com",
    "meta.com",
    "about.fb.com",
    "x.ai",
    "deepseek.com",
    "mistral.ai",
    "cohere.com",
    "huggingface.co",
    "arxiv.org",
    "github.blog",
}

SUSPICIOUS_URL_PATTERNS = (
    "example.com",
    "localhost",
    "127.0.0.1",
    "item?id=12345678",
    "about:pipi",
)


def parse_target_date(text: str | None, *, today: date | None = None) -> date | None:
    """Parse a user-requested news date from Chinese/compact brief text."""
    if not text:
        return None
    today = today or datetime.now().date()
    raw = text.strip()

    m = re.search(r"(?<!\d)(20\d{2})(\d{2})(\d{2})(?!\d)", raw)
    if m:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))

    m = re.search(r"\b(20\d{2})[-/.年](\d{1,2})[-/.月](\d{1,2})\s*(?:日|号)?", raw)
    if m:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))

    m = re.search(r"(?<!\d)(\d{1,2})\s*月\s*(\d{1,2})\s*(?:日|号)?", raw)
    if m:
        return date(today.year, int(m.group(1)), int(m.group(2)))

    # Handles 0507 / 5.07 / 5-07 in briefs like "0507AI大事".
    m = re.search(r"(?<!\d)(\d{2})(\d{2})(?!\d)", raw)
    if m:
        month, day = int(m.group(1)), int(m.group(2))
        if 1 <= month <= 12 and 1 <= day <= 31:
            return date(today.year, month, day)

    m = re.search(r"(?<!\d)(\d{1,2})[./-](\d{1,2})(?:\s*(?:日|号|ai|AI|大事|新闻))?", raw)
    if m:
        month, day = int(m.group(1)), int(m.group(2))
        if 1 <= month <= 12 and 1 <= day <= 31:
            return date(today.year, month, day)

    if any(word in raw for word in ("昨天", "昨日")):
        return today - timedelta(days=1)
    if any(word in raw for word in ("今天", "今日", "当天", "当日")):
        return today

    return None


def parse_datetime(value) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        if re.fullmatch(r"\d{8}", text):
            return datetime.strptime(text, "%Y%m%d")
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except Exception:
        return None


def item_datetime(item: SourceItem) -> datetime | None:
    """Prefer event/update timestamps that mean "news freshness" for the source."""
    metrics = item.metrics or {}
    raw = item.raw or {}
    candidates = []
    if item.source == "github_trending":
        candidates.extend([metrics.get("updated_at"), raw.get("pushed_at"), item.published_at])
    else:
        candidates.extend([
            item.published_at,
            metrics.get("published_at"),
            metrics.get("updated_at"),
            raw.get("published_at"),
            raw.get("published"),
            raw.get("upload_date"),
        ])
    for value in candidates:
        dt = parse_datetime(value)
        if dt:
            return dt
    return None


def _as_utc_date(dt: datetime) -> date:
    if dt.tzinfo is None:
        return dt.date()
    return dt.astimezone(timezone.utc).date()


def item_matches_target_date(item: SourceItem, target: date | None, *, window_days: int = 0) -> bool | None:
    if target is None:
        return None
    dt = item_datetime(item)
    if dt is None:
        return None
    item_day = _as_utc_date(dt)
    return abs((item_day - target).days) <= window_days


def domain_for_url(url: str | None) -> str:
    try:
        return urlparse(url or "").netloc.lower().removeprefix("www.")
    except Exception:
        return ""


def is_suspicious_url(url: str | None) -> bool:
    lower = (url or "").strip().lower()
    if not lower:
        return True
    if any(pattern in lower for pattern in SUSPICIOUS_URL_PATTERNS):
        return True
    parsed = urlparse(lower)
    if parsed.scheme not in {"http", "https"}:
        return True
    if parsed.netloc == "news.ycombinator.com":
        try:
            item_id = int((parse_qs(parsed.query).get("id") or ["0"])[0])
            if item_id < 20_000_000:
                return True
        except Exception:
            return True
    return False


def _has_ascii_token(text: str, token: str) -> bool:
    return bool(re.search(rf"(?<![a-z0-9]){re.escape(token.lower())}(?![a-z0-9])", text))


def ai_relevance_score(item: SourceItem) -> float:
    """Score whether an item is genuinely about the AI industry, not just text containing "ai"."""
    text = f"{item.title or ''} {item.summary or ''} {item.url or ''} {item.source_category or ''}".lower()
    domain = domain_for_url(item.url)
    score = 0.0

    for keyword in STRONG_AI_KEYWORDS:
        if keyword in text:
            score += 1.6
    for phrase in AI_PHRASES:
        if phrase.lower() in text:
            score += 1.35
    for token in GENERIC_AI_TOKENS:
        if _has_ascii_token(text, token):
            score += 0.55 if token not in {"ai", "llm"} else 0.85

    if domain in OFFICIAL_DOMAINS or any(domain.endswith(f".{d}") for d in OFFICIAL_DOMAINS):
        score += 0.7
    category = (item.source_category or "").lower()
    if any(word in category for word in ("official", "research", "paper", "company")):
        score += 0.4

    distractor_hits = sum(1 for word in NON_NEWS_DISTRACTORS if word in text)
    if distractor_hits and not any(keyword in text for keyword in STRONG_AI_KEYWORDS):
        score -= 1.5 + distractor_hits * 0.35
    if re.search(r"第\s*\d+\s*話", text) and not any(keyword in text for keyword in STRONG_AI_KEYWORDS):
        score -= 1.2

    return max(0.0, round(score, 3))


def is_ai_related(item: SourceItem) -> bool:
    return ai_relevance_score(item) >= 1.0


def authority_score(item: SourceItem) -> float:
    domain = domain_for_url(item.url)
    source = item.source or ""
    score = {
        "arxiv": 0.75,
        "rss": 0.58,
        "hackernews": 0.50,
        "youtube": 0.36,
        "github_trending": 0.24,
        "reddit": 0.18,
    }.get(source, 0.25)
    if domain in OFFICIAL_DOMAINS or any(domain.endswith(f".{d}") for d in OFFICIAL_DOMAINS):
        score += 0.35
    if domain == "github.com" and source == "github_trending":
        score -= 0.05
    if "official" in (item.source_category or "").lower():
        score += 0.18
    return max(0.0, min(1.0, score))


def heat_score(item: SourceItem) -> float:
    metrics = item.metrics or {}
    heat = 0.0
    scales = {
        "score": 500.0,
        "comments": 300.0,
        "num_comments": 300.0,
        "stars": 50000.0,
        "forks": 10000.0,
        "view_count": 50000.0,
        "like_count": 5000.0,
    }
    for key, scale in scales.items():
        try:
            value = float(metrics.get(key) or 0)
        except Exception:
            value = 0.0
        heat += min(value / scale, 1.0) * 0.12
    return min(1.0, heat)


def item_priority(item: SourceItem, target: date | None = None) -> float:
    relevance = ai_relevance_score(item)
    if is_suspicious_url(item.url) or relevance < 1.0:
        return 0.0
    score = 0.20 + authority_score(item) * 0.34 + heat_score(item) * 0.20 + min(relevance / 5.0, 1.0) * 0.18
    match = item_matches_target_date(item, target)
    if match is True:
        score += 0.22
    elif match is False:
        score -= 0.42
    elif target is not None:
        score -= 0.10
    if item.source == "github_trending" and target is not None:
        score -= 0.12
    return max(0.0, min(1.0, score))


def filter_and_rank_source_items(
    items: list[SourceItem],
    *,
    user_brief: str | None = None,
    window_days: int = 0,
    keep_undated: bool = True,
) -> tuple[list[SourceItem], dict]:
    target = parse_target_date(user_brief)
    kept: list[SourceItem] = []
    stats = {
        "input": len(items),
        "target_date": target.isoformat() if target else None,
        "window_days": window_days,
        "dropped_suspicious_url": 0,
        "dropped_non_ai": 0,
        "dropped_outside_date": 0,
        "kept_undated": 0,
    }

    for item in items:
        if is_suspicious_url(item.url):
            stats["dropped_suspicious_url"] += 1
            continue
        if not is_ai_related(item):
            stats["dropped_non_ai"] += 1
            continue
        match = item_matches_target_date(item, target, window_days=window_days)
        if match is False:
            stats["dropped_outside_date"] += 1
            continue
        if match is None and target is not None:
            if not keep_undated:
                stats["dropped_outside_date"] += 1
                continue
            item.metrics["date_unverified"] = True
            stats["kept_undated"] += 1
        item.metrics["source_priority"] = round(item_priority(item, target), 3)
        kept.append(item)

    kept.sort(key=lambda item: item_priority(item, target), reverse=True)
    stats["output"] = len(kept)
    return kept, stats
