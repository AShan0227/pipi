#!/usr/bin/env python3
"""Strict domestic film-dialogue collector for Ziying Feihua.

This sidecar is intentionally stricter than the exploratory dialogue collector:
- domestic providers first;
- film/film-clip candidates only;
- no title-only matches;
- a segment enters the manifest only when subtitles or local ASR contain the
  requested word.

It does not touch PIPI's podcast pipeline or publishing state.
"""
from __future__ import annotations

import argparse
import html
import json
import re
import subprocess
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from poetry_montage_local_test import ROOT
from ziying_feihua_dialogue_first import (
    ZH_LANGS,
    Cue,
    caption_entries,
    clean_caption_text,
    has_cjk,
    normalize,
    parse_captions,
    read_url,
    source_title_from_video_title,
)


OUT_DIR = ROOT / "data" / "poetry_montage" / "film_dialogue"
MANIFEST_DIR = ROOT / "data" / "poetry_montage" / "dialogue_manifests"

SEARCH_PROVIDERS = {"bilibili", "acfun"}
OPTIONAL_FALLBACK_PROVIDERS = {"youtube"}
DIRECT_URL_PROVIDERS = {"youku", "iqiyi", "tencent_video", "douyin", "ixigua", "sohu"}
DOMESTIC_PROVIDER_NOTE = (
    "国内源优先；Bilibili/AcFun 自动搜索，优酷/腾讯/爱奇艺/抖音/西瓜/搜狐可通过 --url 直接加入并由 yt-dlp 解析。"
)
BAD_TITLE_TERMS = (
    "解说",
    "說電影",
    "说电影",
    "看完",
    "分钟看",
    "混剪",
    "群像",
    "盘点",
    "reaction",
    "翻唱",
    "cover",
    "mv",
    "MV",
    "音乐",
    "主題曲",
    "主题曲",
    "歌曲",
    "演唱",
    "现场",
    "舞蹈",
    "朗诵",
    "朗讀",
    "综艺",
    "綜藝",
    "小品",
    "戏曲",
    "戲曲",
    "纪录",
    "紀錄",
    "纪录片",
    "花絮",
    "预告片解析",
    "英语台词",
    "英文台词",
    "电视剧",
    "剧集",
    "美剧",
    "英剧",
    "日剧",
    "韩剧",
    "合集",
    "100句",
    "一百句",
    "一句台词",
    "金句集锦",
    "猜电影",
    "哪句影视台词",
    "哪些电影的台词",
)
GOOD_FILM_TERMS = (
    "电影",
    "電影",
    "片段",
    "台词",
    "臺詞",
    "经典台词",
    "官方释出片段",
    "官方釋出片段",
    "CUT",
    "cut",
)
STRICT_FILM_TERMS = (
    "电影",
    "電影",
    "片段",
    "官方释出片段",
    "官方釋出片段",
    "CUT",
    "cut",
)
GOOD_BILI_TYPES = {"影视剪辑"}
BAD_BILI_TYPES = {"音乐现场", "MV", "翻唱", "舞蹈", "日常", "综艺", "人文历史", "纪录片", "音乐综合", "鬼畜调教", "影视杂谈"}


