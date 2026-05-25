"""Material Scout - turn research suggestions into a traceable material pack.

This stage sits between research and creative treatment. It does not decide the
story; it verifies what the story can actually show:
- fetch article text into local markdown when possible (trafilatura if present)
- warm screenshot cache for source URLs when enabled
- find open-license image/video candidates from Wikimedia/Openverse
- prepare video search queries for yt-dlp based clip search
"""
from __future__ import annotations

import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import time
from contextlib import contextmanager
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus, urljoin, urlparse

import httpx
from PIL import Image, ImageFilter, ImageStat

from apis.open_media import search_openverse, search_wikimedia
from apis.youtube_data import search_creative_commons_videos
from core.material_source_router import route_material_assets
from core.news_filters import is_suspicious_url
from core.quality_guards import ensure_research_visual_assets, is_real_url
from core.state import MaterialAsset, MaterialPack, PipiState


UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
)


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.skip_depth = 0
        self.title = ""
        self._in_title = False
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs):
        if tag in {"script", "style", "noscript", "svg"}:
            self.skip_depth += 1
        if tag == "title":
            self._in_title = True
        if tag in {"p", "h1", "h2", "h3", "li", "blockquote"}:
            self.parts.append("\n")

    def handle_endtag(self, tag: str):
        if tag in {"script", "style", "noscript", "svg"} and self.skip_depth:
            self.skip_depth -= 1
        if tag == "title":
            self._in_title = False
        if tag in {"p", "h1", "h2", "h3", "li", "blockquote"}:
            self.parts.append("\n")

    def handle_data(self, data: str):
        text = re.sub(r"\s+", " ", data or "").strip()
        if not text or self.skip_depth:
            return
        if self._in_title:
            self.title += f" {text}"
        elif len(text) > 1:
            self.parts.append(text)

    def result(self) -> tuple[str, str]:
        title = re.sub(r"\s+", " ", self.title).strip()
        text = re.sub(r"\n{3,}", "\n\n", "\n".join(self.parts))
        text = re.sub(r"[ \t]{2,}", " ", text).strip()
        return title, text


class _VideoUrlExtractor(HTMLParser):
    """Extract direct video URLs advertised by a source page."""

    _META_NAMES = {
        "og:video",
        "og:video:url",
        "og:video:secure_url",
        "twitter:player:stream",
        "twitter:player:stream:content_type",
    }

    def __init__(self, base_url: str):
        super().__init__()
        self.base_url = base_url
        self.urls: list[str] = []

    def _add(self, value: Any) -> None:
        raw = html.unescape(str(value or "")).strip()
        if not raw:
            return
        url = urljoin(self.base_url, raw)
        if _looks_like_direct_video_url(url) and url not in self.urls:
            self.urls.append(url)

    def handle_starttag(self, tag: str, attrs):
        attrs_dict = {str(k or "").lower(): v for k, v in attrs}
        tag = tag.lower()
        if tag in {"video", "source"}:
            self._add(attrs_dict.get("src"))
            return
        if tag == "meta":
            name = str(attrs_dict.get("property") or attrs_dict.get("name") or "").lower()
            if name in self._META_NAMES or "video" in name:
                self._add(attrs_dict.get("content"))
        elif tag == "link":
            mime = str(attrs_dict.get("type") or "").lower()
            rel = str(attrs_dict.get("rel") or "").lower()
            if mime.startswith("video/") or "video" in rel:
                self._add(attrs_dict.get("href"))


def _sha(text: str, n: int = 16) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:n]


def _material_cache_root(state: PipiState | None = None, cfg: dict | None = None) -> Path | None:
    cache_cfg = (cfg or {})
    if cache_cfg.get("enabled", True) is False:
        return None
    configured = cache_cfg.get("dir") or cache_cfg.get("cache_dir")
    if configured:
        return Path(str(configured)).expanduser()
    if state is None:
        return Path("./data/cache/material_scout")
    return Path(state.config.get("cache_dir", "./data/cache")) / "material_scout"


def _cache_path(cache_dir: Path | None, namespace: str, key: str) -> Path | None:
    if cache_dir is None:
        return None
    safe_key = _sha(key, 24)
    return cache_dir / namespace / f"{safe_key}.json"


def _read_json_cache(path: Path | None, ttl_seconds: int | float) -> Any | None:
    if path is None or not path.exists():
        return None
    try:
        if ttl_seconds > 0 and time.time() - path.stat().st_mtime > float(ttl_seconds):
            return None
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _write_json_cache(path: Path | None, payload: Any) -> None:
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
    except Exception:
        pass


@contextmanager
def _shared_rate_limit(cache_dir: Path | None, name: str, min_interval_seconds: float):
    """Cross-process best-effort rate limit for parallel material runs."""
    if cache_dir is None or min_interval_seconds <= 0:
        yield
        return
    rate_dir = cache_dir / "rate_limits"
    rate_dir.mkdir(parents=True, exist_ok=True)
    lock_path = rate_dir / f"{name}.lock"
    ts_path = rate_dir / f"{name}.ts"
    with lock_path.open("a+") as lock:
        try:
            import fcntl

            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        except Exception:
            pass
        try:
            try:
                last = float(ts_path.read_text(encoding="utf-8"))
            except Exception:
                last = 0.0
            wait = float(min_interval_seconds) - max(0.0, time.time() - last)
            if wait > 0:
                time.sleep(wait)
            yield
            try:
                ts_path.write_text(str(time.time()), encoding="utf-8")
            except Exception:
                pass
        finally:
            try:
                import fcntl

                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
            except Exception:
                pass


def _assets_from_cached_rows(rows: Any) -> list[MaterialAsset] | None:
    if not isinstance(rows, list):
        return None
    out: list[MaterialAsset] = []
    for row in rows:
        try:
            out.append(MaterialAsset.model_validate(row))
        except Exception:
            return None
    return out


def _clean(text: Any, limit: int | None = None) -> str:
    out = re.sub(r"\s+", " ", str(text or "")).strip()
    return out[:limit] if limit else out


def _entity_first_query(text: Any, limit: int) -> str | None:
    raw = re.sub(r"\s+", " ", str(text or "")).strip()
    raw = re.sub(r"\bfiletype\s*:\s*\w+\b", " ", raw, flags=re.IGNORECASE)
    raw = re.sub(r"https?://\S+", " ", raw)
    lowered = raw.lower()
    phrases: list[str] = []
    for needles, phrase in _ENTITY_QUERY_PATTERNS:
        if any(needle in lowered for needle in needles):
            phrases.append(phrase)
    explicit = [
        token
        for token in re.findall(r"\b[A-Z][A-Za-z0-9.+-]{2,}\b|\b[A-Z]{2,}\b", raw)
        if token.lower().strip(".+-") not in _ENTITY_STOP
    ]
    numbers = [
        re.sub(r"\s+", "", value)
        for value in re.findall(r"\d+(?:\.\d+)?%|\d+(?:\.\d+)?\s*(?:倍|条|个|亿|万|m|b|k)", raw, flags=re.IGNORECASE)
        if value not in {"00", "000"} and not re.fullmatch(r"\d{5,}", value.strip())
    ]
    parts: list[str] = []
    seen: set[str] = set()
    if not phrases and not explicit:
        return None
    for item in [*phrases, *explicit, *numbers[:2]]:
        key = item.lower()
        if key in seen:
            continue
        seen.add(key)
        parts.append(item)
    if not parts:
        return None
    return _clean(" ".join(parts), limit)


def _clean_media_query_for_search(text: Any, limit: int = 80) -> str:
    """Convert visual/script hints into a compact searchable entity query."""
    entity_query = _entity_first_query(text, limit)
    if entity_query:
        return entity_query
    out = re.sub(r"<[^>]+>", " ", str(text or ""))
    out = re.sub(r"https?://\S+", " ", out)
    out = re.sub(r"\bfiletype\s*:\s*\w+\b", " ", out, flags=re.IGNORECASE)
    out = re.sub(r"&[#a-zA-Z0-9]+;", " ", out)
    out = re.sub(
        r"(截图|页面|高亮|快速|闪过|显示|动画展示|左侧|右侧|红色|图标|背景|切换|镜头|logo|Logo|视频|画面|打勾|标记|计时器|分裂屏幕)",
        " ",
        out,
    )
    out = re.sub(r"[，。！？；：、,.!?;:()（）【】《》“”\"'<>]+", " ", out)
    tokens = re.findall(r"[A-Za-z][A-Za-z0-9.+-]{1,}|\d+(?:\.\d+)?%?|[\u4e00-\u9fff]{2,}", out)
    kept: list[str] = []
    seen: set[str] = set()
    for token in tokens:
        lower = token.lower()
        if lower in {"filetype", "video"}:
            continue
        if re.fullmatch(r"\d+(?:\.\d+)?", token):
            continue
        if token in {"00", "000"}:
            continue
        if lower in seen or lower in _GENERIC_MEDIA_QUERIES or lower in _ENTITY_STOP:
            continue
        seen.add(lower)
        kept.append(token)
        if len(" ".join(kept)) >= limit:
            break
    cleaned = " ".join(kept).strip()
    return _clean(cleaned or out, limit)


def _host(url: str) -> str:
    return urlparse(url).netloc.replace("www.", "")


def _row_url(row: Any) -> str:
    if isinstance(row, dict):
        return str(row.get("url") or row.get("source_url") or row.get("link") or "").strip()
    return ""


def _row_purpose(row: Any, fallback: str) -> str:
    if isinstance(row, dict):
        return _clean(
            row.get("purpose")
            or row.get("text")
            or row.get("summary")
            or row.get("title")
            or row.get("claim")
            or fallback,
            90,
        )
    return fallback


