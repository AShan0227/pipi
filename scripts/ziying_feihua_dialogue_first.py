#!/usr/bin/env python3
"""Dialogue-first collector for Ziying Feihua local montage tests.

This sidecar keeps the film/poetry workflow text-led:
1. Search candidate videos.
2. Inspect available subtitle/caption text first.
3. Keep only lines with timestamp evidence.
4. Download video only after a line match is found.

It does not touch PIPI's podcast pipeline or publishing state.
"""
from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import subprocess
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from poetry_montage_local_test import POEM_BANK, ROOT


OUT_DIR = ROOT / "data" / "poetry_montage" / "dialogue_first"
MANIFEST_DIR = ROOT / "data" / "poetry_montage" / "dialogue_manifests"
GOOD_TERMS = ("电影", "电视剧", "影视", "片段", "预告", "trailer", "official", "clip", "scene", "movie")
BAD_TERMS = (
    "解说",
    "reaction",
    "讲解",
    "教学",
    "朗读",
    "朗诵",
    "翻唱",
    "cover",
    "mv",
    "music video",
    "演唱会",
    "歌曲",
    "karaoke",
    "concert",
    "lyrics",
)
LANG_PRIORITY = (
    "zh-Hans",
    "zh-CN",
    "zh",
    "zh-Hant",
    "zh-TW",
    "en",
    "en-US",
)
ZH_LANGS = ("zh-Hans", "zh-CN", "zh", "zh-Hant", "zh-TW")
EN_LANGS = ("en", "en-US", "en-GB", "en-orig")


@dataclass
class Cue:
    start: float
    end: float
    text: str
    lang: str
    ext: str


@dataclass
class Target:
    search: str
    display: str
    source: str = "target"


CURATED_TARGETS: dict[str, list[Target]] = {
    "草": [
        Target("生如野草", "生如野草", "curated"),
        Target("不屈不挠", "不屈不挠", "curated"),
        Target("Grow strong", "生如野草", "curated_subtitle_alias"),
        Target("Never give up", "不屈不挠", "curated_subtitle_alias"),
        Target("野火烧不尽", "野火烧不尽", "curated"),
        Target("春风吹又生", "春风吹又生", "curated"),
        Target("草色遥看近却无", "草色遥看近却无", "curated"),
        Target("溪上青青草", "溪上青青草", "curated"),
        Target("芳草萋萋", "芳草萋萋", "curated"),
        Target("城春草木深", "城春草木深", "curated"),
    ],
    "花": [
        Target("花", "花", "curated_keyword"),
        Target("桃花", "桃花", "curated"),
        Target("花落去", "花落去", "curated"),
        Target("flower", "花", "curated_subtitle_alias"),
        Target("flowers", "花", "curated_subtitle_alias"),
        Target("blossom", "花开", "curated_subtitle_alias"),
        Target("peach blossom", "桃花", "curated_subtitle_alias"),
    ],
    "酒": [
        Target("对酒当歌", "对酒当歌", "curated"),
        Target("人生几何", "人生几何", "curated"),
        Target("何以解忧", "何以解忧", "curated"),
        Target("唯有杜康", "唯有杜康", "curated"),
        Target("一杯酒", "一杯酒", "curated"),
        Target("把酒问青天", "把酒问青天", "curated"),
        Target("wine", "酒", "curated_subtitle_alias"),
        Target("drink", "饮酒", "curated_subtitle_alias"),
        Target("toast", "举杯", "curated_subtitle_alias"),
        Target("drunk", "醉", "curated_subtitle_alias"),
        Target("liquor", "酒", "curated_subtitle_alias"),
    ],
    "水": [
        Target("黄河之水天上来", "黄河之水天上来", "curated"),
        Target("奔流到海不复回", "奔流到海不复回", "curated"),
        Target("大江东去", "大江东去", "curated"),
        Target("一江春水向东流", "一江春水向东流", "curated"),
        Target("清泉石上流", "清泉石上流", "curated"),
        Target("water", "水", "curated_subtitle_alias"),
        Target("river", "江河", "curated_subtitle_alias"),
        Target("sea", "海", "curated_subtitle_alias"),
        Target("ocean", "海", "curated_subtitle_alias"),
        Target("rain", "雨水", "curated_subtitle_alias"),
    ],
    "木": [
        Target("落木", "落木", "curated"),
        Target("松间", "松间", "curated"),
        Target("枫桥", "枫桥", "curated"),
    ],
}