def run(cmd: list[str], *, timeout: int = 300, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(cmd, cwd=str(cwd or ROOT), capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError(f"{cmd[0]} failed: {proc.stderr[-1600:] or proc.stdout[-1600:]}")
    return proc


def safe_text(value: Any) -> str:
    return str(value or "").strip()


def strip_html(value: str) -> str:
    return clean_caption_text(re.sub(r"<[^>]+>", "", html.unescape(safe_text(value))))


def parse_duration(value: Any) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    text = safe_text(value)
    if not text:
        return 0.0
    parts = text.split(":")
    try:
        if len(parts) == 2:
            return int(parts[0]) * 60 + float(parts[1])
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
        return float(text)
    except ValueError:
        return 0.0


def build_queries(word: str, limit: int) -> list[str]:
    word_variants = {
        "酒": ["酒", "喝酒", "敬酒", "酒桌", "酒馆", "醉酒", "一杯酒"],
        "花": ["花", "鲜花", "花店", "桃花", "送花", "玫瑰"],
        "水": ["水", "喝水", "江水", "河水", "海水", "一江春水"],
    }
    terms = word_variants.get(word, [word])
    base: list[str] = []
    for term in terms:
        base.extend(
            [
                f"{term} 电影 台词",
                f"{term} 电影 片段",
                f"{term} 台词 片段",
                f"含{word} 台词 电影",
            ]
        )
    queries: list[str] = []
    seen: set[str] = set()
    for item in base:
        if item not in seen:
            seen.add(item)
            queries.append(item)
        if len(queries) >= limit:
            break
    return queries


def bilibili_search(query: str, max_results: int) -> list[dict[str, Any]]:
    url = (
        "https://api.bilibili.com/x/web-interface/search/type?"
        + urllib.parse.urlencode({"search_type": "video", "keyword": query, "page": 1})
    )
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120 Safari/537.36",
            "Referer": "https://search.bilibili.com/",
            "Origin": "https://search.bilibili.com",
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "zh-CN,zh;q=0.9",
        },
    )
    try:
        payload = json.loads(urllib.request.urlopen(request, timeout=15).read().decode("utf-8", errors="replace"))
    except Exception:
        return bilibili_search_ytdlp(query, max_results)
    rows: list[dict[str, Any]] = []
    for item in (payload.get("data") or {}).get("result") or []:
        title = strip_html(item.get("title"))
        bvid = safe_text(item.get("bvid"))
        url_value = f"https://www.bilibili.com/video/{bvid}" if bvid else safe_text(item.get("arcurl"))
        if not url_value:
            continue
        rows.append(
            {
                "provider": "bilibili",
                "url": url_value.replace("http://", "https://"),
                "id": bvid or safe_text(item.get("aid")),
                "title": title,
                "channel": safe_text(item.get("author")),
                "category": safe_text(item.get("typename")),
                "duration": parse_duration(item.get("duration")),
                "query": query,
                "raw": item,
            }
        )
        if len(rows) >= max_results:
            break
    return rows or bilibili_search_ytdlp(query, max_results)


def bilibili_search_ytdlp(query: str, max_results: int) -> list[dict[str, Any]]:
    proc = subprocess.run(
        [
            "yt-dlp",
            "--no-warnings",
            "--socket-timeout",
            "20",
            "--flat-playlist",
            "--playlist-end",
            str(max_results),
            "--dump-json",
            f"bilisearch{max_results}:{query}",
        ],
        capture_output=True,
        text=True,
        timeout=150,
    )
    rows: list[dict[str, Any]] = []
    if proc.returncode != 0:
        return rows
    for line in proc.stdout.splitlines():
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        url_value = safe_text(item.get("webpage_url") or item.get("url") or item.get("original_url"))
        if not url_value:
            continue
        metadata = fetch_metadata(url_value)
        title = safe_text((metadata or {}).get("title") or item.get("title"))
        categories = (metadata or {}).get("categories") or []
        category = safe_text((metadata or {}).get("category") or (categories[0] if isinstance(categories, list) and categories else categories))
        rows.append(
            {
                "provider": "bilibili",
                "url": url_value.replace("http://", "https://"),
                "id": safe_text(item.get("id") or (metadata or {}).get("id")),
                "title": title,
                "channel": safe_text((metadata or {}).get("uploader") or (metadata or {}).get("channel")),
                "category": category,
                "duration": parse_duration((metadata or {}).get("duration") or item.get("duration")),
                "query": query,
                "raw": item,
            }
        )
        if len(rows) >= max_results:
            break
    return rows