def _collect_source_targets(state: PipiState) -> list[dict]:
    """Collect concrete source URLs from topic + research pack."""
    targets: list[dict] = []
    seen: set[str] = set()

    def add(url: str, purpose: str, title: str = "") -> None:
        url = (url or "").strip()
        if not is_real_url(url) or is_suspicious_url(url) or url.lower() in seen:
            return
        seen.add(url.lower())
        targets.append({"url": url, "purpose": _clean(purpose, 90), "title": _clean(title, 120)})

    topic = state.selected_topic
    pack = state.research_pack
    if topic:
        for item in topic.source_items:
            add(item.url, item.title or item.summary or "选题主来源", item.title)
    if pack:
        for row in pack.screenshot_targets:
            add(_row_url(row), _row_purpose(row, "截图素材"), _clean(row.get("title") if isinstance(row, dict) else ""))
        for rows, label in [
            (pack.facts, "事实来源"),
            (pack.quotes, "原话来源"),
            (pack.related_drama, "背景来源"),
        ]:
            for row in rows:
                add(_row_url(row), _row_purpose(row, label))
        for url in pack.screenshots:
            add(str(url), "研究员建议截图")
    return targets


def _extract_html(html: str, url: str) -> tuple[str, str, str]:
    """Return title, text, provider. Prefer trafilatura/Crawl4AI-style clean text."""
    try:
        import trafilatura

        text = trafilatura.extract(
            html,
            url=url,
            include_comments=False,
            include_tables=False,
            favor_precision=True,
        )
        meta = trafilatura.extract_metadata(html)
        title = _clean(getattr(meta, "title", "") if meta else "")
        if text and len(text.strip()) >= 120:
            return title, text.strip(), "trafilatura"
    except Exception:
        pass

    parser = _TextExtractor()
    try:
        parser.feed(html)
        title, text = parser.result()
        return title, text, "html_parser"
    except Exception:
        return "", "", "html_parser"


def _fetch_article_asset(url: str, purpose: str, out_dir: Path) -> MaterialAsset:
    out_dir.mkdir(parents=True, exist_ok=True)
    host = _host(url)
    if host in _VIDEO_URL_BLOCKED_HOSTS:
        return MaterialAsset(
            kind="article",
            provider="video_page",
            source_url=url,
            title=host,
            description="视频来源页可作为画面线索，优先下载或截图后使用。",
            purpose=purpose,
            status="skipped",
            metadata={"host": host, "skip_reason": "video_platform_page"},
        )
    article_path = out_dir / f"{_sha(url)}.md"
    if article_path.exists() and article_path.stat().st_size > 200:
        title = article_path.read_text(encoding="utf-8", errors="ignore").splitlines()[0].lstrip("# ").strip()
        return MaterialAsset(
            kind="article",
            provider="cache",
            source_url=url,
            title=title,
            description=purpose,
            purpose=purpose,
            local_path=str(article_path),
            status="ready",
            metadata={"host": _host(url)},
        )

    try:
        with httpx.Client(timeout=20, follow_redirects=True, headers={"User-Agent": UA}) as client:
            r = client.get(url)
            r.raise_for_status()
            ctype = r.headers.get("content-type", "")
            if "text/html" not in ctype and "application/xhtml" not in ctype:
                return MaterialAsset(
                    kind="article",
                    provider="http",
                    source_url=url,
                    title=_host(url),
                    description=f"非 HTML 来源：{ctype}",
                    purpose=purpose,
                    status="candidate",
                    metadata={"content_type": ctype},
                )
            title, text, provider = _extract_html(r.text, url)
    except Exception as e:
        status_code = e.response.status_code if isinstance(e, httpx.HTTPStatusError) and e.response is not None else None
        return MaterialAsset(
            kind="article",
            provider="http",
            source_url=url,
            title=_host(url),
            description=str(e)[:180],
            purpose=purpose,
            status="failed",
            metadata={"host": _host(url), "http_status": status_code, "error": str(e)[:240]},
        )

    if len(text) < 120:
        return MaterialAsset(
            kind="article",
            provider=provider,
            source_url=url,
            title=title or _host(url),
            description="来源页面可截图展示",
            purpose=purpose,
            status="candidate",
            metadata={"host": _host(url), "text_chars": len(text)},
        )

    title = title or _host(url)
    body = f"# {title}\n\nSource: {url}\nPurpose: {purpose}\n\n{text[:12000]}\n"
    article_path.write_text(body, encoding="utf-8")
    return MaterialAsset(
        kind="article",
        provider=provider,
        source_url=url,
        title=title,
        description=_clean(text, 240),
        purpose=purpose,
        local_path=str(article_path),
        status="ready",
        metadata={"host": _host(url), "text_chars": len(text)},
    )


def _warm_screenshot_asset(url: str, purpose: str, state: PipiState) -> MaterialAsset:
    cache_dir = Path(state.config.get("cache_dir", "./data/cache")) / "screenshots"
    cache_dir.mkdir(parents=True, exist_ok=True)
    raw_png = cache_dir / f"{hashlib.md5(url.encode('utf-8')).hexdigest()[:16]}.png"
    ms_cfg = state.config.get("material_scout", {})
    harness_cfg = ms_cfg.get("browser_harness", {}) or {}
    harness_enabled = bool(harness_cfg.get("enabled", False))
    harness_prefer = bool(harness_cfg.get("prefer", False))
    provider = "cache"
    metadata = {"host": _host(url)}

    def try_playwright() -> bool:
        nonlocal provider, metadata
        try:
            from expression.visual.screenshot import _capture_screenshot

            ok = _capture_screenshot(url, raw_png)
            provider = "playwright"
            metadata["playwright_ok"] = ok
            return ok
        except Exception as exc:
            provider = "playwright"
            metadata["playwright_error"] = str(exc)
            return False

    def try_browser_harness() -> bool:
        nonlocal provider, metadata
        try:
            from apis.browser_harness_capture import capture_with_browser_harness

            ok, harness_meta = capture_with_browser_harness(
                url,
                raw_png,
                cdp_url=str(harness_cfg.get("cdp_url") or "http://127.0.0.1:9222"),
                headless=bool(harness_cfg.get("headless", True)),
                timeout=int(harness_cfg.get("timeout_seconds", 35)),
                wait_seconds=float(harness_cfg.get("wait_seconds", 4.0)),
            )
            provider = "browser-harness"
            metadata["browser_harness"] = harness_meta
            return ok
        except Exception as exc:
            provider = "browser-harness"
            metadata["browser_harness"] = {"error": str(exc)}
            return False

    if raw_png.exists() and raw_png.stat().st_size > 5000:
        status = "ready"
    elif os.getenv("PIPI_DISABLE_LIVE_SCREENSHOT", "0") == "1":
        status = "skipped"
    else:
        ok = False
        if harness_enabled and harness_prefer:
            ok = try_browser_harness()
            if not ok:
                ok = try_playwright()
        else:
            ok = try_playwright()
            if not ok and harness_enabled:
                ok = try_browser_harness()
        status = "ready" if ok else "candidate"
        if not ok and metadata.get("browser_harness"):
            provider = "browser-harness+playwright" if harness_prefer else "playwright+browser-harness"

    if status == "ready":
        quality = _screenshot_quality_report(raw_png)
        metadata["screenshot_quality"] = quality
        if not quality.get("ok"):
            status = "candidate"
            metadata["screenshot_rejected"] = quality.get("reason") or "low_quality"

    return MaterialAsset(
        kind="web_screenshot",
        provider=provider,
        source_url=url,
        title=_host(url),
        description=purpose,
        purpose=purpose,
        local_path=str(raw_png) if status == "ready" and raw_png.exists() else None,
        status=status,
        mime_type="image/png",
        metadata=metadata,
    )


def _screenshot_quality_report(path: Path) -> dict:
    if not path.exists() or path.stat().st_size < 5000:
        return {"ok": False, "reason": "missing_or_too_small"}
    try:
        image = Image.open(path).convert("RGB")
    except Exception as exc:
        return {"ok": False, "reason": f"decode_error:{exc}"}
    if image.width < 320 or image.height < 320:
        return {"ok": False, "reason": "too_small", "width": image.width, "height": image.height}

    small = image.resize((128, 160), Image.Resampling.BILINEAR)
    gray = small.convert("L")
    gray_inner = gray.crop((6, 6, max(7, gray.width - 6), max(7, gray.height - 6)))
    stat = ImageStat.Stat(gray_inner)
    edge = gray_inner.filter(ImageFilter.FIND_EDGES)
    edge_stat = ImageStat.Stat(edge)
    pixels = list(gray_inner.getdata())
    total = max(1, len(pixels))
    white_ratio = sum(1 for value in pixels if value >= 244) / total
    black_ratio = sum(1 for value in pixels if value <= 10) / total
    brightness = float(stat.mean[0] / 255)
    contrast = float(stat.stddev[0] / 255)
    edge_density = float(edge_stat.mean[0] / 255)

    reason = ""
    if white_ratio > 0.98 and contrast < 0.03:
        reason = "blank_or_blocked_page"
    elif black_ratio > 0.96 and contrast < 0.03:
        reason = "blank_or_blocked_page"
    elif (white_ratio > 0.86 or black_ratio > 0.88) and edge_density < 0.018 and contrast < 0.16:
        reason = "blank_or_blocked_page"
    elif edge_density < 0.007 and contrast < 0.05:
        reason = "near_blank_page"
    return {
        "ok": not reason,
        "reason": reason,
        "width": image.width,
        "height": image.height,
        "brightness": round(brightness, 4),
        "contrast": round(contrast, 4),
        "edge_density": round(edge_density, 4),
        "white_ratio": round(white_ratio, 4),
        "black_ratio": round(black_ratio, 4),
    }


def _topic_query(state: PipiState) -> str:
    topic = state.selected_topic
    if not topic:
        return state.user_brief or "AI technology"
    words = [topic.title, topic.angle, *topic.keywords[:5]]
    return _clean(" ".join(w for w in words if w), 120)