def run(cmd: list[str], *, timeout: int = 300) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError(f"{cmd[0]} failed: {proc.stderr[-1400:] or proc.stdout[-1400:]}")
    return proc


def safe_text(value: Any) -> str:
    return str(value or "").strip()


def has_cjk(text: str) -> bool:
    return any("\u4e00" <= char <= "\u9fff" for char in str(text or ""))


def cjk_count(text: str) -> int:
    return sum(1 for char in str(text or "") if "\u4e00" <= char <= "\u9fff")


def source_title_from_video_title(title: str) -> tuple[str, str, str]:
    clean = re.sub(r"\s+", " ", safe_text(title))
    year_match = re.search(r"(19|20)\d{2}", clean)
    year = year_match.group(0) if year_match else ""

    bracket_match = re.search(r"《([^》]{2,40})》", clean)
    if bracket_match:
        raw_title = bracket_match.group(1).strip()
    else:
        raw_title = re.split(r"\s+\|\s+|｜| - | -- |——|：|:", clean, maxsplit=1)[0].strip()
    raw_title = re.sub(r"^(精彩CUT|CUT|EP\d+)\s*[!！:：-]*\s*", "", raw_title, flags=re.IGNORECASE)
    raw_title = re.sub(r"\s*\((?:19|20)\d{2}\)\s*", " ", raw_title).strip()
    raw_title = raw_title[:28].strip()

    english = ""
    if raw_title:
        english_match = re.search(r"[A-Za-z][A-Za-z0-9'’:,.\- ]{2,40}", raw_title)
        if english_match and any("\u4e00" <= char <= "\u9fff" for char in raw_title):
            english = english_match.group(0).strip()
            raw_title = raw_title.replace(english, "").strip()
    return raw_title, year, english


def normalize(text: str) -> str:
    text = html.unescape(str(text or "")).lower()
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"[\s\u200b\ufeff，。、“”‘’《》！!？?；;：:,.()（）\[\]【】\-—_]+", "", text)
    return text


def overlap_ratio(left: dict[str, Any], right: dict[str, Any]) -> float:
    left_start = float(left.get("start") or 0.0)
    left_end = float(left.get("end") or left_start)
    right_start = float(right.get("start") or 0.0)
    right_end = float(right.get("end") or right_start)
    overlap = max(0.0, min(left_end, right_end) - max(left_start, right_start))
    shortest = max(0.001, min(max(0.001, left_end - left_start), max(0.001, right_end - right_start)))
    return overlap / shortest


def target_matches(raw_target: str, normalized_target: str, raw_text: str, normalized_text: str) -> bool:
    target = safe_text(raw_target)
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9'’:\- ]*", target):
        words = [re.escape(part) for part in re.split(r"\s+", target.lower().strip()) if part]
        if not words:
            return False
        plain_text = html.unescape(raw_text).lower()
        plain_text = re.sub(r"<[^>]+>", " ", plain_text)
        pattern = r"(?<![a-z0-9])" + r"\s+".join(words) + r"(?![a-z0-9])"
        return re.search(pattern, plain_text) is not None
    return bool(normalized_target and normalized_target in normalized_text)


def parse_target(value: str) -> Target:
    if "=>" in value:
        search, display = value.split("=>", 1)
        return Target(search.strip(), display.strip() or search.strip(), "cli")
    return Target(value.strip(), value.strip(), "cli")