def parse_acfun_search_html(text: str, *, query: str, max_results: int) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for attr in re.findall(r"data-click-log='([^']+)'", text):
        try:
            item = json.loads(html.unescape(attr))
        except json.JSONDecodeError:
            try:
                item = json.loads(html.unescape(attr).replace(r"\"", '"'))
            except json.JSONDecodeError:
                continue
        if safe_text(item.get("cont_type")) != "douga":
            continue
        content_id = safe_text(item.get("content_id"))
        if not content_id:
            continue
        ac_id = content_id if content_id.startswith("ac") else f"ac{content_id}"
        if ac_id in seen:
            continue
        seen.add(ac_id)
        rows.append(
            {
                "provider": "acfun",
                "url": f"https://www.acfun.cn/v/{ac_id}",
                "id": ac_id,
                "title": strip_html(item.get("title")),
                "channel": safe_text(item.get("authorName") or item.get("userName") or item.get("authorId")),
                "category": "acfun_video",
                "duration": 0.0,
                "query": query,
                "raw": item,
            }
        )
        if len(rows) >= max_results:
            break
    return rows


def acfun_search(query: str, max_results: int) -> list[dict[str, Any]]:
    url = "https://www.acfun.cn/search?" + urllib.parse.urlencode({"keyword": query})
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120 Safari/537.36",
            "Referer": "https://www.acfun.cn/",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9",
        },
    )
    try:
        text = urllib.request.urlopen(request, timeout=15).read().decode("utf-8", errors="replace")
    except Exception:
        return []
    return parse_acfun_search_html(text, query=query, max_results=max_results)


def youtube_search(query: str, max_results: int) -> list[dict[str, Any]]:
    # Optional fallback only. The default provider list does not include YouTube.
    proc = subprocess.run(
        [
            "yt-dlp",
            "--no-warnings",
            "--socket-timeout",
            "20",
            "--flat-playlist",
            "--playlist-end",
            str(max_results),
            "--dump-json",
            f"ytsearch{max_results}:{query}",
        ],
        capture_output=True,
        text=True,
        timeout=150,
    )
    rows: list[dict[str, Any]] = []
    if proc.returncode != 0:
        return rows
    for line in proc.stdout.splitlines():
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        video_id = safe_text(item.get("id"))
        rows.append(
            {
                "provider": "youtube",
                "url": safe_text(item.get("webpage_url")) or f"https://www.youtube.com/watch?v={video_id}",
                "id": video_id,
                "title": safe_text(item.get("title")),
                "channel": safe_text(item.get("channel") or item.get("uploader")),
                "category": "",
                "duration": parse_duration(item.get("duration")),
                "query": query,
                "raw": item,
            }
        )
    return rows


def source_provider_from_url(url: str) -> str:
    host = urllib.parse.urlparse(url).netloc.lower()
    if "bilibili" in host:
        return "bilibili"
    if "youku" in host:
        return "youku"
    if "iqiyi" in host:
        return "iqiyi"
    if "v.qq" in host or "video.qq" in host:
        return "tencent_video"
    if "douyin" in host:
        return "douyin"
    if "ixigua" in host:
        return "ixigua"
    if "sohu" in host:
        return "sohu"
    if "acfun" in host:
        return "acfun"
    if "youtube" in host or "youtu.be" in host:
        return "youtube"
    return host or "direct"


def score_candidate(row: dict[str, Any]) -> int:
    title = safe_text(row.get("title"))
    category = safe_text(row.get("category"))
    text = f"{title} {category} {safe_text(row.get('channel'))}"
    score = 0
    if row.get("provider") != "youtube":
        score += 20
    if category in GOOD_BILI_TYPES:
        score += 16
    if category in BAD_BILI_TYPES:
        score -= 30
    if has_cjk(title):
        score += 8
    if re.search(r"《[^》]{2,30}》", title):
        score += 8
    for term in GOOD_FILM_TERMS:
        if term in text:
            score += 8
    for term in BAD_TITLE_TERMS:
        if term in text:
            score -= 20
    duration = float(row.get("duration") or 0.0)
    if 6 <= duration <= 180:
        score += 8
    elif duration > 900:
        score -= 30
    return score