_GENERIC_MEDIA_QUERIES = {
    "ai",
    "artificial intelligence",
    "machine learning",
    "neural network",
    "technology",
    "ai technology",
    "zero-shot",
    "zero shot",
    "video generation",
    "joint",
    "camera",
    "motion",
    "control",
    "generation",
    "trusted",
    "access",
    "cyber",
}

_ENTITY_ALLOWLIST = {
    "actcam", "unipool", "emo", "moe", "openai", "claude", "anthropic",
    "spacex", "programbench", "fazeshift", "gpt-5", "gpt-5.5", "gpt-5.5-cyber",
    "meta", "llama", "deepseek", "deepseekv4", "oncoagent", "hackernews",
    "carousel", "chatbot",
}

_ENTITY_STOP = {
    "zero-shot", "zero", "shot", "joint", "camera", "motion", "control",
    "video", "generation", "scaling", "trusted", "access", "cyber",
    "agents", "launch", "deal", "scores", "investors", "powered",
    "finance", "ops", "starting", "accounts", "receivable",
    "article", "url", "points", "comments",
}

_ENTITY_QUERY_PATTERNS: list[tuple[tuple[str, ...], str]] = [
    (("anthropic", "claude"), "Anthropic Claude AI growth revenue"),
    (("meta", "llama", "facebook"), "Meta AI Llama employee morale"),
    (("deepseek", "deepseekv4", "deepseek v4"), "DeepSeek V4 open model benchmark"),
    (("oncoagent", "oncology", "肿瘤", "联邦学习"), "OncoAgent oncology clinical decision paper"),
    (("carousel", "轮播图", "chatbot", "聊天机器人"), "carousel website AI chatbot"),
    (("ai video", "闪烁", "flicker", "haunted ai video"), "AI video flicker bug research"),
    (("ai art", "hate ai art", "ai 艺术"), "AI art public reaction"),
    (("hackernews", "hacker news", "news.ycombinator", "hn热帖"), "Hacker News AI discussion"),
]

_VIDEO_FILE_EXTENSIONS = {".mp4", ".m4v", ".mov", ".webm", ".ogv"}

_VIDEO_URL_BLOCKED_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "youtu.be",
    "twitter.com",
    "x.com",
    "tiktok.com",
    "www.tiktok.com",
}

_WEAK_VIDEO_ENTITY_TERMS = {
    "ai",
    "llm",
    "ml",
    "gpt",
    "demo",
    "paper",
    "research",
    "model",
    "models",
    "agent",
    "agents",
    "carousel",
    "chatbot",
    "website",
}

_VIDEO_GENERIC_TERMS = _GENERIC_MEDIA_QUERIES | {
    "ai",
    "artificial",
    "intelligence",
    "demo",
    "demos",
    "overview",
    "news",
    "official",
    "technology",
    "software",
    "computer",
    "using",
    "workflow",
}

_INSTRUCTIONAL_VIDEO_MARKERS = {
    "how to",
    "tutorial",
    "course",
    "lesson",
    "class",
    "walkthrough",
    "step by step",
    "fast & easy",
    "no yapping",
    "完全教程",
    "教程",
    "课程",
}

_ENTITY_ALIASES = {
    "anthropic": {"anthropic", "claude", "dario", "amodei"},
    "claude": {"claude", "anthropic"},
    "openai": {"openai", "chatgpt", "gpt", "altman"},
    "meta": {"meta", "llama", "facebook"},
    "llama": {"llama", "meta", "facebook"},
    "deepseek": {"deepseek"},
    "deepseekv4": {"deepseek", "deepseekv4", "v4"},
    "oncoagent": {"oncoagent", "oncology", "cancer", "tumor"},
    "actcam": {"actcam"},
    "unipool": {"unipool"},
    "programbench": {"programbench"},
    "fazeshift": {"fazeshift"},
    "spacex": {"spacex", "starlink", "colossus"},
    "hackernews": {"hackernews", "hacker news", "news.ycombinator"},
}


def _query_specificity(query: str) -> float:
    q = (query or "").strip()
    if not q:
        return 0.0
    lower = q.lower()
    score = 0.2
    score += min(0.35, len(re.findall(r"\b[A-Z][A-Za-z0-9.+-]{2,}\b", q)) * 0.08)
    score += min(0.25, len(re.findall(r"[\u4e00-\u9fff]{3,}", q)) * 0.04)
    if any(token in lower for token in ("paper", "demo", "github", "official", "research", "agent", "cyber", "model")):
        score += 0.15
    if lower in _GENERIC_MEDIA_QUERIES:
        score -= 0.28
    return max(0.0, min(1.0, score))


def _add_query(rows: list[dict], query: str, purpose: str, source: str) -> None:
    query = _clean_media_query_for_search(query, 90)
    if not query or query.lower() in _GENERIC_MEDIA_QUERIES:
        return
    alpha_tokens = re.findall(r"\b[A-Za-z][A-Za-z0-9.+-]{1,}\b", query)
    if len(alpha_tokens) == 1 and not _query_entity_terms(query):
        return
    rows.append(
        {
            "query": query,
            "purpose": _clean(purpose, 120),
            "source": source,
            "specificity": round(_query_specificity(query), 3),
        }
    )


def _segment_media_query_rows(state: PipiState) -> list[dict]:
    rows: list[dict] = []
    for plan in (state.story_package or {}).get("scene_material_plan") or []:
        if not isinstance(plan, dict):
            continue
        purpose = _clean(
            plan.get("role")
            or (plan.get("fallback_animation") or {}).get("title_seed")
            or "分段素材计划",
            120,
        )
        for query in plan.get("search_terms") or []:
            _add_query(rows, str(query), purpose, f"scene_material_plan:{plan.get('segment_id')}")
        if plan.get("semantic_query"):
            _add_query(rows, str(plan["semantic_query"]), purpose, f"scene_material_plan:{plan.get('segment_id')}")

    script = state.final_script
    if script:
        for seg in script.segments:
            purpose = (seg.purpose or "").lower()
            if purpose in {"hook", "cta", "outro", "punchline"}:
                continue
            text = " ".join([seg.visual_hint, seg.text, seg.visual_style])
            if text:
                _add_query(rows, text, f"脚本段落素材：{seg.purpose}", f"segment:{seg.seg_id}")

    for req in (state.story_package or {}).get("material_backfill_requests") or []:
        if not isinstance(req, dict):
            continue
        for query in req.get("search_queries") or []:
            _add_query(rows, str(query), _clean(req.get("reason") or "缺口补抓素材", 120), "story_package")
    return rows


def _source_media_query_rows(state: PipiState) -> list[dict]:
    rows: list[dict] = []
    topic = state.selected_topic
    if topic:
        for item in topic.source_items[:6]:
            _add_query(rows, item.title, "主来源相关开放素材", "topic.source_items")
            if item.summary:
                _add_query(rows, f"{item.title} {item.summary}", "主来源摘要相关开放素材", "topic.source_items")
    pack = state.research_pack
    if pack:
        for row in list(pack.screenshot_targets or [])[:8]:
            if isinstance(row, dict):
                _add_query(
                    rows,
                    " ".join(str(row.get(k) or "") for k in ("title", "purpose", "url")),
                    "研究来源相关开放素材",
                    "research_pack.screenshot_targets",
                )
    return rows


def _media_query_rows(state: PipiState) -> list[dict]:
    rows: list[dict] = []
    rows.extend(_segment_media_query_rows(state))
    rows.extend(_source_media_query_rows(state))
    for query in _media_queries(state):
        _add_query(rows, query, "主题语义开放素材", "topic.semantic")

    out: list[dict] = []
    seen: set[str] = set()
    for row in sorted(rows, key=lambda item: item["specificity"], reverse=True):
        key = row["query"].lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(row)
    return out


def _media_queries(state: PipiState) -> list[str]:
    topic = state.selected_topic
    text = ""
    candidates: list[str] = []
    if topic:
        text = f"{topic.title} {topic.angle} {' '.join(topic.keywords)}".lower()
        semantic_map = [
            (
                ("browser", "skyvern", "playwright", "puppeteer", "web workflow"),
                ["browser automation", "software robot workflow", "computer workflow automation"],
            ),
            (
                ("agent", "codex", "coding", "code", "terminal", "developer", "mcp", "openyak", "claude code"),
                ["AI coding assistant", "software developer using computer", "terminal programming workflow"],
            ),
            (
                ("gpu", "nvidia", "compute", "data center", "chip"),
                ["GPU data center", "computer servers", "semiconductor chip"],
            ),
            (
                ("voice", "audio", "speech", "tts"),
                ["voice assistant", "audio waveform", "microphone studio"],
            ),
            (
                ("regulation", "policy", "safety", "copyright", "lawsuit"),
                ["AI regulation policy", "technology law hearing", "government technology policy"],
            ),
            (
                ("model", "llm", "gpt", "claude", "gemini", "deepseek", "openai", "anthropic"),
                ["artificial intelligence", "neural network", "machine learning"],
            ),
        ]
        for needles, queries in semantic_map:
            if any(needle in text for needle in needles):
                candidates.extend(queries)
        candidates.extend(k for k in topic.keywords if 3 <= len(k) <= 60 and "/" not in k)
        if "ai" in text or "artificial intelligence" in text:
            candidates.append("artificial intelligence")
    if state.user_brief:
        brief = state.user_brief.lower()
        if "ai" in brief:
            candidates.append("artificial intelligence")

    out: list[str] = []
    seen: set[str] = set()
    for query in candidates:
        cleaned = _clean(query, 80)
        key = cleaned.lower()
        if cleaned and key not in seen:
            seen.add(key)
            out.append(cleaned)
    return out or [_topic_query(state)]