def build_targets(word: str, extra_targets: list[str], *, cjk_only: bool = False) -> list[Target]:
    targets: list[Target] = []
    targets.extend(CURATED_TARGETS.get(word, []))
    for poem in POEM_BANK.get(word) or []:
        line = safe_text(poem.get("line"))
        if line:
            targets.append(Target(line, line, f"{poem.get('author')}《{poem.get('title')}》"))
            fragments = re.split(r"[，。；;！？!?]", line)
            for fragment in fragments:
                fragment = fragment.strip()
                if len(fragment) >= 4:
                    targets.append(Target(fragment, fragment, f"{poem.get('author')}《{poem.get('title')}》"))
    targets.extend(parse_target(item) for item in extra_targets if item.strip())
    deduped: list[Target] = []
    seen: set[tuple[str, str]] = set()
    for target in targets:
        if cjk_only and not has_cjk(target.search):
            continue
        key = (normalize(target.search), normalize(target.display))
        if not key[0] or key in seen:
            continue
        seen.add(key)
        deduped.append(target)
    return deduped


def build_queries(word: str, targets: list[Target], limit: int, *, prefer_chinese: bool = False) -> list[str]:
    queries: list[str] = []
    for target in targets:
        if len(normalize(target.search)) < 2:
            continue
        if prefer_chinese:
            if not has_cjk(target.search):
                continue
            queries.extend(
                [
                    f"{target.search} 电影 片段",
                    f"{target.search} 影视 台词",
                    f"{target.search} 电视剧 片段",
                    f"{target.search} 中文片段",
                    f"{target.search} 古装 片段",
                ]
            )
        else:
            queries.extend(
                [
                    f"{target.search} 电影 片段",
                    f"{target.search} 影视 台词",
                    f"{target.search} trailer clip",
                ]
            )
    if prefer_chinese:
        queries.extend([f"{word} 影视 台词", f"{word} 电影 片段", f"{word} 中文影视片段"])
    else:
        queries.extend([f"{word} 影视 台词", f"{word} 电影 片段"])
    deduped: list[str] = []
    seen: set[str] = set()
    for query in queries:
        if query in seen:
            continue
        seen.add(query)
        deduped.append(query)
        if len(deduped) >= limit:
            break
    return deduped


def candidate_url(row: dict[str, Any]) -> str:
    url = safe_text(row.get("webpage_url") or row.get("url"))
    video_id = safe_text(row.get("id"))
    if url.startswith("http"):
        return url
    if video_id:
        return f"https://www.youtube.com/watch?v={video_id}"
    return ""


def search_ytdlp(query: str, max_results: int) -> list[dict[str, Any]]:
    proc = run(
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
        timeout=150,
    )
    rows: list[dict[str, Any]] = []
    for line in proc.stdout.splitlines():
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        if payload.get("_type") != "playlist":
            rows.append(payload)
    return rows


def score_search_row(row: dict[str, Any], query: str, *, prefer_chinese: bool = False) -> int:
    raw_title = safe_text(row.get("title"))
    raw_channel = safe_text(row.get("channel") or row.get("uploader"))
    title = normalize(raw_title)
    text = normalize(" ".join([raw_title, raw_channel, query]))
    score = 0
    for term in GOOD_TERMS:
        if normalize(term) in text:
            score += 4
    for term in BAD_TERMS:
        if normalize(term) in text:
            score -= 8
    if title and normalize(query).split("电影", 1)[0] in title:
        score += 6
    if prefer_chinese:
        if has_cjk(raw_title):
            score += 12 + min(cjk_count(raw_title), 16)
        else:
            score -= 14
        if has_cjk(raw_channel):
            score += 4
        if any(term in raw_title for term in ("官方", "片段", "预告", "剪辑", "影视", "电影", "电视剧")):
            score += 6
    return score