def is_film_candidate(row: dict[str, Any], *, strict: bool) -> bool:
    return not candidate_reject_reason(row, strict=strict, max_source_duration=0.0)


def candidate_reject_reason(row: dict[str, Any], *, strict: bool, max_source_duration: float) -> str:
    try:
        duration = float(row.get("duration") or 0.0)
    except (TypeError, ValueError):
        duration = 0.0
    if max_source_duration > 0 and duration > max_source_duration:
        return f"source_duration_over_limit:{duration:.1f}s>{max_source_duration:.1f}s"
    if not strict:
        return ""
    title = safe_text(row.get("title"))
    category = safe_text(row.get("category"))
    if category == "direct_url":
        return ""
    text = f"{title} {category}"
    for term in BAD_TITLE_TERMS:
        if term in text:
            return f"blocked_non_film_or_non_dialogue_term:{term}"
    if category in BAD_BILI_TYPES:
        return f"blocked_category:{category}"
    if any(term in text for term in STRICT_FILM_TERMS) or bool(re.search(r"《[^》]{2,30}》", title)):
        return ""
    return "not_film_dialogue_candidate"


def provider_report_for(providers: list[str], direct_urls: list[str]) -> dict[str, Any]:
    report: dict[str, Any] = {}
    for provider in providers:
        if provider in SEARCH_PROVIDERS:
            report[provider] = {"automatic_search": True, "candidate_count": 0, "note": "国内自动搜索源"}
        elif provider in DIRECT_URL_PROVIDERS:
            report[provider] = {
                "automatic_search": False,
                "candidate_count": 0,
                "note": "该站点当前通过 --url 直连解析；自动搜索后续需站点接口/登录态/浏览器方案",
            }
        elif provider in OPTIONAL_FALLBACK_PROVIDERS:
            report[provider] = {
                "automatic_search": True,
                "candidate_count": 0,
                "note": "显式兜底源；默认不会使用",
            }
        else:
            report[provider] = {"automatic_search": False, "candidate_count": 0, "note": "未知 provider，未自动搜索"}
    if direct_urls:
        report["direct_url"] = {
            "automatic_search": False,
            "candidate_count": len(direct_urls),
            "note": "用户或外部流程直接传入的国内 URL",
        }
    return report