def _query_entity_terms(query: str) -> set[str]:
    terms: set[str] = set()
    for token in re.findall(r"\b[A-Za-z][A-Za-z0-9.+-]{1,}\b", query or ""):
        lower = token.lower().strip(".+-")
        if not lower or lower in _ENTITY_STOP or lower in _GENERIC_MEDIA_QUERIES:
            continue
        has_internal_cap = any(ch.isupper() for ch in token[1:])
        has_digit = any(ch.isdigit() for ch in token)
        is_acronym = token.isupper() and len(token) >= 2
        if lower in _ENTITY_ALLOWLIST or has_internal_cap or has_digit or is_acronym:
            terms.add(lower)
    return terms


def _query_hard_entities(query: str) -> set[str]:
    return {term for term in _query_entity_terms(query) if term not in _WEAK_VIDEO_ENTITY_TERMS}


def _query_content_terms(query: str) -> set[str]:
    terms: set[str] = set()
    for token in re.findall(r"[A-Za-z][A-Za-z0-9.+-]{2,}|[\u4e00-\u9fff]{2,}", query or ""):
        lower = token.lower().strip(".+-")
        if not lower or lower in _VIDEO_GENERIC_TERMS or lower in _ENTITY_STOP:
            continue
        if re.fullmatch(r"\d+", lower):
            continue
        terms.add(lower)
    return terms


def _asset_search_text(asset: MaterialAsset) -> str:
    metadata = asset.metadata or {}
    return " ".join(
        str(value or "")
        for value in [
            asset.title,
            asset.description,
            asset.purpose,
            asset.source_url,
            metadata.get("foreign_landing_url"),
            metadata.get("source"),
            metadata.get("source_page"),
            metadata.get("canonical_title"),
        ]
    ).lower()


def _entity_aliases(term: str) -> set[str]:
    return _ENTITY_ALIASES.get(term, {term})


def _matched_hard_entities(query: str, haystack: str) -> set[str]:
    matched: set[str] = set()
    for entity in _query_hard_entities(query):
        if any(alias and alias in haystack for alias in _entity_aliases(entity)):
            matched.add(entity)
    return matched


def _should_search_open_video(query: str) -> bool:
    cleaned = _clean_media_query_for_search(query, 90)
    if not cleaned or cleaned.lower() in _GENERIC_MEDIA_QUERIES:
        return False
    if _query_hard_entities(cleaned):
        return True
    terms = _query_content_terms(cleaned)
    return _query_specificity(cleaned) >= 0.58 and len(terms) >= 3


def _open_video_relevance_score(query: str, asset: MaterialAsset) -> float:
    cleaned = _clean_media_query_for_search(query, 90)
    if not _should_search_open_video(cleaned):
        return 0.0
    haystack = _asset_search_text(asset)
    hard_entities = _query_hard_entities(cleaned)
    matched_entities = _matched_hard_entities(cleaned, haystack)
    query_terms = _query_content_terms(cleaned)
    asset_terms = _query_content_terms(haystack)
    overlap = query_terms & asset_terms

    if hard_entities:
        if not matched_entities:
            return 0.0
        score = 0.58 + 0.16 * len(matched_entities) + 0.06 * len(overlap)
        return min(1.0, score)
    if len(query_terms) < 3 or len(overlap) < 2:
        return 0.0
    return min(0.82, 0.34 + 0.11 * len(overlap))


def _video_query_candidate_score(query: str, candidate: dict) -> float:
    query_lower = (query or "").lower()
    title_lower = f"{candidate.get('title') or ''} {candidate.get('channel') or ''}".lower()
    query_is_instructional = any(marker in query_lower for marker in _INSTRUCTIONAL_VIDEO_MARKERS)
    title_is_instructional = any(marker in title_lower for marker in _INSTRUCTIONAL_VIDEO_MARKERS)
    if title_is_instructional and not query_is_instructional:
        return 0.0

    asset = MaterialAsset(
        kind="open_video",
        provider="yt-dlp:candidate",
        source_url=str(candidate.get("url") or ""),
        title=str(candidate.get("title") or ""),
        description=str(candidate.get("channel") or ""),
        status="candidate",
    )
    score = _open_video_relevance_score(query, asset)
    if score > 0:
        return score
    query_terms = _query_content_terms(query)
    title_terms = _query_content_terms(f"{candidate.get('title') or ''} {candidate.get('channel') or ''}")
    overlap = query_terms & title_terms
    if len(query_terms) >= 3 and len(overlap) >= 2:
        return min(0.72, 0.3 + 0.1 * len(overlap))
    return 0.0


def _filter_video_query_candidates(query: str, candidates: list[dict]) -> list[dict]:
    scored: list[tuple[float, dict]] = []
    for candidate in candidates:
        score = _video_query_candidate_score(query, candidate)
        if score <= 0:
            continue
        row = dict(candidate)
        row["relevance_score"] = round(score, 4)
        scored.append((score, row))
    scored.sort(key=lambda row: row[0], reverse=True)
    return [row for _, row in scored]


def _looks_like_direct_video_url(url: str) -> bool:
    parsed = urlparse(str(url or "").strip())
    if parsed.scheme not in {"http", "https"}:
        return False
    host = parsed.netloc.lower().removeprefix("www.")
    if host in _VIDEO_URL_BLOCKED_HOSTS:
        return False
    suffix = Path(parsed.path).suffix.lower()
    if suffix in _VIDEO_FILE_EXTENSIONS:
        return True
    lower = url.lower()
    return any(marker in lower for marker in (".mp4?", ".webm?", ".mov?", ".m4v?", ".ogv?"))


def _extract_video_urls_from_html(page_html: str, base_url: str) -> list[str]:
    extractor = _VideoUrlExtractor(base_url)
    try:
        extractor.feed(page_html or "")
    except Exception:
        pass
    for pattern in [
        r'"(?:contentUrl|embedUrl|videoUrl)"\s*:\s*"([^"]+)"',
        r"'(?:contentUrl|embedUrl|videoUrl)'\s*:\s*'([^']+)'",
    ]:
        for match in re.finditer(pattern, page_html or "", flags=re.IGNORECASE):
            extractor._add(match.group(1))
    return extractor.urls


def _open_media_relevance_score(query: str, asset: MaterialAsset) -> float:
    entities = _query_entity_terms(query)
    if not entities:
        return 0.1
    haystack = _asset_search_text(asset)
    matched = {term for term in entities if term in haystack}
    if not matched:
        return 0.0
    return min(1.0, 0.35 + 0.18 * len(matched))


def _filter_open_media_assets(query: str, assets: list[MaterialAsset]) -> list[MaterialAsset]:
    scored = [
        (score, asset)
        for asset in assets
        if (
            score := (
                _open_video_relevance_score(query, asset)
                if asset.kind == "open_video"
                else _open_media_relevance_score(query, asset)
            )
        )
        > 0
    ]
    scored.sort(key=lambda row: row[0], reverse=True)
    out: list[MaterialAsset] = []
    for score, asset in scored:
        metadata = dict(asset.metadata or {})
        metadata["open_media_relevance_score"] = round(score, 4)
        metadata["query_entities"] = sorted(_query_entity_terms(query))
        if asset.kind == "open_video":
            metadata["query_hard_entities"] = sorted(_query_hard_entities(query))
            metadata["query_content_terms"] = sorted(_query_content_terms(query))[:12]
        out.append(asset.model_copy(update={"metadata": metadata}))
    return out


def _probe_video_query(
    query: str,
    *,
    timeout: int = 20,
    max_results: int = 3,
    cache_dir: Path | None = None,
    cache_ttl_seconds: int = 86400,
    rate_config: dict | None = None,
) -> tuple[str, list[dict]]:
    """Lightweight yt-dlp search without downloading any video."""
    cache_key = json.dumps({"query": query, "max_results": max_results}, ensure_ascii=False, sort_keys=True)
    cache_file = _cache_path(cache_dir, "video_query", cache_key)
    cached = _read_json_cache(cache_file, cache_ttl_seconds)
    if isinstance(cached, dict):
        return str(cached.get("status") or "candidate"), list(cached.get("candidates") or [])

    cmd = [
        "yt-dlp",
        "--dump-json",
        "--skip-download",
        "--playlist-end",
        str(max_results),
        "--default-search",
        f"ytsearch{max_results}:",
        "--match-filter",
        "duration>20 & duration<1800",
        "--no-warnings",
        query,
    ]
    try:
        with _shared_rate_limit(
            cache_dir,
            "yt_dlp",
            float((rate_config or {}).get("yt_dlp_min_interval_seconds", 1.5)),
        ):
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return "candidate", []
    candidates: list[dict] = []
    for line in (proc.stdout or "").splitlines():
        try:
            row = json.loads(line)
        except Exception:
            continue
        title = _clean(row.get("title"), 120)
        url = _clean(row.get("webpage_url") or row.get("url"), 200)
        if not title or not url:
            continue
        candidates.append(
            {
                "title": title,
                "url": url,
                "channel": _clean(row.get("channel") or row.get("uploader"), 80),
                "duration": row.get("duration"),
                "view_count": row.get("view_count"),
            }
        )
    if candidates:
        result = ("ready", candidates[:max_results])
        _write_json_cache(cache_file, {"status": result[0], "candidates": result[1]})
        return result
    if proc.returncode != 0:
        return "candidate", []
    result = ("failed", [])
    _write_json_cache(cache_file, {"status": result[0], "candidates": result[1]})
    return result


def _probe_video_query_with_runtime(
    query: str,
    *,
    timeout: int,
    max_results: int = 3,
    cache_dir: Path | None = None,
    cache_ttl_seconds: int = 86400,
    rate_config: dict | None = None,
) -> tuple[str, list[dict]]:
    try:
        return _probe_video_query(
            query,
            timeout=timeout,
            max_results=max_results,
            cache_dir=cache_dir,
            cache_ttl_seconds=cache_ttl_seconds,
            rate_config=rate_config,
        )
    except TypeError as exc:
        if "unexpected keyword" not in str(exc):
            raise
        return _probe_video_query(query, timeout=timeout)