def collect_search_rows(
    queries: list[str],
    max_results: int,
    *,
    prefer_chinese: bool = False,
    chinese_title_only: bool = False,
    max_source_duration: float = 0.0,
) -> list[dict[str, Any]]:
    by_url: dict[str, dict[str, Any]] = {}
    for query in queries:
        for row in search_ytdlp(query, max_results):
            url = candidate_url(row)
            if not url:
                continue
            if chinese_title_only and not has_cjk(safe_text(row.get("title"))):
                continue
            try:
                duration_value = float(row.get("duration") or 0.0)
            except (TypeError, ValueError):
                duration_value = 0.0
            if max_source_duration > 0 and duration_value > max_source_duration:
                continue
            scored = {
                "url": url,
                "id": safe_text(row.get("id")),
                "title": safe_text(row.get("title")),
                "channel": safe_text(row.get("channel") or row.get("uploader")),
                "duration": row.get("duration"),
                "query": query,
                "search_score": score_search_row(row, query, prefer_chinese=prefer_chinese),
            }
            old = by_url.get(url)
            if old is None or int(scored["search_score"]) > int(old.get("search_score") or 0):
                by_url[url] = scored
    return sorted(by_url.values(), key=lambda item: int(item.get("search_score") or 0), reverse=True)


def fetch_metadata(url: str) -> dict[str, Any] | None:
    proc = subprocess.run(
        ["yt-dlp", "--socket-timeout", "20", "-J", "--no-playlist", url],
        capture_output=True,
        text=True,
        timeout=70,
    )
    if proc.returncode != 0:
        return None
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        return None


def caption_entries(metadata: dict[str, Any], *, include_auto: bool, language: str) -> list[dict[str, Any]]:
    if language == "zh":
        lang_priority = ZH_LANGS
    elif language == "en":
        lang_priority = EN_LANGS
    else:
        lang_priority = LANG_PRIORITY + tuple(lang for lang in EN_LANGS if lang not in LANG_PRIORITY)
    allowed_langs = set(lang_priority)

    def lang_allowed(lang: str) -> bool:
        if lang in allowed_langs:
            return True
        if language == "zh":
            return lang.startswith("zh")
        if language == "en":
            return lang.startswith("en")
        return lang.startswith("zh") or lang.startswith("en")

    buckets: list[tuple[str, dict[str, Any]]] = []
    for lang, entries in (metadata.get("subtitles") or {}).items():
        if not lang_allowed(str(lang)):
            continue
        for entry in entries or []:
            buckets.append((lang, dict(entry, automatic=False)))
    if include_auto:
        for lang, entries in (metadata.get("automatic_captions") or {}).items():
            if not lang_allowed(str(lang)):
                continue
            for entry in entries or []:
                buckets.append((lang, dict(entry, automatic=True)))

    def rank(item: tuple[str, dict[str, Any]]) -> tuple[int, int]:
        lang, entry = item
        try:
            lang_rank = lang_priority.index(lang)
        except ValueError:
            lang_rank = 99
        ext = safe_text(entry.get("ext"))
        ext_rank = 0 if ext in {"srt", "vtt"} else 5
        return (lang_rank, ext_rank)

    result: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for lang, entry in sorted(buckets, key=rank):
        url = safe_text(entry.get("url"))
        ext = safe_text(entry.get("ext"))
        if not url or ext not in {"srt", "vtt"}:
            continue
        key = (lang, url)
        if key in seen:
            continue
        seen.add(key)
        entry["lang"] = lang
        result.append(entry)
    return result


def read_url(url: str) -> str:
    proc = subprocess.run(
        [
            "curl",
            "-L",
            "--silent",
            "--show-error",
            "--connect-timeout",
            "10",
            "--max-time",
            "25",
            "-A",
            "Mozilla/5.0",
            url,
        ],
        capture_output=True,
        timeout=35,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.decode("utf-8", errors="replace")[-400:] or "caption download failed")
    return proc.stdout.decode("utf-8", errors="replace")


def parse_timecode(value: str) -> float:
    value = value.replace(",", ".").strip()
    parts = value.split(":")
    if len(parts) == 2:
        minutes, seconds = parts
        return int(minutes) * 60 + float(seconds)
    if len(parts) == 3:
        hours, minutes, seconds = parts
        return int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    raise ValueError(value)


