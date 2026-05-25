"""Deterministic guards for common production regressions.

These helpers sit after creative/LLM steps. They do not try to be brilliant;
they make sure the pipeline keeps basic production promises when a model,
benchmark fixture, or hand-authored script forgets them.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from typing import Iterable
from urllib.parse import urlparse

from core.english_spacing import ENGLISH_SPACING_HINTS, repair_english_spacing
from core.state import (
    CommentPrediction,
    HookEdit,
    PipiState,
    ResearchPack,
    Script,
    Shot,
    SourceItem,
    Speaker,
    Storyboard,
    Topic,
)
from core.visual_spec import compact_text, dump_visual_spec, parse_visual_spec, sanitize_public_text


VALID_VISUAL_ENGINES = {
    "code_video",
    "ai_gen",
    "comfy_image",
    "broll",
    "clip_search",
    "screen_capture",
    "reaction",
    "freeze_frame",
    "image_motion",
    "screenshot",
    "animation",
    "html_anim",
    "motion_spec",
    "vibe_motion",
    "blank",
}


def is_real_url(url: str | None) -> bool:
    if not url:
        return False
    parsed = urlparse(url.strip())
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def clean_source_items(items: Iterable[SourceItem]) -> list[SourceItem]:
    """Drop duplicate sources and make empty URL/summary non-fatal."""
    cleaned: list[SourceItem] = []
    seen: set[str] = set()

    for item in items:
        title = (item.title or item.summary or item.source or "Untitled source").strip()
        summary = (item.summary or item.full_text or "").strip()
        metrics = dict(item.metrics or {})
        raw = dict(item.raw or {})
        url = (item.url or "").strip()

        raw_url = str(raw.get("url") or raw.get("link") or raw.get("comments_url") or "").strip()
        if not is_real_url(url) and is_real_url(raw_url):
            url = raw_url

        if not is_real_url(url):
            digest = hashlib.sha1(f"{item.source}::{title}".encode("utf-8")).hexdigest()[:12]
            url = f"about:pipi-source/{digest}"
            metrics["missing_url_fallback"] = True

        if not summary:
            summary = title
            metrics["summary_fallback"] = True

        dedup_key = url.lower() if is_real_url(url) else re.sub(r"\s+", " ", title.lower())
        if dedup_key in seen:
            continue
        seen.add(dedup_key)

        cleaned.append(
            item.model_copy(
                update={
                    "title": title,
                    "summary": summary,
                    "url": url,
                    "metrics": metrics,
                    "raw": raw,
                }
            )
        )

    return cleaned


def _dicts_with_url(rows: Iterable) -> list[dict]:
    out: list[dict] = []
    for row in rows:
        if isinstance(row, dict) and is_real_url(str(row.get("url") or "")):
            out.append(row)
    return out


def _parse_number(value) -> tuple[float | None, str]:
    text = str(value or "").strip()
    if not text:
        return None, ""
    number_match = re.search(r"-?\d+(?:\.\d+)?", text.replace(",", ""))
    if not number_match:
        return None, ""
    number = float(number_match.group(0))

    lower = text.lower()
    if "%" in text or "％" in text:
        return number, "%"
    if "b" in lower:
        return number, "B"
    if "m" in lower:
        return number, "M"
    for unit in ("亿美元", "亿美金", "亿", "万美元", "万"):
        if unit in text:
            return number, unit
    return number, ""


def ensure_research_visual_assets(pack: ResearchPack, topic: Topic | None) -> ResearchPack:
    """Guarantee screenshot_targets and animation_data when sources/numbers exist."""
    screenshot_targets = list(pack.screenshot_targets or [])
    seen_urls = {str(t.get("url")) for t in screenshot_targets if isinstance(t, dict)}

    def add_target(url: str, purpose: str) -> None:
        if is_real_url(url) and url not in seen_urls:
            screenshot_targets.append({"url": url, "purpose": purpose[:80]})
            seen_urls.add(url)

    for row in _dicts_with_url(pack.facts):
        add_target(str(row.get("url")), str(row.get("text") or row.get("title") or "事实截图"))
    for row in _dicts_with_url(pack.quotes):
        add_target(str(row.get("url")), str(row.get("text") or row.get("who") or "原话截图"))
    for row in _dicts_with_url(pack.related_drama):
        add_target(str(row.get("url")), str(row.get("text") or "背景截图"))
    if topic:
        for item in topic.source_items:
            add_target(item.url, item.title)

    animation_data = list(pack.animation_data or [])
    if not animation_data and pack.numbers:
        numeric_items: list[tuple[str, float, str]] = []
        for row in pack.numbers:
            if not isinstance(row, dict):
                continue
            label = str(row.get("label") or row.get("name") or row.get("title") or "数据")
            number, unit = _parse_number(row.get("value") or row.get("target"))
            if number is None:
                continue
            numeric_items.append((label[:18], number, str(row.get("unit") or unit)))

        for label, number, unit in numeric_items[:3]:
            animation_data.append(
                {"chart": "counter", "target": number, "label": label, "unit": unit}
            )

        if len(numeric_items) >= 2:
            shared_unit = numeric_items[0][2] if all(n[2] == numeric_items[0][2] for n in numeric_items[:4]) else ""
            animation_data.append(
                {
                    "chart": "bar",
                    "title": "关键数字对比",
                    "unit": shared_unit,
                    "data": {label: number for label, number, _ in numeric_items[:4]},
                },
            )

    return pack.model_copy(
        update={
            "screenshot_targets": screenshot_targets,
            "animation_data": animation_data,
        }
    )


def _strip_speaker_markup(text: str) -> str:
    text = re.sub(r"[（(]\s*[^:：()（）]{1,10}\s*[:：]\s*([^()（）]+?)\s*[)）]", r"\1", text)
    return re.sub(r"\s+", "", text)


_WEAK_HOOK_FRAGMENTS = {
    "真正吓人的不是",
    "真正可怕的不是",
    "真正重点不是",
    "真正的重点不是",
    "重点不是",
    "信息补充",
    "最后记住",
    "先看真实来源",
    "先看一个真实来源",
    "表面看那天是",
    "表面看是",
    "今天看一个信号",
    "今天有个反常信号",
    "三条AI新闻一个信号",
    "今天AI真正变的是落地",
    "今天AI不是在凑热闹",
}


def _remove_daily_digest_prefix(text: str) -> str:
    cleaned = re.sub(
        r"^(?:\d{1,2}[./-]\d{1,2}|\d{1,2}月\d{1,2}日|5\.?\d{1,2}日?)"
        r"(?:的)?(?:AI|A I)?(?:大事|新闻|圈|资讯|日报)?[:：，,、\s]*",
        "",
        text,
        flags=re.I,
    )
    cleaned = re.sub(r"^(?:今天|昨天)?(?:AI|A I)?(?:大事|新闻|资讯|日报)[:：，,、\s]*", "", cleaned, flags=re.I)
    cleaned = re.sub(r"^(?:今天|昨天)?(?:AI|A I)?圈[:：，,、\s]+", "", cleaned, flags=re.I)
    return cleaned.strip(" ，。！？!?:：")


def _is_weak_hook_fragment(text: str) -> bool:
    compact = _remove_daily_digest_prefix(text).strip(" ，。！？!?:：")
    normalized = re.sub(r"[\s，。！？!?;；:：、]+", "", compact)
    if not compact:
        return True
    if compact in _WEAK_HOOK_FRAGMENTS or normalized in _WEAK_HOOK_FRAGMENTS:
        return True
    if compact.endswith(("不是", "而是", "真正是", "重点是")):
        return True
    if re.fullmatch(r"(?:AI|A I)?(?:大事|新闻|资讯|日报|信息补充|最后记住)", compact, flags=re.I):
        return True
    return False


def _first_stake_number(text: str) -> str:
    match = re.search(
        r"(?:[$￥]\s*)?\d+(?:\.\d+)?\s*(?:亿美元|亿美金|万美元|万美金|美元|美金|亿|万|%|％|倍|x|X|M|B|m|b)",
        text,
    )
    return re.sub(r"\s+", "", match.group(0)) if match else ""


def _hook_within(text: str, *, max_chars: int) -> str | None:
    candidate = text.strip(" ，。！？!?:：")
    if not candidate:
        return None
    candidate = candidate if candidate.endswith(("！", "？", "!", "?")) else f"{candidate}！"
    return candidate if len(candidate.strip("！!?？。 ")) <= max_chars + 2 else None


def _strong_hook_from_signal(text: str, *, max_chars: int = 18) -> str | None:
    compact = _remove_daily_digest_prefix(text)
    lower = compact.lower()
    if not compact or _is_weak_hook_fragment(compact):
        return "别被标题骗了！"

    stake_number = _first_stake_number(compact)
    sdk_story = (
        "sdk" in lower
        or "开发者入口" in compact
        or "开发者工具" in compact
        or "stainless" in lower
        or "api入口" in lower
    )
    if sdk_story:
        if stake_number:
            return _hook_within(f"{stake_number}抢SDK入口", max_chars=max_chars) or "别看模型，抢SDK入口！"
        if "开发者入口" in compact or "开发者工具" in compact:
            return "AI开始抢开发者入口！"
        return "别看模型，抢SDK入口！"

    if ("客户" in compact or "customer" in lower or "企业" in compact) and (
        "openai" in lower or "anthropic" in lower or "claude" in lower
    ):
        if "openai" in lower and ("anthropic" in lower or "claude" in lower):
            return "OpenAI客户被抢了？"
        return "企业客户开始换队了？"

    if ("营收" in compact or "收入" in compact or "财报" in compact or "arr" in lower) and (
        "AI" in compact or "ai" in lower
    ):
        return "AI收入进财报了！"

    if ("热榜" in compact or "仓库" in compact or "github" in lower or "stars" in lower) and (
        "入口" in compact or "codex" in lower or "transformers" in lower
    ):
        return "别看热榜，看入口！"

    if ("一边" in compact and ("增长" in compact or "暴涨" in compact or "10x" in lower or "10倍" in compact)
            and ("裁员" in compact or "承压" in compact or "痛苦" in compact)):
        return "AI一边暴涨一边裁员？"
    if ("增长" in compact or "10倍" in compact or "10x" in lower) and ("裁员" in compact or "承压" in compact):
        return "AI公司一边涨一边裁？"
    if "基础设施" in compact:
        if "模型" in compact or "别只盯" in compact or "不是" in compact:
            return "别盯模型，盯基础设施！"
        return "AI开始抢基础设施了！"
    if "可靠性" in compact or "信任" in compact:
        return "AI真正难的是信任！"
    if "排行榜" in compact and any(word in compact for word in ("塌", "假", "可信", "质疑", "误导")):
        return "AI排行榜可能要塌了！"
    if "视频" in compact and any(word in compact.lower() for word in ("bug", "闪烁", "抖", "卡")):
        return "视频AI卡在基础设施！"
    if "入场券" in compact:
        return "AI抢现实入场券了！"
    if "不是" in compact and "而是" in compact:
        tail = compact.split("而是", 1)[1].strip(" ，。！？!?:：")
        tail = re.sub(r"^(?:AI|模型)?(?:开始|正在)?", "", tail)
        if tail:
            candidate = f"{tail[:max_chars - 4]}才是真信号"
            return candidate.rstrip("，。") + "！"
    if compact.startswith(("别只看", "别只盯", "别只问")) and len(compact) <= max_chars:
        return compact if compact.endswith(("！", "？", "!", "?")) else f"{compact}！"
    return None


def shorten_hook_text(text: str, *, max_chars: int = 18) -> str:
    """Make a 3-second hook short enough to actually land."""
    original = str(text or "")
    cleaned = _strip_speaker_markup(text or "").strip()
    cleaned = cleaned.replace("昨天AI圈最重要的信号", "昨天AI最重要信号")
    cleaned = cleaned.replace("今天这条AI新闻", "这条AI新闻")
    cleaned = cleaned.replace("真正的重点其实是", "重点是")
    cleaned = cleaned.replace("表面看是", "")
    cleaned = cleaned.strip(" ，。！？!?:：")
    if not cleaned:
        return "这事不对劲！"

    lower = cleaned.lower()
    has_cjk = bool(re.search(r"[\u4e00-\u9fff]", cleaned))
    if not has_cjk and re.search(r"[a-z]", lower):
        raw_clauses = [c.strip() for c in re.split(r"[,，.;；:：!?！？]+", original) if c.strip()]
        clause = raw_clauses[0] if raw_clauses else original
        words = re.findall(r"[A-Za-z0-9][A-Za-z0-9+._-]*", clause)
        if len(words) < 3:
            words = re.findall(r"[A-Za-z0-9][A-Za-z0-9+._-]*", original)
        if words:
            chosen = words[:6]
            while len(chosen) > 3 and chosen[-1].lower() in {"a", "an", "the", "at", "of", "for", "to", "in", "on", "with", "and", "or"}:
                chosen = chosen[:-1]
            candidate = " ".join(chosen).strip()
            return candidate if candidate.endswith(("!", "?")) else f"{candidate}!"

    signal_hook = _strong_hook_from_signal(cleaned, max_chars=max_chars)
    if signal_hook and len(signal_hook.strip("！!?？。 ")) <= max_chars + 2:
        return signal_hook

    if not has_cjk and re.search(r"[a-z]", lower):
        if any(k in lower for k in ("account", "domain", "deploy", "cloudflare")):
            return "AI开始自己办事了！"
        if any(k in lower for k in ("financial", "insurance", "bank", "finance")):
            return "金融AI开始落地了！"
        if any(k in lower for k in ("voice", "audio", "accent", "tts")):
            return "声音AI开始上岗了！"
        if any(k in lower for k in ("chrome", "browser", "device")):
            return "浏览器也塞进AI了？"
        if any(k in lower for k in ("agent", "agents")):
            return "AI代理开始干活了！"
        return "这条AI新闻不简单！"

    cleaned = _remove_daily_digest_prefix(cleaned) or cleaned
    clauses = [c.strip(" ，。！？!?:：") for c in re.split(r"[，。！？!?；;、—-]+", cleaned)]
    clauses = [c for c in clauses if c]
    if len(cleaned) > 14:
        for clause in clauses:
            if _is_weak_hook_fragment(clause):
                continue
            if 4 <= len(clause) <= max_chars:
                return clause if clause.endswith(("！", "？", "!", "?")) else f"{clause}！"

    if len(cleaned) <= max_chars and not _is_weak_hook_fragment(cleaned):
        return cleaned if cleaned.endswith(("！", "？", "!", "?")) else f"{cleaned}！"

    for clause in clauses:
        if _is_weak_hook_fragment(clause):
            continue
        if 4 <= len(clause) <= max_chars:
            return clause if clause.endswith(("！", "？", "!", "?")) else f"{clause}！"

    if "入场券" in cleaned:
        return "AI抢现实入场券了！"
    if "不是" in cleaned and "而是" in cleaned:
        tail = cleaned.split("而是", 1)[1][: max_chars - 2]
        return f"不是模型，是{tail}".rstrip("，。") + "！"
    return cleaned[: max_chars - 1].rstrip("，。") + "！"


def _speech_duration(text: str) -> float:
    cleaned = _strip_speaker_markup(text)
    return max(1.4, min(30.0, len(cleaned) / 6.0 + 0.6))


def _trim_to_chars(text: str, max_chars: int) -> str:
    cleaned = _strip_speaker_markup(text).strip()
    if len(cleaned) <= max_chars:
        return cleaned

    max_chars = max(12, max_chars)
    head = cleaned[:max_chars].rstrip("，、；：: ")
    cut_at = -1
    for mark in "。！？!?；;，,":
        cut_at = max(cut_at, head.rfind(mark))
    if cut_at >= int(max_chars * 0.55):
        head = head[: cut_at + 1]
    else:
        safe_at = max(
            head.rfind(" "),
            head.rfind("、"),
            head.rfind("，"),
            head.rfind("；"),
            head.rfind("："),
        )
        if safe_at >= int(max_chars * 0.65):
            head = head[:safe_at]
        else:
            # Avoid cutting inside product/source names such as Anthropic,
            # Compute War, DeepSeek V4. A slightly longer sentence is better
            # than speaking a broken token on screen.
            ascii_tail = re.search(r"[A-Za-z][A-Za-z0-9.+-]{2,}$", head)
            if ascii_tail and ascii_tail.start() >= int(max_chars * 0.55):
                head = head[:ascii_tail.start()].rstrip(" ，、；：: ")
    if head and not head.endswith(("。", "！", "？", "!", "?")):
        head += "。"
    return head


RUN_TOGETHER_ENGLISH_HINTS = ENGLISH_SPACING_HINTS

TRUNCATED_TAIL_REPAIRS = {
    "关键背": "关键背景",
    "钱、人、算力、企": "钱、人、算力、企业客户",
    "谁聪": "谁聪明",
    "出事以后": "出事以后谁负责",
    "它出错以后": "它出错以后谁负责",
    "不是谁更会聊": "不是谁更会聊，而是谁能进真实业务流",
    "以前你调模型": "以前你调模型，现在你调的是一整套执行流程",
    "以前AI像副驾驶": "以前AI像副驾驶，现在更像审稿人",
    "Claude好": "Claude好不好用",
    "搅动牌": "搅动牌桌",
    "Anthr": "Anthropic",
    "Comput": "Compute War",
    "ComputeWa": "Compute War",
    "scheduledbatchj": "scheduled batch job",
}


def _repair_run_together_english_public(text: str) -> str:
    return repair_english_spacing(text)


def _normalize_public_copy_spaces(text: str) -> str:
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", text)
    text = re.sub(r"\s+([，。！？、：；,.!?;:])", r"\1", text)
    text = re.sub(r"([，。！？、：；])\s+", r"\1", text)
    text = re.sub(r"([（(《【])\s+", r"\1", text)
    text = re.sub(r"\s+([）)》】])", r"\1", text)
    return text.strip()


def repair_truncated_script_text(text: str) -> str:
    """Repair common half-token copy before it reaches TTS/subtitles."""
    cleaned = str(text or "")
    for old, new in TRUNCATED_TAIL_REPAIRS.items():
        cleaned = re.sub(rf"{re.escape(old)}(?=$|[，。！？、：；,.!?;:\s])", new, cleaned)
    cleaned = _repair_run_together_english_public(cleaned)
    cleaned = re.sub(r"(?<![A-Za-z])(GPT)(\d)", r"\1 \2", cleaned)
    cleaned = re.sub(r"(?<![A-Za-z])(DeepSeek)(V?\d)", r"\1 \2", cleaned)
    cleaned = re.sub(r"(?<![A-Za-z])(Claude)(Opus|Sonnet|Haiku)(?=\d|\b)", r"\1 \2", cleaned)
    cleaned = re.sub(r"(?<![A-Za-z])(Claude\s+(?:Opus|Sonnet|Haiku))(\d)", r"\1 \2", cleaned)
    cleaned = _normalize_public_copy_spaces(cleaned)

    # If a segment still ends with an unknown ASCII prefix, drop only that
    # prefix instead of letting "Anthr" or "Comput" be read aloud.
    ascii_tail = re.search(r"([A-Za-z][A-Za-z0-9.+-]{2,})$", cleaned)
    if ascii_tail:
        tail = ascii_tail.group(1)
        known_complete = {
            "AI", "GPT", "V4", "Claude", "DeepSeek", "Anthropic", "OpenAI",
            "Meta", "Agent", "VentureBeat", "INSANE", "Phone", "Code",
            "War", "Compute", "Arrives", "Drops", "rollback",
            "question", "monitoring", "model", "Labs", "care", "because",
            "agents", "answer", "click", "code", "plan", "version",
            "scheming", "aligned", "surface", "failure", "mode", "specific",
            "one", "means", "missing",
        }
        if tail not in known_complete and any(h.lower().startswith(tail.lower()) for h in RUN_TOGETHER_ENGLISH_HINTS):
            cleaned = cleaned[:ascii_tail.start()].rstrip(" ，、；：: ")
    return cleaned


def looks_truncated_script_text(text: str) -> bool:
    cleaned = _normalize_public_copy_spaces(str(text or "")).strip(" ，。！？!?:：;；、")
    if not cleaned:
        return False
    if any(cleaned.endswith(tail) for tail in TRUNCATED_TAIL_REPAIRS):
        return True
    ascii_tail = re.search(r"([A-Za-z][A-Za-z0-9.+-]{2,})$", cleaned)
    if ascii_tail:
        tail = ascii_tail.group(1)
        if any(h.lower().startswith(tail.lower()) and h.lower() != tail.lower() for h in RUN_TOGETHER_ENGLISH_HINTS):
            return True
    return False


def clean_script_text(text: str) -> str:
    """Clean punctuation artifacts created by LLM edits or length fitting."""
    cleaned = sanitize_public_text(text)
    english_only = bool(re.search(r"[A-Za-z]", cleaned)) and not bool(re.search(r"[\u4e00-\u9fff]", cleaned))
    for bad in ("反正某个版本", "——等等，我记得是GPT-5.1？", "等等，我记得是GPT-5.1？"):
        cleaned = cleaned.replace(bad, "")
    if english_only:
        cleaned = (
            cleaned.replace("，", ",")
            .replace("。", ".")
            .replace("？", "?")
            .replace("！", "!")
            .replace("；", ";")
            .replace("：", ":")
        )
    else:
        cleaned = (
            cleaned.replace(",", "，")
            .replace("?", "？")
            .replace("!", "！")
            .replace(";", "；")
            .replace(":", "：")
        )
    cleaned = re.sub(r"[，,]\s*([。！？!?])", r"\1", cleaned)
    cleaned = re.sub(r"([。！？!?]){2,}", r"\1", cleaned)
    cleaned = re.sub(r"(?i)api\s*ke\b", "API key", cleaned)
    cleaned = re.sub(r"(?i)api\s*key\b", "API key", cleaned)
    cleaned = cleaned.replace("免费API key", "免费 API key")
    cleaned = repair_truncated_script_text(cleaned)
    if english_only:
        cleaned = (
            cleaned.replace("，", ",")
            .replace("。", ".")
            .replace("？", "?")
            .replace("！", "!")
            .replace("；", ";")
            .replace("：", ":")
        )
    cleaned = _normalize_public_copy_spaces(cleaned).strip(" ，。；;")
    if not cleaned:
        return cleaned
    for fragment in ("但财报上", "模型再牛", "模型再强", "记住一句话：模型再强"):
        if cleaned.endswith(fragment):
            cleaned = cleaned[: -len(fragment)].rstrip(" ，。；;")
    if cleaned.endswith("。"):
        body = cleaned[:-1]
        previous, sep, tail = body.rpartition("。")
        if sep and 1 <= len(tail) <= 10 and any(marker in tail for marker in ("但", "不过", "可是", "记住一句话", "模型再")):
            cleaned = previous.rstrip(" ，。；;")
    return cleaned


def _is_deleted_segment_text(text: str) -> bool:
    """Detect editor control marks that must never become narration."""
    cleaned = sanitize_public_text(str(text or ""))
    cleaned = re.sub(r"\s+", "", cleaned).strip("，。！？!?:：;；、\"'“”‘’")
    if not cleaned:
        return False
    bare = cleaned.strip("()（）[]【】")
    lower = bare.lower()
    if lower in {"删除", "删掉", "移除", "remove", "deleted", "drop", "omit"}:
        return True
    if len(bare) <= 8 and re.fullmatch(r"(?:删除|删掉|移除)(?:此段|这段|本段|镜头|段落)?", bare):
        return True
    if len(lower) <= 12 and re.fullmatch(r"(?:remove|deleted|drop|omit)(?:this|segment|shot)?", lower):
        return True
    return False


def _drop_deleted_script_segments(script: Script) -> Script:
    if not script.segments:
        return script
    kept = [seg for seg in script.segments if not _is_deleted_segment_text(seg.text)]
    if not kept or len(kept) == len(script.segments):
        return script
    for idx, seg in enumerate(kept, start=1):
        seg.order = idx
    script.segments = kept
    return script


def _segment_dedupe_key(text: str) -> str:
    cleaned = re.sub(r"[^\w\u4e00-\u9fff]+", "", clean_script_text(text).lower())
    return cleaned[:18]


def _dedupe_script_segments(script: Script) -> Script:
    seen: set[str] = set()
    out: list[Segment] = []
    for seg in script.segments:
        key = _segment_dedupe_key(seg.text)
        if key and key in seen and (seg.purpose or "").lower() in {"opinion", "utility", "outro", "counter"}:
            continue
        if key:
            seen.add(key)
        out.append(seg)
    if len(out) != len(script.segments):
        for idx, seg in enumerate(out, start=1):
            seg.order = idx
        script.segments = out
    return script


def _fit_script_to_target(script: Script, target_length_seconds: float | None) -> Script:
    if not target_length_seconds or target_length_seconds <= 0 or not script.segments:
        return script

    total = sum(_speech_duration(s.text) for s in script.segments)
    if total <= target_length_seconds * 1.05:
        return script

    scale = max(0.45, min(0.95, target_length_seconds / total))
    for idx, seg in enumerate(script.segments):
        if idx == 0:
            continue
        budget = max(2.4, _speech_duration(seg.text) * scale)
        max_chars = int(max(16, budget * 6.0))
        seg.text = clean_script_text(_trim_to_chars(seg.text, max_chars))
        seg.estimated_duration = _speech_duration(seg.text)
    return script


def ensure_duo_speakers(script: Script, dialogue_mode: str) -> Script:
    if dialogue_mode != "duo":
        return script

    script.dialogue_mode = "duo"
    if not script.segments:
        return script

    def preferred_speaker(idx: int, purpose: str) -> Speaker:
        purpose = (purpose or "").lower()
        if purpose in {"hook", "punchline", "counter", "cta", "outro"}:
            return Speaker.XIAO_PI
        if purpose in {"setup", "evidence", "analysis", "opinion", "utility", "reveal"}:
            return Speaker.OLD_P
        return Speaker.XIAO_PI if idx % 2 == 0 else Speaker.OLD_P

    for idx, seg in enumerate(script.segments):
        if seg.speaker == Speaker.NARRATOR:
            seg.speaker = preferred_speaker(idx, seg.purpose)

    non_narrator = {s.speaker for s in script.segments if s.speaker != Speaker.NARRATOR}
    if len(script.segments) > 1 and len(non_narrator) < 2:
        for idx, seg in enumerate(script.segments):
            seg.speaker = Speaker.XIAO_PI if idx % 2 == 0 else Speaker.OLD_P
        non_narrator = {s.speaker for s in script.segments if s.speaker != Speaker.NARRATOR}

    # Avoid a "two-person" script where one role speaks for a whole block.
    run_speaker: Speaker | None = None
    run_len = 0
    for seg in script.segments:
        if seg.speaker == run_speaker:
            run_len += 1
        else:
            run_speaker = seg.speaker
            run_len = 1
        if run_len > 2 and seg.speaker in {Speaker.OLD_P, Speaker.XIAO_PI}:
            seg.speaker = Speaker.OLD_P if seg.speaker == Speaker.XIAO_PI else Speaker.XIAO_PI
            run_speaker = seg.speaker
            run_len = 1
    return script


def enforce_script_guards(
    script: Script,
    dialogue_mode: str,
    target_length_seconds: float | None = None,
) -> Script:
    hook_source = script.hook or (script.segments[0].text if script.segments else "")
    short_hook = shorten_hook_text(hook_source)
    script.hook = short_hook

    if script.segments:
        first = script.segments[0]
        if first.purpose == "hook" or len(first.text) > 32:
            first.text = short_hook
            first.estimated_duration = min(3.0, _speech_duration(short_hook))
            if first.visual_style == "code_video":
                first.visual_style = "image_motion"
            first.caption_style = "fullscreen"
            first.intensity = max(first.intensity, 0.9)
            first.hook_type = first.hook_type or "contradiction"

    script = ensure_duo_speakers(script, dialogue_mode)
    script = _dedupe_script_segments(script)
    script = _drop_deleted_script_segments(script)
    for seg in script.segments:
        seg.text = clean_script_text(seg.text)
        if seg.purpose == "hook":
            seg.estimated_duration = min(3.0, _speech_duration(seg.text))
        else:
            seg.estimated_duration = _speech_duration(seg.text)
    script = _fit_script_to_target(script, target_length_seconds)
    # Length fitting may trim a sentence after the first clean pass. Run the
    # public-copy guard one more time so TTS never receives half a thought like
    # “出事以后” or “不是谁更会聊”.
    for seg in script.segments:
        seg.text = clean_script_text(seg.text)
        if seg.purpose == "hook":
            seg.estimated_duration = min(3.0, _speech_duration(seg.text))
        else:
            seg.estimated_duration = _speech_duration(seg.text)
    script.outro = clean_script_text(script.outro)
    script.estimated_duration = sum(s.estimated_duration for s in script.segments)
    return script


_CALENDAR_NUMBER_RE = re.compile(
    r"(?:20\d{2}|19\d{2})\s*[年/-]\s*\d{1,2}\s*(?:月|/-)?\s*\d{0,2}\s*日?"
    r"|\d{1,2}\s*月\s*\d{1,2}\s*日"
    r"|\b\d{1,2}[/-]\d{1,2}\b"
)
_MEANINGFUL_NUMBER_SIGNAL_RE = re.compile(
    r"\d[\d,]*(?:\.\d+)?\s*("
    r"x\s*/\s*year|x/year|倍|%|％|"
    r"万亿美元|亿美元|亿美金|万美元|亿元|美元|美金|"
    r"亿|万|个模型|个LLM|种语言|家公司|篇论文|条|次|小时|分钟|秒|s|"
    r"comparisons?|models?|llms?|languages?|papers?|benchmarks?|stars?"
    r")",
    flags=re.I,
)


def _strip_calendar_numbers(text: str) -> str:
    text = _CALENDAR_NUMBER_RE.sub(" ", text or "")
    return re.sub(r"\b20\d{2}\b", " ", text)


def _has_number_signal(text: str) -> bool:
    cleaned = _strip_calendar_numbers(text or "")
    if _MEANINGFUL_NUMBER_SIGNAL_RE.search(cleaned):
        return True
    return bool(
        re.search(r"\d", cleaned)
        and re.search(r"ARR|估值|收入|评分|增长|营收|成本|对比", cleaned, re.I)
    )


_FACT_UNIT_LABELS = {
    "次对比": "对比次数",
    "次比较": "比较次数",
    "次分析": "分析次数",
    "次评测": "评测次数",
    "个模型": "模型数",
    "个LLM": "模型数",
    "种语言": "语言数",
    "名": "榜单范围",
    "篇论文": "论文数",
    "家公司": "公司数",
    "亿美元": "金额",
    "亿元": "金额",
    "美元": "金额",
    "%": "占比",
    "％": "占比",
    "comparisons": "对比次数",
    "comparison": "对比次数",
    "models": "模型数",
    "model": "模型数",
    "llms": "模型数",
    "languages": "语言数",
    "papers": "论文数",
    "benchmarks": "基准数",
}


def _scaled_number(raw: str, scale: str = "") -> float:
    value = float(str(raw or "0").replace(",", ""))
    scale = (scale or "").lower()
    if scale == "k":
        return value * 1_000
    if scale == "m":
        return value * 1_000_000
    if scale == "b":
        return value * 1_000_000_000
    if scale == "万":
        return value * 10_000
    if scale == "亿":
        return value * 100_000_000
    return value


def _fact_label_for_unit(unit: str) -> str:
    key = (unit or "").strip()
    lower = key.lower()
    return _FACT_UNIT_LABELS.get(key) or _FACT_UNIT_LABELS.get(lower) or key or "关键数字"


def _extract_numeric_facts(text: str) -> list[dict]:
    """Extract generic numeric facts for local data animation templates."""
    clean = _strip_speaker_markup(text or "")
    facts: list[dict] = []
    seen: set[tuple[str, float]] = set()

    cn_units = "次对比|次比较|次分析|次评测|个模型|个LLM|种语言|篇论文|家公司|亿美元|亿元|美元|名|%|％"
    cn_re = re.compile(
        rf"(?P<num>\d[\d,]*(?:\.\d+)?)(?P<scale>[KkMmBb万亿])?\s*(?P<unit>{cn_units})"
    )
    en_re = re.compile(
        r"(?P<num>\d[\d,]*(?:\.\d+)?)(?P<scale>[KkMmBb])?\s*"
        r"(?P<unit>comparisons?|models?|LLMs?|languages?|papers?|benchmarks?)\b",
        re.I,
    )

    for match in [*cn_re.finditer(clean), *en_re.finditer(clean)]:
        unit = match.group("unit")
        value = _scaled_number(match.group("num"), match.group("scale") or "")
        if value <= 0:
            continue
        label = _fact_label_for_unit(unit)
        key = (label, round(value, 4))
        if key in seen:
            continue
        seen.add(key)
        display_unit = unit
        if unit in {"次对比", "次比较", "次分析", "次评测"}:
            display_unit = "次"
        if unit.lower() in {"comparison", "comparisons"}:
            display_unit = "次"
        elif unit.lower() in {"model", "models", "llm", "llms"}:
            display_unit = "个"
        elif unit.lower() in {"language", "languages"}:
            display_unit = "种"
        elif unit.lower() in {"paper", "papers"}:
            display_unit = "篇"
        elif unit.lower() in {"benchmark", "benchmarks"}:
            display_unit = "个"
        facts.append({"label": label, "value": value, "unit": display_unit})

    return facts[:4]


def _numeric_fact_payload(seg_text: str) -> dict | None:
    facts = _extract_numeric_facts(seg_text)
    if len(facts) < 2:
        return None
    return {
        "chart": "fact_grid",
        "title": "关键数字",
        "facts": facts,
    }


def _ensure_numeric_fact_animation_shots(shots: list[Shot], segment_by_id: dict[str, object]) -> list[Shot]:
    """Do not auto-insert standalone fact cards.

    Numeric facts should be expressed as callouts over real screenshots/video or
    as explicit transparent overlay assets. Auto-generated ``fact_grid`` shots
    were repeatedly producing low-quality text/data cards in finished videos.
    """
    for order, shot in enumerate(shots, start=1):
        shot.order = order
    return shots


def _legacy_ensure_numeric_fact_animation_shots(shots: list[Shot], segment_by_id: dict[str, object]) -> list[Shot]:
    """Deprecated: old reusable data animation insertion kept for reference."""
    out: list[Shot] = []
    inserted_segments: set[str] = set()
    has_fact_grid_by_segment: set[str] = set()
    for shot in shots:
        if shot.visual_engine != "animation":
            continue
        try:
            payload = json.loads(shot.visual_prompt or "")
        except Exception:
            payload = {}
        if isinstance(payload, dict) and payload.get("chart") in {"fact_grid", "facts"}:
            has_fact_grid_by_segment.add(shot.segment_id)

    for shot in shots:
        out.append(shot)
        if shot.segment_id in inserted_segments or shot.segment_id in has_fact_grid_by_segment:
            continue
        seg = segment_by_id.get(shot.segment_id)
        if not seg:
            continue
        purpose = (getattr(seg, "purpose", "") or "").lower()
        if purpose in {"hook", "punchline", "outro", "cta"}:
            continue
        seg_text = " ".join(
            str(part or "")
            for part in [
                getattr(seg, "text", ""),
                getattr(seg, "visual_hint", ""),
                shot.caption_overlay,
                shot.visual_prompt if shot.visual_engine in {"code_video", "html_anim"} else "",
            ]
        )
        payload = _numeric_fact_payload(seg_text)
        if not payload:
            continue
        out.append(
            Shot(
                shot_id=f"{shot.shot_id or shot.segment_id}_facts",
                segment_id=shot.segment_id,
                order=shot.order + 1,
                duration=min(3.6, max(2.4, float(shot.duration or 3.0) * 0.7)),
                visual_engine="animation",
                visual_prompt=json.dumps(payload, ensure_ascii=False),
                caption_overlay="关键数字",
                transition_in="cut",
                transition_out="cut",
            )
        )
        inserted_segments.add(shot.segment_id)

    for order, shot in enumerate(out, start=1):
        shot.order = order
    return out


def _next_from(items: list[dict], index: int) -> tuple[dict | None, int]:
    if not items:
        return None, index
    return items[index % len(items)], index + 1


def _url_from_text(text: str | None) -> str:
    match = re.search(r"https?://[^\s'\"<>]+", text or "")
    return match.group(0) if match else ""


def _next_unused_target(items: list[dict], index: int, used_urls: set[str]) -> tuple[dict | None, int]:
    if not items:
        return None, index
    for offset in range(len(items)):
        next_index = index + offset
        item = items[next_index % len(items)]
        url = str(item.get("url") or "").strip()
        if url and url not in used_urls:
            return item, next_index + 1
    return None, index + len(items)


def _strip_urls(text: str) -> str:
    return re.sub(r"https?://[^\s]+", "", text or "").strip()


def _compact_overlay(text: str, fallback: str = "关键转折") -> str:
    cleaned = _strip_speaker_markup(_strip_urls(text)).strip(" ，。！？!?:：")
    cleaned = re.sub(r"第[一二三四五六七八九十]+件事", "", cleaned)
    cleaned = cleaned.strip(" ，。！？!?:：")
    clauses = [c.strip(" ，。！？!?:：") for c in re.split(r"[，。！？!?；;、]+", cleaned)]
    for clause in clauses:
        if 4 <= len(clause) <= 12:
            return clause
    if cleaned:
        return cleaned[:12]
    return fallback[:12]


def _spec_component_for_text(text: str, default: str = "takeaway_card") -> str:
    if _has_number_signal(text):
        return "data_card"
    lowered = text.lower()
    if any(k in lowered for k in (" vs ", "versus", "compare", "对比", "不是", "而是")):
        return "compare_card"
    if any(k in lowered for k in ("说", "表示", "according", "quote", "称")):
        return "quote_card"
    return default


def _structured_card_prompt(
    text: str,
    *,
    title: str | None = None,
    kicker: str = "",
    component: str | None = None,
    subtitle: str = "",
    source_url: str = "",
    source_name: str = "",
    metrics: dict | None = None,
    items: list | None = None,
) -> str:
    clean = _strip_speaker_markup(_strip_urls(text or "")).strip(" ，。！？!?:：")
    card_title = title or _compact_overlay(clean, fallback="关键判断")
    card_component = component or _spec_component_for_text(clean)
    return dump_visual_spec(
        card_component,  # type: ignore[arg-type]
        kicker=kicker or _component_kicker(card_component),
        title=compact_text(card_title, 34),
        subtitle=compact_text(subtitle, 54),
        body=compact_text(clean, 116),
        source_url=source_url,
        source_name=source_name,
        metrics=metrics or {},
        items=items or [],
    )


def _should_keep_code_video(shot: Shot, seg_text: str) -> bool:
    semantic_text = _shot_semantic_text(shot, seg_text)
    spec = parse_visual_spec(shot.visual_prompt)
    if spec:
        return spec.component in {"data_card", "timeline_card"} and _has_number_signal(semantic_text)
    return _has_number_signal(semantic_text)


def _component_kicker(component: str) -> str:
    return {
        "source_card": "看原始来源",
        "data_card": "数字别错过",
        "compare_card": "真正的差别",
        "quote_card": "关键原话",
        "takeaway_card": "一句话判断",
        "reaction_card": "观众会问",
        "timeline_card": "时间线",
        "transition_card": "信息补充",
        "process_card": "逻辑推进",
        "material_gap_card": "背景补充",
    }.get(component, "资料补充")


def _ensure_structured_code_prompt(shot: Shot, seg_text: str) -> None:
    if not _should_keep_code_video(shot, seg_text):
        shot.visual_engine = "image_motion"
        shot.visual_prompt = _context_visual_prompt(seg_text, shot.visual_prompt)
        shot.caption_overlay = ""
        return
    if parse_visual_spec(shot.visual_prompt):
        return
    prompt = f"{shot.caption_overlay or ''} {seg_text or ''} {shot.visual_prompt or ''}"
    shot.visual_prompt = _structured_card_prompt(
        prompt,
        title=shot.caption_overlay or None,
        component=_spec_component_for_text(prompt),
    )
    if not shot.caption_overlay:
        shot.caption_overlay = _compact_overlay(prompt, fallback="重点判断")


def _shot_semantic_text(shot: Shot, seg_text: str) -> str:
    spec = parse_visual_spec(shot.visual_prompt)
    if spec:
        metric_text = " ".join(str(v) for v in spec.metrics.values())
        item_text = " ".join(str(i) for i in spec.items)
        return " ".join(
            part
            for part in [
                seg_text,
                shot.caption_overlay or "",
                spec.title,
                spec.subtitle,
                spec.body,
                metric_text,
                item_text,
            ]
            if part
        )
    return f"{seg_text} {shot.caption_overlay or ''} {shot.visual_prompt or ''}"


def _followup_title(seg_text: str, lead_title: str, fallback: str = "进一步看") -> str:
    candidates = [c.strip(" ，。！？!?:：") for c in re.split(r"[，。！？!?；;、]+", _strip_speaker_markup(seg_text or ""))]
    for clause in candidates:
        if any(skip in clause for skip in ("这说明", "所以今天", "这里还有")):
            continue
        if 4 <= len(clause) <= 14 and clause != lead_title:
            return clause
    clean = _strip_speaker_markup(seg_text or "").strip(" ，。！？!?:：")
    if clean and clean[:12] != lead_title:
        return clean[:12]
    return fallback


def _context_visual_prompt(seg_text: str, shot_prompt: str) -> str:
    text = _strip_urls(f"{seg_text} {shot_prompt}")
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        text = "AI industry news context"
    return f"{text[:120]}, cinematic vertical newsroom context, realistic enterprise AI workflow, no text, no watermark"


def _demote_text_card_shot(shot: Shot, seg_text: str) -> None:
    """Turn pure text impact cards into normal no-text visual context shots."""
    shot.visual_engine = "image_motion"
    shot.visual_prompt = f"{_context_visual_prompt(seg_text, shot.visual_prompt)}, local no-text template"
    shot.caption_overlay = ""


def _split_long_source_shots(shots: list[Shot], segment_by_id: dict[str, Segment]) -> list[Shot]:
    """Keep source screenshots short, then move into visual context instead of extra cards."""
    out: list[Shot] = []
    next_order = 1

    for shot in shots:
        if shot.visual_engine != "screenshot" or shot.duration <= 3.5:
            out.append(shot.model_copy(update={"order": next_order}))
            next_order += 1
            continue

        seg = segment_by_id.get(shot.segment_id)
        seg_text = seg.text if seg else ""
        source_duration = min(3.0, max(2.4, shot.duration * 0.68))
        remaining = max(0.0, shot.duration - source_duration)

        source_shot = shot.model_copy(update={
            "shot_id": f"{shot.shot_id}_source",
            "order": next_order,
            "duration": source_duration,
            "transition_out": "cut",
        })
        out.append(source_shot)
        next_order += 1

        if remaining <= 0.4:
            continue

        context_duration = remaining
        if context_duration > 0.4:
            context_shot = Shot(
                shot_id=f"{shot.shot_id}_context",
                segment_id=shot.segment_id,
                order=next_order,
                duration=context_duration,
                visual_engine="image_motion",
                visual_prompt=_context_visual_prompt(seg_text, shot.visual_prompt),
                caption_overlay="",
                transition_in="cut",
                transition_out=shot.transition_out,
            )
            out.append(context_shot)
            next_order += 1

    return out


def _apply_screenshot_target(shot: Shot, target: dict, fallback_text: str) -> None:
    purpose = str(target.get("purpose") or fallback_text or "原始来源")
    shot.visual_engine = "screenshot"
    shot.visual_prompt = f"{target.get('url')} {purpose}".strip()
    shot.caption_overlay = purpose[:14]
    shot.transition_in = "cut"
    shot.transition_out = "cut"


def _rebalance_source_backed_shots(
    shots: list[Shot],
    *,
    screenshot_targets: list[dict],
    animation_data: list[dict],
    segment_by_id: dict[str, Segment],
) -> list[Shot]:
    """Keep AI image shots as seasoning, not the main visual language."""
    total = len(shots)
    if total == 0:
        return shots

    real_engines = {"screenshot", "screen_capture", "clip_search", "broll"}
    min_real = max(2, int(total * 0.35 + 0.999)) if screenshot_targets else 0
    max_image_motion = max(1, int(total * 0.30 + 0.999)) if (screenshot_targets or animation_data) else max(1, int(total * 0.40 + 0.999))

    screenshot_i = 0
    animation_i = 0
    used_screenshot_urls = {
        _url_from_text(shot.visual_prompt)
        for shot in shots
        if shot.visual_engine in real_engines and _url_from_text(shot.visual_prompt)
    }

    def seg_for(shot: Shot):
        return segment_by_id.get(shot.segment_id)

    def is_story_shot(shot: Shot) -> bool:
        seg = seg_for(shot)
        return (seg.purpose if seg else "").lower() not in {"hook", "punchline"}

    def real_count() -> int:
        return sum(1 for shot in shots if shot.visual_engine in real_engines)

    def image_count() -> int:
        return sum(1 for shot in shots if shot.visual_engine == "image_motion")

    image_candidates = [shot for shot in shots if shot.visual_engine == "image_motion" and is_story_shot(shot)]

    for shot in image_candidates:
        if real_count() >= min_real:
            break
        target, screenshot_i = _next_unused_target(screenshot_targets, screenshot_i, used_screenshot_urls)
        if not target:
            break
        seg = seg_for(shot)
        _apply_screenshot_target(shot, target, seg.text if seg else shot.visual_prompt)
        url = str(target.get("url") or "").strip()
        if url:
            used_screenshot_urls.add(url)

    for shot in image_candidates:
        if image_count() <= max_image_motion:
            break
        if shot.visual_engine != "image_motion":
            continue

        seg = seg_for(shot)
        seg_text = f"{seg.text if seg else ''} {shot.caption_overlay or ''}"
        target, screenshot_i = _next_unused_target(screenshot_targets, screenshot_i, used_screenshot_urls)
        if target:
            _apply_screenshot_target(shot, target, seg.text if seg else shot.visual_prompt)
            url = str(target.get("url") or "").strip()
            if url:
                used_screenshot_urls.add(url)
        else:
            shot.visual_engine = "image_motion"
            shot.visual_prompt = _context_visual_prompt(seg_text, shot.visual_prompt)
            shot.caption_overlay = ""

    for order, shot in enumerate(shots, start=1):
        shot.order = order
    return shots


def _split_long_story_shots(
    shots: list[Shot],
    *,
    segment_by_id: dict[str, Segment],
    animation_data: list[dict],
) -> list[Shot]:
    """Split only long code cards; keep other visual shots from becoming card chains."""
    out: list[Shot] = []
    next_order = 1
    animation_i = 0
    long_threshold = 6.5
    max_primary = 5.2
    real_engines = {"screenshot", "screen_capture", "clip_search", "broll"}

    for shot in shots:
        seg = segment_by_id.get(shot.segment_id)
        purpose = (seg.purpose if seg else "").lower()
        seg_text = seg.text if seg else ""
        semantic_text = _shot_semantic_text(shot, seg_text)

        if (
            shot.visual_engine == "image_motion"
            and shot.duration > max_primary
            and purpose not in {"hook", "punchline"}
        ):
            remaining = shot.duration
            context_idx = 1
            base_prompt = _context_visual_prompt(seg_text, shot.visual_prompt)
            while remaining > 0.3:
                context_duration = min(max_primary, remaining)
                prompt = base_prompt if context_idx == 1 else f"{base_prompt}, alternate close detail"
                out.append(
                    shot.model_copy(
                        update={
                            "shot_id": f"{shot.shot_id}_context_{context_idx}",
                            "order": next_order,
                            "duration": context_duration,
                            "visual_engine": "image_motion",
                            "visual_prompt": prompt,
                            "caption_overlay": "",
                            "transition_in": "cut",
                            "transition_out": shot.transition_out,
                        }
                    )
                )
                next_order += 1
                context_idx += 1
                remaining -= context_duration
            continue

        if (
            shot.duration <= long_threshold
            or purpose in {"hook", "punchline"}
            or shot.visual_engine in real_engines
            or shot.visual_engine != "code_video"
        ):
            if shot.visual_engine == "code_video":
                _ensure_structured_code_prompt(shot, seg_text)
            out.append(shot.model_copy(update={"order": next_order}))
            next_order += 1
            continue

        if not _should_keep_code_video(shot, seg_text):
            remaining = shot.duration
            context_idx = 1
            while remaining > 0.3:
                context_duration = min(max_primary, remaining)
                prompt = _context_visual_prompt(seg_text, shot.visual_prompt)
                if context_idx > 1:
                    prompt = f"{prompt}, alternate close detail"
                out.append(
                    shot.model_copy(
                        update={
                            "shot_id": f"{shot.shot_id}_context_{context_idx}",
                            "order": next_order,
                            "duration": context_duration,
                            "visual_engine": "image_motion",
                            "visual_prompt": prompt,
                            "caption_overlay": "",
                            "transition_in": "cut",
                            "transition_out": shot.transition_out,
                        }
                    )
                )
                next_order += 1
                context_idx += 1
                remaining -= context_duration
            continue

        lead_duration = min(2.2, max(1.4, shot.duration * 0.24))
        lead_title = _compact_overlay(shot.caption_overlay or seg_text or shot.visual_prompt, fallback="先看重点")
        lead = Shot(
            shot_id=f"{shot.shot_id}_beat",
            segment_id=shot.segment_id,
            order=next_order,
            duration=lead_duration,
            visual_engine="code_video",
            visual_prompt=_structured_card_prompt(
                f"{shot.caption_overlay or ''} {seg_text or shot.visual_prompt}",
                title=lead_title,
                component=_spec_component_for_text(semantic_text),
                kicker="先给结论",
            ),
            caption_overlay=lead_title,
            transition_in="cut",
            transition_out="cut",
        )
        out.append(lead)
        next_order += 1

        remaining = max(0.0, shot.duration - lead_duration)
        primary_engine = "image_motion"
        primary_prompt = _context_visual_prompt(seg_text, shot.visual_prompt)
        primary_caption = ""

        if animation_data and _has_number_signal(semantic_text):
            payload, animation_i = _next_from(animation_data, animation_i)
            if payload:
                primary_engine = "animation"
                primary_prompt = json.dumps(payload, ensure_ascii=False)
                primary_caption = str(payload.get("title") or payload.get("label") or "关键数字")[:14]

        if primary_engine == "animation":
            primary_duration = min(max_primary, remaining)
            out.append(
                shot.model_copy(
                    update={
                        "shot_id": f"{shot.shot_id}_main",
                        "order": next_order,
                        "duration": primary_duration,
                        "visual_engine": primary_engine,
                        "visual_prompt": primary_prompt,
                        "caption_overlay": primary_caption,
                        "transition_in": "cut",
                        "transition_out": "cut",
                    }
                )
            )
            next_order += 1
            remaining -= primary_duration

        context_idx = 1
        while remaining > 0.3:
            context_duration = min(max_primary, remaining)
            prompt = primary_prompt
            if context_idx > 1:
                prompt = f"{primary_prompt}, alternate close detail"
            out.append(
                shot.model_copy(
                    update={
                        "shot_id": f"{shot.shot_id}_context_{context_idx}",
                        "order": next_order,
                        "duration": context_duration,
                        "visual_engine": "image_motion",
                        "visual_prompt": prompt,
                        "caption_overlay": "",
                        "transition_in": "cut",
                        "transition_out": shot.transition_out,
                    }
                )
            )
            next_order += 1
            context_idx += 1
            remaining -= context_duration

    return out


def enforce_storyboard_guards(
    storyboard: Storyboard,
    script: Script,
    pack: ResearchPack | None,
    target_resolution: tuple[int, int],
) -> Storyboard:
    """Enforce output size, visual diversity, and data visualization."""
    storyboard.resolution = tuple(target_resolution)
    segment_by_id = {s.seg_id: s for s in script.segments}
    screenshot_targets = list((pack.screenshot_targets if pack else []) or [])
    animation_data = list((pack.animation_data if pack else []) or [])
    clip_queries = list((pack.clip_search_queries if pack else []) or [])
    screenshot_i = animation_i = clip_i = 0
    code_budget = max(1, min(2, len(storyboard.shots) // 4))
    code_seen = 0

    for shot in storyboard.shots:
        if shot.visual_engine not in VALID_VISUAL_ENGINES:
            shot.visual_engine = "image_motion"
        if shot.caption_overlay and len(shot.caption_overlay) > 14:
            shot.caption_overlay = shot.caption_overlay[:12]

        seg = segment_by_id.get(shot.segment_id)
        seg_text = f"{seg.text if seg else ''} {shot.caption_overlay or ''}"
        text = f"{seg_text} {shot.visual_prompt or ''}"
        purpose = (seg.purpose if seg else "").lower()
        prompt_has_url = bool(re.search(r"https?://[^\s]+", shot.visual_prompt or ""))

        explicit_animation = False
        if shot.visual_engine == "animation" and (shot.visual_prompt or "").strip().startswith("{"):
            try:
                json.loads(shot.visual_prompt)
                explicit_animation = True
            except Exception:
                explicit_animation = False

        if purpose in {"hook", "punchline"}:
            _demote_text_card_shot(
                shot,
                seg.text if seg else "high impact AI news opening visual",
            )
            if purpose == "hook" and seg:
                shot.visual_prompt = _context_visual_prompt(seg.text, "high impact AI news opening visual")
        elif shot.visual_engine in {"freeze_frame", "reaction"}:
            _demote_text_card_shot(shot, seg_text)
        elif explicit_animation:
            shot.visual_engine = "blank"
            shot.visual_prompt = "standalone_animation_disabled_use_overlay_assets"
            shot.caption_overlay = ""
        elif purpose == "data" or shot.visual_engine == "animation":
            payload, animation_i = _next_from(animation_data, animation_i)
            if payload:
                shot.visual_engine = "blank"
                shot.visual_prompt = "standalone_data_animation_disabled_use_overlay_assets"
                shot.caption_overlay = ""
            else:
                shot.visual_engine = "image_motion"
                shot.caption_overlay = ""
        elif shot.visual_engine == "screenshot" and prompt_has_url:
            pass
        elif purpose in {"setup", "evidence", "reveal"} and screenshot_targets:
            target, screenshot_i = _next_from(screenshot_targets, screenshot_i)
            shot.visual_engine = "screenshot"
            shot.visual_prompt = f"{target.get('url')} {target.get('purpose', '')}"
            shot.caption_overlay = str(target.get("purpose") or "原始来源")[:14]
        elif clip_queries and re.search(r"演示|演讲|发布会|keynote|demo|视频", text, re.I):
            query, clip_i = _next_from(clip_queries, clip_i)
            shot.visual_engine = "clip_search"
            shot.visual_prompt = str(query.get("query") or query.get("purpose") or shot.visual_prompt)
        elif shot.visual_engine == "code_video":
            code_seen += 1
            if code_seen > code_budget:
                shot.visual_engine = "image_motion"
            else:
                _ensure_structured_code_prompt(shot, seg_text)

        if seg and shot.duration <= 0:
            shot.duration = seg.estimated_duration or 4.0

    storyboard.shots = _split_long_source_shots(storyboard.shots, segment_by_id)
    storyboard.shots = _ensure_numeric_fact_animation_shots(storyboard.shots, segment_by_id)
    storyboard.shots = _rebalance_source_backed_shots(
        storyboard.shots,
        screenshot_targets=screenshot_targets,
        animation_data=animation_data,
        segment_by_id=segment_by_id,
    )
    storyboard.shots = _split_long_source_shots(storyboard.shots, segment_by_id)
    storyboard.shots = _split_long_story_shots(
        storyboard.shots,
        segment_by_id=segment_by_id,
        animation_data=animation_data,
    )
    for order, shot in enumerate(storyboard.shots, start=1):
        shot.order = order

    engines = Counter(shot.visual_engine for shot in storyboard.shots)
    if len(engines) < 3 and storyboard.shots:
        first_seg = segment_by_id.get(storyboard.shots[0].segment_id)
        if (first_seg.purpose if first_seg else "").lower() == "hook":
            storyboard.shots[0].visual_engine = "image_motion"
            storyboard.shots[0].visual_prompt = _context_visual_prompt(
                first_seg.text,
                storyboard.shots[0].visual_prompt,
            )
            storyboard.shots[0].caption_overlay = ""
        if screenshot_targets and len(storyboard.shots) > 1:
            storyboard.shots[1].visual_engine = "screenshot"
            storyboard.shots[1].visual_prompt = str(screenshot_targets[0].get("url"))
            storyboard.shots[1].caption_overlay = ""
        if screenshot_targets and len(storyboard.shots) > 2:
            storyboard.shots[2].visual_engine = "screenshot"
            storyboard.shots[2].visual_prompt = str(screenshot_targets[0].get("url"))
        elif len(storyboard.shots) > 2:
            storyboard.shots[2].visual_engine = "image_motion"

    return storyboard


def ensure_audience_predictions(state: PipiState) -> None:
    if state.audience_predictions or not state.final_script or not state.final_script.segments:
        return
    first = state.final_script.segments[0]
    data_seg = next((s for s in state.final_script.segments if s.purpose == "data"), first)
    state.audience_predictions = [
        CommentPrediction(
            persona_id="ai_builder",
            segment_id=first.seg_id,
            comment_text="开头够直接，但我想马上看到原始来源。",
            sentiment="neutral",
            likelihood=0.62,
            discussion_potential=0.72,
        ),
        CommentPrediction(
            persona_id="product_operator",
            segment_id=data_seg.seg_id,
            comment_text="这个数字要是能做成卡片，会更好记。",
            sentiment="positive",
            likelihood=0.68,
            discussion_potential=0.76,
        ),
        CommentPrediction(
            persona_id="skeptic",
            segment_id=None,
            comment_text="别只讲热闹，最好说清楚这和普通人有什么关系。",
            sentiment="controversial",
            likelihood=0.58,
            discussion_potential=0.74,
        ),
    ]
    state.add_decision(
        agent="audience",
        decision_type="comment_predictions",
        chosen={"total_predictions": len(state.audience_predictions), "deterministic": True},
        confidence=0.55,
    )


def ensure_hook_edits(state: PipiState) -> None:
    if state.hook_edits or not state.final_script or not state.final_script.segments:
        return
    first = state.final_script.segments[0]
    before = first.text
    after = shorten_hook_text(before)
    first.text = after
    state.final_script.hook = after
    first.estimated_duration = min(3.0, _speech_duration(after))
    state.hook_edits.append(
        HookEdit(
            segment_id=first.seg_id,
            action="rewrite" if before != after else "plant",
            rationale="确保 0-3 秒钩子短、狠、能被 trace 复盘。",
            before=before,
            after=after,
            target_personas=["ai_builder", "product_operator", "skeptic"],
        )
    )
    state.add_decision(
        agent="hook_engineer",
        decision_type="hook_edits",
        chosen={"applied_count": 1, "deterministic": True},
        confidence=0.6,
    )