def _video_query_pairs(state: PipiState) -> list[tuple[str, str]]:
    topic = state.selected_topic
    pack = state.research_pack
    queries: list[tuple[str, str]] = []

    if pack:
        for row in pack.clip_search_queries:
            if isinstance(row, dict):
                query = _clean_media_query_for_search(row.get("query") or row.get("url") or row.get("purpose"), 90)
                purpose = _clean(row.get("purpose") or "公开视频片段查询", 90)
                if query:
                    queries.append((query, purpose))
    if topic:
        queries.append((_clean_media_query_for_search(topic.title, 90), "选题公开视频片段"))
        for item in topic.source_items[:3]:
            queries.append((_clean_media_query_for_search(item.title, 90), "主来源相关视频"))
    return queries


def _youtube_cc_video_queries(
    state: PipiState,
    max_queries: int,
    *,
    max_results: int = 3,
    timeout: int = 20,
    cache_dir: Path | None = None,
    cache_ttl_seconds: int = 86400,
    rate_config: dict | None = None,
) -> list[MaterialAsset]:
    """Search YouTube CC candidates before falling back to blind yt-dlp search."""
    out: list[MaterialAsset] = []
    seen: set[str] = set()
    for query, purpose in _video_query_pairs(state):
        key = query.lower()
        if not query or key in seen:
            continue
        seen.add(key)
        cache_file = _cache_path(
            cache_dir,
            "youtube_cc_video_query",
            json.dumps({"query": query, "max_results": max_results}, ensure_ascii=False, sort_keys=True),
        )
        cached = _read_json_cache(cache_file, cache_ttl_seconds)
        if isinstance(cached, list):
            candidates = cached
        else:
            with _shared_rate_limit(
                cache_dir,
                "youtube_data_api",
                float((rate_config or {}).get("youtube_data_min_interval_seconds", 1.0)),
            ):
                try:
                    candidates = search_creative_commons_videos(query, count=max_results, timeout=timeout)
                except Exception:
                    candidates = []
            _write_json_cache(cache_file, candidates)
        candidates = _filter_video_query_candidates(query, candidates)
        status = "candidate" if candidates else "failed"
        out.append(
            MaterialAsset(
                kind="video_query",
                provider="youtube-data-api:creative-common",
                source_url=f"https://www.youtube.com/results?search_query={quote_plus(query)}&sp=EgIwAQ%253D%253D",
                title=query,
                description="YouTube Data API 已筛 Creative Commons / embeddable / HD / short；下载仍由 yt-dlp 完成。",
                purpose=purpose,
                status=status,
                license="Creative Commons",
                metadata={
                    "query": query,
                    "candidates": candidates,
                    "precheck_status": "ready" if candidates else "failed",
                    "ready_material": False,
                    "youtube_filter": {
                        "videoLicense": "creativeCommon",
                        "videoEmbeddable": True,
                        "videoDefinition": "high",
                        "videoDuration": "short",
                    },
                },
            )
        )
        if len(out) >= max_queries:
            break
    return out


def _video_queries(
    state: PipiState,
    max_queries: int,
    *,
    precheck: bool = True,
    timeout: int = 20,
    cache_dir: Path | None = None,
    cache_ttl_seconds: int = 86400,
    rate_config: dict | None = None,
) -> list[MaterialAsset]:
    queries = _video_query_pairs(state)

    out: list[MaterialAsset] = []
    seen: set[str] = set()
    for query, purpose in queries:
        key = query.lower()
        if not query or key in seen:
            continue
        seen.add(key)
        status = "candidate"
        precheck_status = "not_checked"
        candidates = []
        provider = "yt-dlp"
        description = "后续 clip_search 可用该 query 搜公开视频；默认不预下载。"
        if precheck:
            precheck_status, candidates = _probe_video_query_with_runtime(
                query,
                timeout=timeout,
                cache_dir=cache_dir,
                cache_ttl_seconds=cache_ttl_seconds,
                rate_config=rate_config,
            )
            candidates = _filter_video_query_candidates(query, candidates)
            if precheck_status == "ready" and not candidates:
                precheck_status = "candidate"
            status = "candidate" if precheck_status in {"ready", "candidate"} else "failed"
            provider = "yt-dlp:prechecked-query"
            description = "已用 yt-dlp 轻量预检公开视频候选；这是查询线索，不是本地 ready 视频。"
        out.append(
            MaterialAsset(
                kind="video_query",
                provider=provider,
                source_url=f"https://www.youtube.com/results?search_query={quote_plus(query)}",
                title=query,
                description=description,
                purpose=purpose,
                status=status,
                metadata={
                    "query": query,
                    "candidates": candidates,
                    "precheck_status": precheck_status,
                    "ready_material": False,
                },
            )
        )
        if len(out) >= max_queries:
            break
    return out


def _iter_direct_video_urls(value: Any) -> list[str]:
    urls: list[str] = []
    if isinstance(value, str):
        if _looks_like_direct_video_url(value):
            urls.append(value)
        return urls
    if isinstance(value, list | tuple | set):
        for item in value:
            urls.extend(_iter_direct_video_urls(item))
        return urls
    if isinstance(value, dict):
        for key, item in value.items():
            key_text = str(key or "").lower()
            if any(marker in key_text for marker in ("video", "media", "asset", "source", "url")):
                urls.extend(_iter_direct_video_urls(item))
        return urls
    return urls


def _source_item_video_rows(state: PipiState) -> list[dict]:
    rows: list[dict] = []
    topic = state.selected_topic
    if not topic:
        return rows
    for item in topic.source_items:
        source_page = item.url
        title = item.title or _host(source_page)
        for url in item.media_urls:
            if _looks_like_direct_video_url(url):
                rows.append({"url": url, "source_page": source_page, "title": title, "discovery": "source_item.media_urls"})
        for url in _iter_direct_video_urls(item.raw):
            rows.append({"url": url, "source_page": source_page, "title": title, "discovery": "source_item.raw"})
    return rows


def _discover_page_video_urls(
    url: str,
    *,
    cache_dir: Path | None = None,
    cache_ttl_seconds: int = 86400,
    rate_config: dict | None = None,
) -> list[str]:
    if not is_real_url(url):
        return []
    cache_file = _cache_path(cache_dir, "source_video_discovery", url)
    cached = _read_json_cache(cache_file, cache_ttl_seconds)
    if isinstance(cached, list):
        return [str(item) for item in cached if _looks_like_direct_video_url(str(item))]
    try:
        with _shared_rate_limit(
            cache_dir,
            "source_video_discovery",
            float((rate_config or {}).get("source_video_min_interval_seconds", 1.0)),
        ):
            with httpx.Client(timeout=20, follow_redirects=True, headers={"User-Agent": UA}) as client:
                response = client.get(url)
                response.raise_for_status()
                ctype = response.headers.get("content-type", "")
                if "text/html" not in ctype and "application/xhtml" not in ctype:
                    return []
                urls = _extract_video_urls_from_html(response.text, url)
    except Exception:
        urls = []
    _write_json_cache(cache_file, urls)
    return urls


def _source_video_assets(
    state: PipiState,
    targets: list[dict],
    videos_dir: Path,
    *,
    max_videos: int = 4,
    max_pages: int = 4,
    download: bool = True,
    max_mb: int = 80,
    cache_dir: Path | None = None,
    cache_ttl_seconds: int = 86400,
    rate_config: dict | None = None,
) -> list[MaterialAsset]:
    rows = _source_item_video_rows(state)
    seen_urls = {row["url"].lower() for row in rows}
    for target in targets[:max_pages]:
        if len(rows) >= max_videos:
            break
        page_url = target.get("url") or ""
        for video_url in _discover_page_video_urls(
            page_url,
            cache_dir=cache_dir,
            cache_ttl_seconds=cache_ttl_seconds,
            rate_config=rate_config,
        ):
            key = video_url.lower()
            if key in seen_urls:
                continue
            seen_urls.add(key)
            rows.append(
                {
                    "url": video_url,
                    "source_page": page_url,
                    "title": target.get("title") or _host(page_url),
                    "discovery": "html.video",
                }
            )
            if len(rows) >= max_videos:
                break

    assets: list[MaterialAsset] = []
    for row in rows[:max_videos]:
        url = row["url"]
        source_page = row.get("source_page") or ""
        asset = MaterialAsset(
            kind="open_video",
            provider="source_page",
            source_url=url,
            title=_clean(row.get("title") or Path(urlparse(url).path).stem or _host(source_page), 120),
            description="来源页直接暴露的视频素材；优先作为真实信息素材使用，需保留来源页追踪。",
            purpose="来源页视频素材",
            status="candidate",
            mime_type=f"video/{Path(urlparse(url).path).suffix.lower().lstrip('.') or 'mp4'}",
            metadata={
                "source_page": source_page,
                "discovery": row.get("discovery") or "source_page",
                "rights_note": "source_page_media_verify_before_publish",
                "query_hard_entities": sorted(_query_hard_entities(row.get("title") or source_page)),
            },
        )
        if download:
            asset = _download_open_video_asset(asset, videos_dir, max_mb=max_mb)
        assets.append(asset)
    return assets