def clean_caption_text(text: str) -> str:
    text = html.unescape(text)
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"\{[^}]+\}", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def parse_captions(text: str, *, lang: str, ext: str) -> list[Cue]:
    cues: list[Cue] = []
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    index = 0
    stamp = re.compile(
        r"(?P<start>(?:\d{2}:)?\d{2}:\d{2}[,.]\d{1,3})\s+-->\s+"
        r"(?P<end>(?:\d{2}:)?\d{2}:\d{2}[,.]\d{1,3})"
    )
    while index < len(lines):
        match = stamp.search(lines[index])
        if not match:
            index += 1
            continue
        start = parse_timecode(match.group("start"))
        end = parse_timecode(match.group("end"))
        index += 1
        body: list[str] = []
        while index < len(lines) and lines[index].strip():
            if stamp.search(lines[index]):
                break
            body.append(lines[index])
            index += 1
        text_value = clean_caption_text(" ".join(body))
        if text_value and end > start:
            cues.append(Cue(start=start, end=end, text=text_value, lang=lang, ext=ext))
    return cues


def match_targets(cues: list[Cue], targets: list[Target], *, padding: float) -> list[dict[str, Any]]:
    matches: list[dict[str, Any]] = []
    normalized_targets = [(normalize(target.search), target) for target in targets if len(normalize(target.search)) >= 2]
    for idx, cue in enumerate(cues):
        context_cues = cues[max(0, idx - 1) : min(len(cues), idx + 2)]
        context = " ".join(item.text for item in context_cues)
        norm_cue = normalize(cue.text)
        norm_context = normalize(context)
        for norm_target, target in normalized_targets:
            if not norm_target:
                continue
            if target_matches(target.search, norm_target, cue.text, norm_cue):
                start = cue.start
                end = cue.end
                source_subtitle = cue.text
                match_kind = "cue"
                score = len(norm_target) + 100
            elif target_matches(target.search, norm_target, context, norm_context):
                start = context_cues[0].start
                end = context_cues[-1].end
                source_subtitle = context
                match_kind = "context"
                score = len(norm_target)
            else:
                continue
            matches.append(
                {
                    "start": max(0.0, start - padding),
                    "end": end + padding,
                    "line": target.display,
                    "source_subtitle": source_subtitle,
                    "subtitle_context": context,
                    "target_search": target.search,
                    "target_source": target.source,
                    "subtitle_lang": cue.lang,
                    "subtitle_ext": cue.ext,
                    "match_kind": match_kind,
                    "match_score": score,
                }
            )
            break
    matches.sort(key=lambda item: (-int(item["match_score"]), float(item["start"])))
    deduped: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for item in matches:
        key = (normalize(item["line"]), normalize(item["target_search"]), normalize(item.get("source_subtitle")))
        if key in seen:
            continue
        seen.add(key)
        deduped.append(item)
    return deduped