def collect_rows(
    *,
    word: str,
    providers: list[str],
    max_queries: int,
    max_results: int,
    strict_film: bool,
    max_source_duration: float,
    urls: list[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    report = provider_report_for(providers, urls)
    for url in urls:
        rows.append(
            {
                "provider": source_provider_from_url(url),
                "url": url,
                "id": "",
                "title": "",
                "channel": "",
                "category": "direct_url",
                "duration": 0.0,
                "query": "direct_url",
                "raw": {},
            }
        )
    for query in build_queries(word, max_queries):
        if "bilibili" in providers:
            found = bilibili_search(query, max_results)
            report.setdefault("bilibili", {"candidate_count": 0})["candidate_count"] += len(found)
            rows.extend(found)
        if "acfun" in providers:
            found = acfun_search(query, max_results)
            report.setdefault("acfun", {"candidate_count": 0})["candidate_count"] += len(found)
            rows.extend(found)
        if "youtube" in providers:
            found = youtube_search(query, max_results)
            report.setdefault("youtube", {"candidate_count": 0})["candidate_count"] += len(found)
            rows.extend(found)

    by_url: dict[str, dict[str, Any]] = {}
    rejected: list[dict[str, Any]] = []
    for row in rows:
        reject_reason = candidate_reject_reason(row, strict=strict_film, max_source_duration=max_source_duration)
        if reject_reason:
            rejected.append({**row, "reject_reason": reject_reason})
            continue
        row["search_score"] = score_candidate(row)
        old = by_url.get(row["url"])
        if old is None or int(row["search_score"]) > int(old.get("search_score") or 0):
            by_url[row["url"]] = row
    accepted = sorted(by_url.values(), key=lambda item: int(item.get("search_score") or 0), reverse=True)
    return accepted, rejected, report


def download_video(url: str, out_dir: Path, index: int) -> Path | None:
    out_dir.mkdir(parents=True, exist_ok=True)
    template = str(out_dir / f"candidate_{index:02d}_%(id)s.%(ext)s")
    proc = subprocess.run(
        [
            "yt-dlp",
            "--socket-timeout",
            "20",
            "--retries",
            "2",
            "--fragment-retries",
            "2",
            "--no-playlist",
            "-f",
            "bv*[height<=720]+ba/b[height<=720]/best[height<=720]/best",
            "--merge-output-format",
            "mp4",
            "-o",
            template,
            url,
        ],
        capture_output=True,
        text=True,
        timeout=700,
    )
    if proc.returncode != 0:
        return None
    files = sorted(out_dir.glob(f"candidate_{index:02d}_*.mp4"))
    return files[-1].resolve() if files else None


def fetch_metadata(url: str) -> dict[str, Any] | None:
    proc = subprocess.run(
        ["yt-dlp", "--socket-timeout", "20", "-J", "--no-playlist", url],
        capture_output=True,
        text=True,
        timeout=80,
    )
    if proc.returncode != 0:
        return None
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        return None


def subtitle_matches(row: dict[str, Any], *, word: str, padding: float) -> list[dict[str, Any]]:
    metadata = fetch_metadata(safe_text(row.get("url")))
    if not metadata:
        return []
    matches: list[dict[str, Any]] = []
    for entry in caption_entries(metadata, include_auto=True, language="zh"):
        try:
            text = read_url(safe_text(entry.get("url")))
        except Exception:
            continue
        cues = parse_captions(text, lang=safe_text(entry.get("lang")), ext=safe_text(entry.get("ext")))
        for cue in cues:
            if word not in cue.text:
                continue
            matches.append(
                {
                    "start": max(0.0, cue.start - padding),
                    "end": cue.end + padding,
                    "line": cue.text,
                    "source_subtitle": cue.text,
                    "subtitle_context": cue.text,
                    "evidence": f"中文字幕 {cue.lang} {cue.start:.2f}-{cue.end:.2f}; 命中 {word!r}",
                    "match_kind": "subtitle",
                    "match_score": 200 + len(cue.text),
                }
            )
    return matches


def clip_for_asr(source: Path, out_dir: Path, *, max_duration: float) -> Path:
    duration = media_duration(source)
    if duration <= 0 or duration <= max_duration + 0.5:
        return source
    clipped = out_dir / f"{source.stem}_asr_head.mp4"
    run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(source),
            "-t",
            f"{max_duration:.3f}",
            "-c",
            "copy",
            str(clipped),
        ],
        timeout=120,
    )
    return clipped


def media_duration(path: Path) -> float:
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nk=1:nw=1", str(path)],
        capture_output=True,
        text=True,
        timeout=20,
    )
    try:
        return max(0.0, float(proc.stdout.strip()))
    except Exception:
        return 0.0