def _open_media_assets(
    query: str,
    count: int,
    *,
    cache_dir: Path | None = None,
    cache_ttl_seconds: int = 86400,
    rate_config: dict | None = None,
) -> list[MaterialAsset]:
    query = _clean_media_query_for_search(query, 90)
    if not query:
        return []
    cache_key = json.dumps({"version": 4, "query": query, "count": count}, ensure_ascii=False, sort_keys=True)
    cache_file = _cache_path(cache_dir, "open_media", cache_key)
    cached = _assets_from_cached_rows(_read_json_cache(cache_file, cache_ttl_seconds))
    if cached is not None:
        return cached[:count]

    assets: list[MaterialAsset] = []
    max_video_candidates = (
        max(0, min(count, int((rate_config or {}).get("wikimedia_video_candidates_per_query", 4))))
        if _should_search_open_video(query)
        else 0
    )
    wikimedia_rows: list[dict] = []
    if max_video_candidates:
        with _shared_rate_limit(
            cache_dir,
            "wikimedia",
            float((rate_config or {}).get("wikimedia_min_interval_seconds", 1.0)),
        ):
            wikimedia_rows = search_wikimedia(f"{query} filetype:video", count=max_video_candidates)
    for row in wikimedia_rows:
        assets.append(
            MaterialAsset(
                kind="open_image" if str(row.get("mime_type", "")).startswith("image/") else "open_video",
                provider=row.get("provider", "wikimedia"),
                source_url=row.get("url", ""),
                title=row.get("title", ""),
                description="Wikimedia Commons 开放许可素材候选",
                purpose="开放许可素材",
                status="candidate",
                license=row.get("license") or None,
                attribution=row.get("attribution") or None,
                mime_type=row.get("mime_type") or None,
                metadata=row.get("metadata", {}),
            )
    )
    # If explicit video search found a Commons video, avoid immediately doing a
    # second Commons request for the same query. Openverse can fill still-image
    # context without increasing Wikimedia 429 risk.
    has_wikimedia_video = any(asset.kind == "open_video" for asset in assets)
    remaining_wikimedia = 0 if has_wikimedia_video else max(0, count - len(assets))
    if remaining_wikimedia:
        with _shared_rate_limit(
            cache_dir,
            "wikimedia",
            float((rate_config or {}).get("wikimedia_min_interval_seconds", 1.0)),
        ):
            wikimedia_rows = search_wikimedia(query, count=remaining_wikimedia)
        for row in wikimedia_rows:
            assets.append(
                MaterialAsset(
                    kind="open_image" if str(row.get("mime_type", "")).startswith("image/") else "open_video",
                    provider=row.get("provider", "wikimedia"),
                    source_url=row.get("url", ""),
                    title=row.get("title", ""),
                    description="Wikimedia Commons 开放许可素材候选",
                    purpose="开放许可素材",
                    status="candidate",
                    license=row.get("license") or None,
                    attribution=row.get("attribution") or None,
                    mime_type=row.get("mime_type") or None,
                    metadata=row.get("metadata", {}),
                )
            )
    remaining = max(0, count - len(assets))
    if remaining:
        with _shared_rate_limit(
            cache_dir,
            "openverse",
            float((rate_config or {}).get("openverse_min_interval_seconds", 1.0)),
        ):
            openverse_rows = search_openverse(query, count=remaining, media_type="images")
        for row in openverse_rows:
            assets.append(
                MaterialAsset(
                    kind="open_image",
                    provider=row.get("provider", "openverse"),
                    source_url=row.get("url", ""),
                    title=row.get("title", ""),
                    description="Openverse 开放许可图片候选",
                    purpose="开放许可素材",
                    status="candidate",
                    license=row.get("license") or None,
                    attribution=row.get("attribution") or None,
                    mime_type=row.get("mime_type") or None,
                    metadata=row.get("metadata", {}),
                )
            )
    filtered = _filter_open_media_assets(query, [a for a in assets if is_real_url(a.source_url)])[:count]
    _write_json_cache(cache_file, [asset.model_dump(mode="json") for asset in filtered])
    return filtered


def _open_media_assets_with_runtime(
    query: str,
    count: int,
    *,
    cache_dir: Path | None = None,
    cache_ttl_seconds: int = 86400,
    rate_config: dict | None = None,
) -> list[MaterialAsset]:
    try:
        return _open_media_assets(
            query,
            count,
            cache_dir=cache_dir,
            cache_ttl_seconds=cache_ttl_seconds,
            rate_config=rate_config,
        )
    except TypeError as exc:
        if "unexpected keyword" not in str(exc):
            raise
        return _open_media_assets(query, count)


def _probe_local_video(path: Path) -> dict:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration,size,bit_rate:stream=index,codec_type,codec_name,width,height,avg_frame_rate",
        "-of",
        "json",
        str(path),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    if proc.returncode != 0:
        return {"ok": False, "error": (proc.stderr or proc.stdout)[-500:]}
    try:
        data = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:
        return {"ok": False, "error": f"invalid ffprobe json: {exc}"}
    streams = data.get("streams") or []
    has_video = any(row.get("codec_type") == "video" for row in streams if isinstance(row, dict))
    return {"ok": has_video, **data}