def inspect_candidate(
    row: dict[str, Any],
    targets: list[Target],
    *,
    include_auto: bool,
    padding: float,
    language: str,
    title_fallback: bool,
) -> dict[str, Any]:
    url = safe_text(row["url"])
    metadata = fetch_metadata(url)
    inspected = dict(row)
    inspected["matches"] = []
    if not metadata:
        inspected["inspect_error"] = "metadata_unavailable"
        return inspected
    inspected["title"] = safe_text(metadata.get("title") or row.get("title"))
    inspected["duration"] = metadata.get("duration") or row.get("duration")
    inspected["webpage_url"] = safe_text(metadata.get("webpage_url") or url)
    inspected["subtitles_checked"] = []
    for entry in caption_entries(metadata, include_auto=include_auto, language=language):
        caption_url = safe_text(entry.get("url"))
        try:
            caption_text = read_url(caption_url)
        except Exception as exc:
            inspected.setdefault("subtitle_errors", []).append({"lang": entry.get("lang"), "error": str(exc)})
            continue
        cues = parse_captions(caption_text, lang=safe_text(entry.get("lang")), ext=safe_text(entry.get("ext")))
        inspected["subtitles_checked"].append(
            {"lang": entry.get("lang"), "ext": entry.get("ext"), "automatic": bool(entry.get("automatic")), "cue_count": len(cues)}
        )
        matches = match_targets(cues, targets, padding=padding)
        if matches:
            for match in matches:
                match["evidence"] = (
                    f"{'自动字幕' if entry.get('automatic') else '官方字幕'} "
                    f"{entry.get('lang')} {match['start']:.2f}-{match['end']:.2f}; "
                    f"命中 {match['target_search']!r}"
                )
            inspected["matches"].extend(matches)
    if title_fallback and not inspected["matches"]:
        title_text = safe_text(inspected.get("title") or row.get("title"))
        norm_title = normalize(title_text)
        duration = float(inspected.get("duration") or 0.0)
        fallback_start = 1.0 if duration == 0.0 or duration >= 9.0 else 0.0
        fallback_end = min(duration if duration > 0.0 else fallback_start + 8.0, fallback_start + 8.0)
        if fallback_end - fallback_start < 4.0:
            fallback_end = fallback_start + 4.0
        for target in targets:
            if not has_cjk(target.search):
                continue
            norm_target = normalize(target.search)
            if norm_target and norm_target in norm_title:
                inspected["matches"].append(
                    {
                        "start": fallback_start,
                        "end": fallback_end,
                        "line": target.display,
                        "source_subtitle": title_text,
                        "subtitle_context": title_text,
                        "target_search": target.search,
                        "target_source": target.source,
                        "subtitle_lang": "title",
                        "subtitle_ext": "title",
                        "match_kind": "title",
                        "match_score": 30 + len(norm_target),
                        "evidence": f"中文标题命中 {fallback_start:.2f}-{fallback_end:.2f}; 命中 {target.search!r}",
                    }
                )
                break
    sorted_matches = sorted(inspected["matches"], key=lambda item: (-int(item["match_score"]), float(item["start"])))
    deduped: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for match in sorted_matches:
        key = (normalize(match.get("line")), normalize(match.get("target_search")), normalize(match.get("source_subtitle")))
        if key in seen:
            continue
        if any(normalize(match.get("line")) == normalize(old.get("line")) and overlap_ratio(match, old) > 0.45 for old in deduped):
            continue
        seen.add(key)
        deduped.append(match)
    inspected["matches"] = deduped
    return inspected


def download_video(url: str, out_dir: Path, index: int) -> Path | None:
    out_dir.mkdir(parents=True, exist_ok=True)
    template = str(out_dir / f"clip_{index:02d}_%(id)s.%(ext)s")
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
    files = sorted(out_dir.glob(f"clip_{index:02d}_*.mp4"))
    return files[-1].resolve() if files else None