def transcribe_with_whisper(source: Path, out_dir: Path, *, model: str, max_duration: float) -> dict[str, Any] | None:
    asr_dir = out_dir / "asr"
    asr_dir.mkdir(parents=True, exist_ok=True)
    asr_source = clip_for_asr(source, out_dir, max_duration=max_duration)
    before = set(asr_dir.glob("*.json"))
    proc = subprocess.run(
        [
            "whisper",
            str(asr_source),
            "--model",
            model,
            "--language",
            "zh",
            "--output_format",
            "json",
            "--output_dir",
            str(asr_dir),
            "--verbose",
            "False",
            "--fp16",
            "False",
        ],
        capture_output=True,
        text=True,
        timeout=900,
    )
    if proc.returncode != 0:
        return None
    candidates = sorted((set(asr_dir.glob("*.json")) - before) or set(asr_dir.glob(f"{asr_source.stem}*.json")), key=lambda p: p.stat().st_mtime)
    if not candidates:
        return None
    try:
        return json.loads(candidates[-1].read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def asr_matches(source: Path, out_dir: Path, *, word: str, model: str, max_duration: float, padding: float) -> list[dict[str, Any]]:
    payload = transcribe_with_whisper(source, out_dir, model=model, max_duration=max_duration)
    if not payload:
        return []
    matches: list[dict[str, Any]] = []
    for segment in payload.get("segments") or []:
        text = clean_caption_text(safe_text(segment.get("text")))
        if not text or word not in text:
            continue
        start = float(segment.get("start") or 0.0)
        end = float(segment.get("end") or start + 2.0)
        matches.append(
            {
                "start": max(0.0, start - padding),
                "end": end + padding,
                "line": text,
                "source_subtitle": text,
                "subtitle_context": text,
                "evidence": f"本地 ASR whisper:{model} zh {start:.2f}-{end:.2f}; 台词命中 {word!r}",
                "match_kind": "asr",
                "match_score": 100 + len(text),
            }
        )
    return matches


def dedupe_matches(matches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for match in sorted(matches, key=lambda item: (-int(item.get("match_score") or 0), float(item.get("start") or 0.0))):
        key = normalize(match.get("line"))
        if not key or key in seen:
            continue
        seen.add(key)
        result.append(match)
    return result


def build_manifest(
    rows: list[dict[str, Any]],
    *,
    word: str,
    out_dir: Path,
    segment_limit: int,
    inspect_limit: int,
    asr_model: str,
    asr_max_duration: float,
    padding: float,
) -> dict[str, Any]:
    inspected: list[dict[str, Any]] = []
    segments: list[dict[str, Any]] = []
    download_index = 0
    for row in rows[:inspect_limit]:
        print(f"inspect[{row.get('provider')}]: {safe_text(row.get('title') or row.get('url'))[:90]}", flush=True)
        local_path = download_video(safe_text(row["url"]), out_dir, download_index)
        download_index += 1
        inspected_item = dict(row)
        inspected_item["downloaded"] = str(local_path) if local_path else ""
        inspected_item["matches"] = []
        if not local_path:
            inspected_item["inspect_error"] = "download_failed"
            inspected.append(inspected_item)
            continue

        matches = subtitle_matches(row, word=word, padding=padding)
        if not matches:
            matches = asr_matches(local_path, out_dir, word=word, model=asr_model, max_duration=asr_max_duration, padding=padding)
        matches = dedupe_matches(matches)
        inspected_item["matches"] = matches
        inspected.append(inspected_item)
        if not matches:
            continue

        source_title, source_year, source_english_title = source_title_from_video_title(safe_text(row.get("title")))
        if not source_title:
            source_title = safe_text(row.get("title"))[:28] or safe_text(row.get("provider"))
        for match in matches:
            segments.append(
                {
                    "source": str(local_path),
                    "remote_url": safe_text(row.get("url")),
                    "provider": safe_text(row.get("provider")),
                    "start": round(float(match["start"]), 3),
                    "end": round(float(match["end"]), 3),
                    "line": safe_text(match["line"]),
                    "source_subtitle": safe_text(match["source_subtitle"]),
                    "subtitle_context": safe_text(match["subtitle_context"]),
                    "evidence": safe_text(match["evidence"]),
                    "meta": f"《{source_title}》台词命中",
                    "match_kind": safe_text(match.get("match_kind")),
                    "source_title": source_title,
                    "source_year": source_year,
                    "source_english_title": source_english_title,
                }
            )
            if len(segments) >= segment_limit:
                break
        if len(segments) >= segment_limit:
            break

    return {
        "mode": "domestic_film_dialogue_strict",
        "word": word,
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source_note": f"{DOMESTIC_PROVIDER_NOTE} 严格要求字幕或本地 ASR 台词命中，不允许标题命中。",
        "segments": segments,
        "inspected_candidates": inspected,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--word", required=True, help="主题字，例如 酒/花/水；严格按台词中出现该字筛选")
    parser.add_argument(
        "--providers",
        default="bilibili,acfun",
        help="逗号分隔；默认国内 Bilibili+AcFun，可显式加 youtube 作为兜底",
    )
    parser.add_argument("--url", action="append", default=[], help="直接加入国内站点 URL，例如 B站/优酷/腾讯/爱奇艺/抖音/西瓜")
    parser.add_argument("--max-queries", type=int, default=6)
    parser.add_argument("--max-results", type=int, default=8)
    parser.add_argument("--inspect-limit", type=int, default=8)
    parser.add_argument("--segment-limit", type=int, default=4)
    parser.add_argument("--max-source-duration", type=float, default=240.0)
    parser.add_argument("--asr-max-duration", type=float, default=120.0)
    parser.add_argument("--asr-model", default="tiny")
    parser.add_argument("--padding", type=float, default=0.18)
    parser.add_argument("--no-film-filter", action="store_true", help="调试用：不做电影/片段候选过滤")
    parser.add_argument("--out-dir", type=Path, default=None)
    args = parser.parse_args()

    word = safe_text(args.word)[:1]
    if not word or not has_cjk(word):
        raise RuntimeError("--word 必须是一个中文主题字")

    providers = [item.strip().lower() for item in safe_text(args.providers).split(",") if item.strip()]
    run_id = f"{word}_{time.strftime('%Y%m%d_%H%M%S')}"
    out_dir = (args.out_dir or OUT_DIR / run_id).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    MANIFEST_DIR.mkdir(parents=True, exist_ok=True)

    rows, rejected_rows, provider_report = collect_rows(
        word=word,
        providers=providers,
        max_queries=max(1, args.max_queries),
        max_results=max(1, args.max_results),
        strict_film=not bool(args.no_film_filter),
        max_source_duration=max(0.0, args.max_source_duration),
        urls=[safe_text(url) for url in args.url if safe_text(url)],
    )
    (out_dir / "search_candidates.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out_dir / "rejected_candidates.json").write_text(
        json.dumps(rejected_rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (out_dir / "provider_report.json").write_text(json.dumps(provider_report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    manifest = build_manifest(
        rows,
        word=word,
        out_dir=out_dir,
        segment_limit=max(1, args.segment_limit),
        inspect_limit=max(1, args.inspect_limit),
        asr_model=safe_text(args.asr_model) or "tiny",
        asr_max_duration=max(8.0, args.asr_max_duration),
        padding=max(0.0, args.padding),
    )
    manifest["provider_report"] = provider_report
    manifest["rejected_candidates"] = rejected_rows[:100]
    manifest["rejected_count"] = len(rejected_rows)
    inspect_path = out_dir / "film_dialogue_inspection.json"
    inspect_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    manifest_path = MANIFEST_DIR / f"film_dialogue_{word}_{time.strftime('%Y%m%d_%H%M%S')}.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "manifest": str(manifest_path),
                "inspection": str(inspect_path),
                "out_dir": str(out_dir),
                "providers": providers,
                "candidate_count": len(rows),
                "rejected_count": len(rejected_rows),
                "inspected_count": len(manifest["inspected_candidates"]),
                "segment_count": len(manifest["segments"]),
                "match_kinds": sorted({safe_text(item.get("match_kind")) for item in manifest["segments"]}),
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