def _download_video_query_candidate_asset(
    query: str,
    candidate: dict,
    videos_dir: Path,
    *,
    max_mb: int = 120,
    timeout: int = 240,
) -> MaterialAsset:
    """Materialize a prechecked public video candidate for local indexing.

    This is not an open-license guarantee. It is a local-test material path with
    provenance attached so publisher/reviewer can keep rights separate.
    """
    url = str(candidate.get("url") or "").strip()
    title = _clean(candidate.get("title") or query, 160)
    metadata = {
        "query": query,
        "candidate": candidate,
        "candidate_url": url,
        "relevance_score": candidate.get("relevance_score"),
        "rights_note": "public_video_candidate_verify_before_publish",
        "ready_material": True,
    }
    asset = MaterialAsset(
        kind="open_video",
        provider="yt-dlp:query-candidate",
        source_url=url,
        title=title,
        description="yt-dlp 公开视频候选已下载成本地测试素材；发布前需复核授权和引用边界。",
        purpose=f"公开视频候选：{query}",
        status="candidate",
        mime_type="video/mp4",
        metadata=metadata,
    )
    if not is_real_url(url):
        return asset.model_copy(update={"status": "failed", "metadata": {**metadata, "download_error": "empty_url"}})
    if not shutil.which("yt-dlp"):
        return asset.model_copy(update={"status": "failed", "metadata": {**metadata, "download_error": "yt-dlp_not_found"}})

    videos_dir.mkdir(parents=True, exist_ok=True)
    local_path = videos_dir / f"yt_{_sha(url, 16)}.mp4"
    if not local_path.exists() or local_path.stat().st_size < 5000:
        tmp_template = videos_dir / f"yt_{_sha(url, 16)}.%(ext)s"
        cmd = [
            "yt-dlp",
            "-f", "best[height<=720][ext=mp4]/best[height<=720]/best",
            "--merge-output-format", "mp4",
            "--no-playlist",
            "--quiet",
            "--no-warnings",
            "--socket-timeout", "20",
            "--retries", "1",
            "--fragment-retries", "1",
            "--max-filesize", f"{int(max_mb)}M",
            "-o", str(tmp_template),
            url,
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return asset.model_copy(update={"status": "failed", "metadata": {**metadata, "download_error": "timeout"}})
        except Exception as exc:
            return asset.model_copy(update={"status": "failed", "metadata": {**metadata, "download_error": str(exc)}})
        if proc.returncode != 0:
            error = (proc.stderr or proc.stdout or "").strip()[-600:]
            return asset.model_copy(update={"status": "failed", "metadata": {**metadata, "download_error": error}})
        candidates = sorted(videos_dir.glob(f"yt_{_sha(url, 16)}.*"), key=lambda p: p.stat().st_mtime, reverse=True)
        materialized = next((path for path in candidates if path.suffix.lower() in {".mp4", ".webm", ".mkv", ".mov"}), None)
        if materialized is None or not materialized.exists():
            return asset.model_copy(update={"status": "failed", "metadata": {**metadata, "download_error": "missing_output"}})
        if materialized != local_path:
            try:
                materialized.replace(local_path)
            except Exception:
                local_path = materialized
        if local_path.stat().st_size > max_mb * 1024 * 1024:
            return asset.model_copy(
                update={
                    "status": "skipped",
                    "local_path": str(local_path),
                    "metadata": {**metadata, "download_error": f"too_large:{local_path.stat().st_size}", "max_mb": max_mb},
                }
            )

    probe = _probe_local_video(local_path)
    metadata.update({"local_video_probe": probe, "downloaded_bytes": local_path.stat().st_size})
    if not probe.get("ok"):
        return asset.model_copy(update={"status": "failed", "local_path": str(local_path), "metadata": metadata})
    return asset.model_copy(update={"status": "ready", "local_path": str(local_path), "metadata": metadata})


def _materialize_video_query_assets(
    video_query_assets: list[MaterialAsset],
    videos_dir: Path,
    *,
    max_downloads: int,
    max_mb: int = 120,
    timeout: int = 240,
) -> list[MaterialAsset]:
    materialized: list[MaterialAsset] = []
    used_urls: set[str] = set()
    attempts = 0
    max_attempts = max_downloads + 3
    for query_asset in video_query_assets:
        if len(materialized) >= max_downloads:
            break
        metadata = query_asset.metadata or {}
        query = str(metadata.get("query") or query_asset.title or "").strip()
        candidates = metadata.get("candidates") if isinstance(metadata.get("candidates"), list) else []
        for candidate in candidates:
            if len(materialized) >= max_downloads:
                break
            if not isinstance(candidate, dict):
                continue
            url = str(candidate.get("url") or "").strip()
            if not url or url.lower() in used_urls:
                continue
            used_urls.add(url.lower())
            attempts += 1
            if attempts > max_attempts:
                break
            asset = _download_video_query_candidate_asset(
                query,
                candidate,
                videos_dir,
                max_mb=max_mb,
                timeout=timeout,
            )
            if asset.status == "ready":
                materialized.append(asset)
                break
        if attempts > max_attempts:
            break
    return materialized


def _download_open_video_asset(asset: MaterialAsset, videos_dir: Path, *, max_mb: int = 80) -> MaterialAsset:
    if asset.kind not in {"open_video", "stock_video"} or not is_real_url(asset.source_url):
        return asset
    videos_dir.mkdir(parents=True, exist_ok=True)
    suffix = Path(urlparse(asset.source_url).path).suffix.lower() or ".webm"
    local_path = videos_dir / f"{_sha(asset.source_url, 16)}{suffix}"
    metadata = dict(asset.metadata or {})

    if not local_path.exists() or local_path.stat().st_size < 5000:
        tmp_path = local_path.with_suffix(local_path.suffix + ".part")
        written = 0
        limit = max_mb * 1024 * 1024
        try:
            with httpx.stream(
                "GET",
                asset.source_url,
                headers={"User-Agent": UA},
                follow_redirects=True,
                timeout=60,
            ) as response:
                if response.status_code >= 400:
                    return asset.model_copy(
                        update={
                            "status": "failed",
                            "metadata": {**metadata, "download_error": f"HTTP {response.status_code}"},
                        }
                    )
                content_length = response.headers.get("content-length")
                if content_length and int(content_length) > limit:
                    return asset.model_copy(
                        update={
                            "status": "skipped",
                            "metadata": {
                                **metadata,
                                "download_error": f"too_large:{content_length}",
                                "max_mb": max_mb,
                            },
                        }
                    )
                with tmp_path.open("wb") as fh:
                    for chunk in response.iter_bytes(1024 * 512):
                        if not chunk:
                            continue
                        written += len(chunk)
                        if written > limit:
                            raise RuntimeError(f"open_video exceeds {max_mb}MB")
                        fh.write(chunk)
            tmp_path.replace(local_path)
        except Exception as exc:
            try:
                tmp_path.unlink(missing_ok=True)
            except Exception:
                pass
            return asset.model_copy(
                update={
                    "status": "failed",
                    "metadata": {**metadata, "download_error": str(exc)},
                }
            )

    probe = _probe_local_video(local_path)
    metadata.update({"local_video_probe": probe, "downloaded_bytes": local_path.stat().st_size})
    if not probe.get("ok"):
        return asset.model_copy(
            update={
                "status": "failed",
                "local_path": str(local_path),
                "metadata": metadata,
            }
        )

    return asset.model_copy(
        update={
            "status": "ready",
            "local_path": str(local_path),
            "metadata": metadata,
        }
    )


def _stock_video_assets(query: str, count: int) -> list[MaterialAsset]:
    assets: list[MaterialAsset] = []
    try:
        from apis.stock import pexels_search, pixabay_search

        rows = pexels_search(query, count=count, orientation="portrait") or pixabay_search(query, count=count)
    except Exception:
        rows = []
    for row in rows[:count]:
        assets.append(
            MaterialAsset(
                kind="stock_video",
                provider="pexels/pixabay",
                source_url=row.get("url", ""),
                title=str(row.get("id") or query),
                description="Stock B-roll 候选",
                purpose="通用视频素材",
                status="candidate",
                mime_type="video/mp4",
                metadata={k: v for k, v in row.items() if k != "url"},
            )
        )
    return assets


_REFERENCE_PLATFORM_HOSTS = {
    "bilibili": ("bilibili.com", "b23.tv"),
    "douyin": ("douyin.com", "iesdouyin.com", "snssdk.com"),
}


def _reference_platform(url: str) -> str | None:
    host = urlparse(str(url or "")).netloc.lower().removeprefix("www.")
    for platform, hosts in _REFERENCE_PLATFORM_HOSTS.items():
        if any(host == item or host.endswith(f".{item}") for item in hosts):
            return platform
    return None


def _platform_reference_assets(state: PipiState, *, max_items: int = 6) -> list[MaterialAsset]:
    """Keep Bilibili/Douyin as reference or user-authorized inputs.

    They are useful for style research and user-owned materials, but should not
    become default publishable assets without an explicit authorization flag.
    """
    rows: list[dict] = []
    cfg = state.config.get("material_scout", {}).get("authorized_platform_urls", []) or []
    for row in cfg:
        if isinstance(row, str):
            rows.append({"url": row})
        elif isinstance(row, dict):
            rows.append(row)
    if state.selected_topic:
        for item in state.selected_topic.source_items:
            rows.append(
                {
                    "url": item.url,
                    "title": item.title,
                    "purpose": item.summary or "平台参考素材",
                    "user_authorized": bool(item.raw.get("user_authorized")),
                }
            )

    out: list[MaterialAsset] = []
    seen: set[str] = set()
    for row in rows:
        url = str(row.get("url") or "").strip()
        platform = _reference_platform(url)
        if not platform or url.lower() in seen:
            continue
        seen.add(url.lower())
        authorized = bool(row.get("user_authorized") or row.get("authorized") or row.get("owned"))
        out.append(
            MaterialAsset(
                kind="platform_video_reference",
                provider=f"{platform}:{'authorized' if authorized else 'reference'}",
                source_url=url,
                title=_clean(row.get("title") or f"{platform} reference", 120),
                description="用户授权素材入口" if authorized else "平台参考素材，仅用于风格/结构研究，不默认进入发布素材主线。",
                purpose=_clean(row.get("purpose") or "平台参考素材", 120),
                status="candidate",
                metadata={
                    "platform": platform,
                    "user_authorized": authorized,
                    "ready_material": False,
                    "reference_only": not authorized,
                },
            )
        )
        if len(out) >= max_items:
            break
    return out


def _dedupe_assets(assets: list[MaterialAsset]) -> list[MaterialAsset]:
    out: list[MaterialAsset] = []
    seen: set[tuple[str, str, str]] = set()
    for asset in assets:
        key = (asset.kind, asset.source_url.lower(), asset.title.lower())
        if key in seen:
            continue
        seen.add(key)
        out.append(asset)
    return out


def _http_status_from_asset(asset: MaterialAsset) -> int | None:
    metadata = asset.metadata or {}
    value = metadata.get("http_status")
    try:
        if value is not None:
            return int(value)
    except Exception:
        pass
    text = " ".join([asset.description or "", str(metadata.get("error") or "")])
    match = re.search(r"\b(?:HTTP\s*)?(401|403|404|429)\b", text, flags=re.IGNORECASE)
    return int(match.group(1)) if match else None


def _demote_screenshots_for_blocked_articles(assets: list[MaterialAsset]) -> list[MaterialAsset]:
    blocked_urls = {
        asset.source_url.lower()
        for asset in assets
        if asset.kind == "article"
        and asset.status == "failed"
        and asset.source_url
        and _http_status_from_asset(asset) in {401, 403, 404, 429}
    }
    if not blocked_urls:
        return assets
    out: list[MaterialAsset] = []
    for asset in assets:
        if asset.kind == "web_screenshot" and asset.status == "ready" and asset.source_url.lower() in blocked_urls:
            metadata = dict(asset.metadata or {})
            metadata["screenshot_rejected"] = "source_http_blocked"
            metadata["blocked_article_status"] = next(
                (
                    _http_status_from_asset(article)
                    for article in assets
                    if article.kind == "article" and article.source_url.lower() == asset.source_url.lower()
                ),
                None,
            )
            out.append(asset.model_copy(update={"status": "candidate", "local_path": None, "metadata": metadata}))
        else:
            out.append(asset)
    return out


def _sync_research_pack(state: PipiState, assets: list[MaterialAsset]) -> None:
    pack = state.research_pack
    if not pack:
        return

    screenshot_targets = list(pack.screenshot_targets or [])
    seen_urls = {str(t.get("url") or "").lower() for t in screenshot_targets if isinstance(t, dict)}
    for asset in assets:
        if asset.kind not in {"web_screenshot", "open_image"}:
            continue
        if asset.kind == "web_screenshot" and asset.status != "ready":
            continue
        if not is_real_url(asset.source_url) or asset.source_url.lower() in seen_urls:
            continue
        screenshot_targets.append(
            {
                "url": asset.source_url,
                "purpose": asset.purpose or asset.title or "素材截图",
                "title": asset.title,
                "provider": asset.provider,
                "status": asset.status,
                "local_path": asset.local_path,
                "license": asset.license,
            }
        )
        seen_urls.add(asset.source_url.lower())

    clip_queries = list(pack.clip_search_queries or [])
    seen_queries = {str(q.get("query") or q.get("purpose") or "").lower() for q in clip_queries if isinstance(q, dict)}
    for asset in assets:
        if asset.kind != "video_query":
            continue
        if asset.status == "failed":
            continue
        query = str(asset.metadata.get("query") or asset.title).strip()
        if not query or query.lower() in seen_queries:
            continue
        clip_queries.append({"query": query, "purpose": asset.purpose or "公开视频片段"})
        seen_queries.add(query.lower())

    updated = pack.model_copy(
        update={
            "screenshot_targets": screenshot_targets,
            "clip_search_queries": clip_queries,
        }
    )
    state.research_pack = ensure_research_visual_assets(updated, state.selected_topic)


def run(state: PipiState) -> PipiState:
    if not state.selected_topic or not state.research_pack:
        return state

    cfg = state.config.get("material_scout", {})
    if cfg.get("enabled", True) is False:
        return state

    run_dir = state.to_run_dir(Path(state.config.get("data_dir", "./data")))
    materials_dir = run_dir / "materials"
    articles_dir = materials_dir / "articles"
    videos_dir = materials_dir / "videos"

    max_urls = int(cfg.get("max_source_urls", 6))
    max_screenshots = int(cfg.get("max_prefetch_screenshots", 3))
    max_open = int(cfg.get("max_open_media", 6))
    max_video_queries = int(cfg.get("max_video_queries", 5))
    video_precheck = bool(cfg.get("precheck_video_queries", True))
    video_precheck_timeout = int(cfg.get("video_query_timeout_seconds", 20))
    cache_cfg = cfg.get("cache", {}) or {}
    cache_dir = _material_cache_root(state, cache_cfg)
    open_media_ttl = int(cache_cfg.get("open_media_ttl_seconds", 86400))
    video_query_ttl = int(cache_cfg.get("video_query_ttl_seconds", 86400))

    assets: list[MaterialAsset] = []
    targets = _collect_source_targets(state)[:max_urls]

    if cfg.get("platform_reference_inputs", True):
        assets.extend(
            _platform_reference_assets(
                state,
                max_items=int(cfg.get("max_platform_reference_assets", 6)),
            )
        )

    if cfg.get("fetch_articles", True):
        for target in targets:
            assets.append(_fetch_article_asset(target["url"], target["purpose"], articles_dir))

    if cfg.get("prefetch_screenshots", True):
        for target in targets[:max_screenshots]:
            assets.append(_warm_screenshot_asset(target["url"], target["purpose"], state))
    else:
        for target in targets:
            assets.append(
                MaterialAsset(
                    kind="web_screenshot",
                    provider="source_url",
                    source_url=target["url"],
                    title=target.get("title") or _host(target["url"]),
                    description=target["purpose"],
                    purpose=target["purpose"],
                    status="candidate",
                    metadata={"host": _host(target["url"])},
                )
            )

    if cfg.get("source_video_discovery", False):
        source_video_assets = _source_video_assets(
            state,
            targets,
            videos_dir,
            max_videos=int(cfg.get("max_source_videos", 4)),
            max_pages=int(cfg.get("max_source_video_pages", 4)),
            download=bool(cfg.get("download_source_videos", True)),
            max_mb=int(cfg.get("max_source_video_mb", cfg.get("max_open_video_mb", 80))),
            cache_dir=cache_dir,
            cache_ttl_seconds=open_media_ttl,
            rate_config=cache_cfg,
        )
        assets.extend(source_video_assets)

    if cfg.get("open_media", True):
        open_assets: list[MaterialAsset] = []
        max_open_queries = int(cfg.get("max_open_media_queries", 8))
        media_rows = _media_query_rows(state)
        max_video_search_queries = max(0, int(cache_cfg.get("wikimedia_video_search_queries", 3)))
        for query_idx, row in enumerate(media_rows[:max_open_queries]):
            if len(open_assets) >= max_open:
                break
            media_query = row["query"]
            query_rate_config = dict(cache_cfg)
            if query_idx >= max_video_search_queries:
                query_rate_config["wikimedia_video_candidates_per_query"] = 0
            found = _open_media_assets_with_runtime(
                media_query,
                max_open - len(open_assets),
                cache_dir=cache_dir,
                cache_ttl_seconds=open_media_ttl,
                rate_config=query_rate_config,
            )
            for asset in found:
                metadata = dict(asset.metadata or {})
                metadata.update(
                    {
                        "media_query": media_query,
                        "query_specificity": row["specificity"],
                        "query_source": row["source"],
                    }
                )
                open_assets.append(
                    asset.model_copy(
                        update={
                            "purpose": row["purpose"],
                            "metadata": metadata,
                        }
                    )
                )
        if cfg.get("fallback_open_video", True) and not any(asset.kind == "open_video" for asset in open_assets):
            fallback_rate_config = dict(cache_cfg)
            fallback_rate_config["wikimedia_video_candidates_per_query"] = max(
                1,
                int(cache_cfg.get("wikimedia_video_candidates_per_query", 4)),
            )
            for fallback_query in _media_queries(state)[:2]:
                if not _should_search_open_video(fallback_query):
                    continue
                found = _open_media_assets_with_runtime(
                    fallback_query,
                    max(2, min(4, max_open)),
                    cache_dir=cache_dir,
                    cache_ttl_seconds=open_media_ttl,
                    rate_config=fallback_rate_config,
                )
                videos = [asset for asset in found if asset.kind == "open_video"]
                for asset in videos:
                    metadata = dict(asset.metadata or {})
                    metadata.update(
                        {
                            "media_query": fallback_query,
                            "query_specificity": _query_specificity(fallback_query),
                            "query_source": "topic.semantic.fallback_open_video",
                        }
                    )
                    open_assets.append(
                        asset.model_copy(
                            update={
                                "purpose": "通用开放许可视频补充",
                                "metadata": metadata,
                            }
                        )
                    )
                if any(asset.kind == "open_video" for asset in open_assets):
                    break
        open_assets = _dedupe_assets(open_assets)
        open_assets.sort(key=lambda asset: (0 if asset.kind == "open_video" else 1, -float((asset.metadata or {}).get("open_media_relevance_score") or 0.0)))
        open_assets = open_assets[:max_open]
        if cfg.get("download_open_videos", True):
            max_downloads = int(cfg.get("max_open_video_downloads", 2))
            downloaded = 0
            materialized: list[MaterialAsset] = []
            for asset in open_assets:
                if asset.kind == "open_video" and downloaded < max_downloads:
                    materialized.append(
                        _download_open_video_asset(
                            asset,
                            videos_dir,
                            max_mb=int(cfg.get("max_open_video_mb", 80)),
                        )
                    )
                    downloaded += 1
                else:
                    materialized.append(asset)
            open_assets = materialized
        assets.extend(open_assets)
    if cfg.get("stock_video_search", True):
        query = _topic_query(state)
        stock_assets = _stock_video_assets(query, int(cfg.get("max_stock_videos", 3)))
        if cfg.get("download_stock_videos", True):
            stock_downloaded = 0
            materialized_stock: list[MaterialAsset] = []
            for asset in stock_assets:
                if stock_downloaded < int(cfg.get("max_stock_video_downloads", cfg.get("max_stock_videos", 3))):
                    materialized_stock.append(
                        _download_open_video_asset(
                            asset,
                            videos_dir,
                            max_mb=int(cfg.get("max_stock_video_mb", cfg.get("max_open_video_mb", 80))),
                        )
                    )
                    stock_downloaded += 1
                else:
                    materialized_stock.append(asset)
            stock_assets = materialized_stock
        assets.extend(stock_assets)
    youtube_cfg = cfg.get("youtube_data_api", {}) or {}
    youtube_query_assets: list[MaterialAsset] = []
    if youtube_cfg.get("enabled", True):
        youtube_query_assets = _youtube_cc_video_queries(
            state,
            int(youtube_cfg.get("max_queries", max(1, min(3, max_video_queries)))),
            max_results=int(youtube_cfg.get("max_results", 3)),
            timeout=int(youtube_cfg.get("timeout_seconds", video_precheck_timeout)),
            cache_dir=cache_dir,
            cache_ttl_seconds=video_query_ttl,
            rate_config=cache_cfg,
        )
        assets.extend(youtube_query_assets)
    video_query_assets = _video_queries(
        state,
        max_video_queries,
        precheck=video_precheck,
        timeout=video_precheck_timeout,
        cache_dir=cache_dir,
        cache_ttl_seconds=video_query_ttl,
        rate_config=cache_cfg,
    )
    assets.extend(video_query_assets)
    if cfg.get("download_video_query_candidates", True) and video_precheck:
        assets.extend(
            _materialize_video_query_assets(
                [*youtube_query_assets, *video_query_assets],
                videos_dir,
                max_downloads=int(cfg.get("max_video_query_downloads", 2)),
                max_mb=int(cfg.get("max_video_query_mb", cfg.get("max_open_video_mb", 120))),
                timeout=int(cfg.get("video_query_download_timeout_seconds", 240)),
            )
        )

    assets = _dedupe_assets(_demote_screenshots_for_blocked_articles(assets))
    assets, router_report = route_material_assets(assets, cfg.get("source_router", {}) or {})
    pack = MaterialPack(
        topic_id=state.selected_topic.topic_id,
        assets=assets,
        notes=[
            "article 使用 trafilatura（若已安装）或内置 HTML parser 提取正文",
            "source_page open_video 来自来源页 media_urls/HTML 视频直链，优先保留 source_page 追踪并发布前复核授权",
            "open_image/open_video 来自 Wikimedia/Openverse 公共检索，需在使用时保留署名和许可",
            "YouTube Data API 只筛 Creative Commons / embeddable / HD / short 候选，下载仍由 yt-dlp 本地验证",
            "Pexels/Pixabay stock_video 需要配置 API key；路由器会标注 stock 和 publish_status",
            "B站/抖音仅作为 reference_only 或 user_authorized 入口，不默认进入发布素材主线",
            "yt-dlp:query-candidate open_video 是本地测试素材，发布前需复核授权和引用边界",
            "open_video 会小批量下载并用 ffprobe 验证；video_query 默认只生成查询，不直接下载，避免版权和耗时失控",
            f"material_source_router: {router_report}",
        ],
    )
    state.material_pack = pack
    _sync_research_pack(state, assets)

    materials_dir.mkdir(parents=True, exist_ok=True)
    (materials_dir / "material_pack.json").write_text(
        pack.model_dump_json(indent=2),
        encoding="utf-8",
    )

    counts: dict[str, int] = {}
    ready = 0
    for asset in assets:
        counts[asset.kind] = counts.get(asset.kind, 0) + 1
        ready += int(asset.status == "ready")
    state.add_decision(
        agent="material_scout",
        decision_type="material_pack",
        chosen={
            "assets": len(assets),
            "ready": ready,
            "by_kind": counts,
            "screenshot_targets": len(state.research_pack.screenshot_targets if state.research_pack else []),
            "clip_search_queries": len(state.research_pack.clip_search_queries if state.research_pack else []),
            "source_router": router_report,
        },
        rationale="把研究包中的来源建议转成可追踪素材包，并补充开放许可素材/视频查询。",
        confidence=0.75 if assets else 0.35,
    )
    return state