def manifest_from_matches(
    inspected: list[dict[str, Any]],
    *,
    word: str,
    download: bool,
    out_dir: Path,
    limit_segments: int,
) -> dict[str, Any]:
    segments: list[dict[str, Any]] = []
    downloaded: dict[str, Path] = {}
    download_index = 0
    for item in inspected:
        matches = list(item.get("matches") or [])
        if not matches:
            continue
        source_url = safe_text(item.get("webpage_url") or item.get("url"))
        local_path: Path | None = None
        if download:
            local_path = downloaded.get(source_url)
            if local_path is None:
                local_path = download_video(source_url, out_dir, download_index)
                download_index += 1
                if local_path is not None:
                    downloaded[source_url] = local_path
        for match in matches:
            source_value = str(local_path) if local_path else source_url
            source_title, source_year, source_english_title = source_title_from_video_title(safe_text(item.get("title")))
            meta_title = source_title or safe_text(item.get("title"))[:28]
            segments.append(
                {
                    "source": source_value,
                    "remote_url": source_url,
                    "start": round(float(match["start"]), 3),
                    "end": round(float(match["end"]), 3),
                    "line": safe_text(match["line"]),
                    "source_subtitle": safe_text(match["source_subtitle"]),
                    "subtitle_context": safe_text(match["subtitle_context"]),
                    "evidence": safe_text(match["evidence"]),
                    "meta": f"《{meta_title}》{'标题命中' if match.get('match_kind') == 'title' else '字幕命中'}",
                    "match_kind": safe_text(match.get("match_kind")),
                    "source_title": source_title,
                    "source_year": source_year,
                    "source_english_title": source_english_title,
                }
            )
            if len(segments) >= limit_segments:
                break
        if len(segments) >= limit_segments:
            break
    return {
        "mode": "dialogue_first_search",
        "word": word,
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source_note": "先检索字幕/台词，命中后才下载或引用视频；用于本地测试，不代表商用授权。",
        "segments": segments,
        "inspected_candidates": inspected,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--word", default="草", help="主题字，例如 草/花/木")
    parser.add_argument("--target", action="append", default=[], help="额外目标；可用 '字幕=>展示文案' 映射")
    parser.add_argument("--url", action="append", default=[], help="直接检查指定视频 URL，不走搜索")
    parser.add_argument("--max-queries", type=int, default=8)
    parser.add_argument("--max-results", type=int, default=5)
    parser.add_argument("--inspect-limit", type=int, default=8)
    parser.add_argument("--segment-limit", type=int, default=4)
    parser.add_argument("--max-source-duration", type=float, default=900.0, help="跳过过长源视频，避免整集下载；0 表示不限制")
    parser.add_argument("--padding", type=float, default=0.18)
    parser.add_argument("--language", choices=("zh", "en", "any"), default="zh", help="字幕语言；字影飞花默认只用中文字幕")
    parser.add_argument("--prefer-chinese", action=argparse.BooleanOptionalAction, default=True, help="搜索排序优先中文标题/中文频道")
    parser.add_argument("--chinese-title-only", action="store_true", help="搜索结果只保留中文标题视频")
    parser.add_argument("--include-english-aliases", action="store_true", help="中文模式下也允许 wine/water 等英文别名命中")
    parser.add_argument("--include-auto", action="store_true", help="允许使用自动字幕作为候选证据")
    parser.add_argument("--title-fallback", action="store_true", help="没有可读字幕时，允许用中文标题命中生成本地测试素材")
    parser.add_argument("--download", action="store_true", help="命中后下载视频并写可直接剪辑的 manifest")
    parser.add_argument("--out-dir", type=Path, default=None)
    args = parser.parse_args()

    word = safe_text(args.word)[:1] or "草"
    targets = build_targets(word, args.target, cjk_only=(args.language == "zh" and not args.include_english_aliases))
    run_id = f"{word}_{time.strftime('%Y%m%d_%H%M%S')}"
    out_dir = (args.out_dir or OUT_DIR / run_id).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    MANIFEST_DIR.mkdir(parents=True, exist_ok=True)

    if args.url:
        rows = [
            {"url": url, "webpage_url": url, "title": "", "query": "direct_url", "search_score": 99}
            for url in args.url
        ]
    else:
        queries = build_queries(word, targets, args.max_queries, prefer_chinese=bool(args.prefer_chinese))
        rows = collect_search_rows(
            queries,
            args.max_results,
            prefer_chinese=bool(args.prefer_chinese),
            chinese_title_only=bool(args.chinese_title_only),
            max_source_duration=max(0.0, args.max_source_duration),
        )
        (out_dir / "search_queries.json").write_text(json.dumps(queries, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (out_dir / "search_candidates.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    inspected: list[dict[str, Any]] = []
    for row in rows[: max(1, args.inspect_limit)]:
        print(f"inspect: {safe_text(row.get('title') or row.get('url'))[:90]}", flush=True)
        inspected.append(
            inspect_candidate(
                row,
                targets,
                include_auto=args.include_auto,
                padding=max(0.0, args.padding),
                language=args.language,
                title_fallback=bool(args.title_fallback),
            )
        )

    manifest = manifest_from_matches(
        inspected,
        word=word,
        download=bool(args.download),
        out_dir=out_dir,
        limit_segments=max(1, args.segment_limit),
    )
    inspect_path = out_dir / "dialogue_first_inspection.json"
    inspect_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    manifest_path = MANIFEST_DIR / f"dialogue_first_{word}_{time.strftime('%Y%m%d_%H%M%S')}.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "manifest": str(manifest_path),
                "inspection": str(inspect_path),
                "out_dir": str(out_dir),
                "target_count": len(targets),
                "candidate_count": len(rows),
                "inspected_count": len(inspected),
                "segment_count": len(manifest["segments"]),
                "download": bool(args.download),
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
