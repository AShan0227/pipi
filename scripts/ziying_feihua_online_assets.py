#!/usr/bin/env python3
"""Collect online candidate clips for Ziying Feihua local montage tests.

This script is intentionally separate from the main PIPI podcast pipeline. It
searches public video indexes with yt-dlp, downloads a small local test pool,
and writes a manifest so the final render can report exactly what it used.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from poetry_montage_local_test import POEM_BANK, ROOT


ONLINE_DIR = ROOT / "data" / "poetry_montage" / "online_sources"
GOOD_TERMS = ("电影", "电视剧", "影视", "片段", "预告", "trailer", "official", "cut", "clip", "scene", "drama", "movie", "古装")
BAD_TERMS = ("校草", "儿歌", "兒歌", "朗诵", "朗讀", "朗读", "赏析", "賞析", "讲解", "教學", "教学", "脱口秀", "reaction", "music by")
CURATED_QUERIES: dict[str, list[dict[str, Any]]] = {
    "草": [
        {
            "query": "银河补习班 教育主题预告片",
            "line": "天街小雨润如酥，草色遥看近却无。",
            "poem": "韩愈《早春呈水部张十八员外》",
            "boost_terms": ["银河补习班", "lookingup", "looking up"],
        },
        {
            "query": "八角笼中 电影 预告片",
            "line": "离离原上草，一岁一枯荣。",
            "poem": "白居易《赋得古原草送别》",
            "boost_terms": ["八角笼中", "never say never"],
        },
    ]
}


def run(cmd: list[str], *, timeout: int = 300) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError(f"{cmd[0]} failed: {proc.stderr[-1200:] or proc.stdout[-1200:]}")
    return proc


def safe_text(value: Any) -> str:
    return str(value or "").strip()


def normalize(text: str) -> str:
    return re.sub(r"\s+", "", text.lower())


def line_terms(line: str) -> list[str]:
    clean = re.sub(r"[，。、“”《》！!？?；;：:\s]", "", line)
    terms = [clean]
    if len(clean) >= 6:
        terms.extend([clean[:5], clean[-5:]])
    return list(dict.fromkeys(term for term in terms if term))


def build_queries(word: str, max_queries: int) -> list[dict[str, str]]:
    poems = POEM_BANK.get(word) or POEM_BANK["花"]
    queries: list[dict[str, Any]] = list(CURATED_QUERIES.get(word, []))
    for poem in poems:
        terms = line_terms(poem["line"])
        anchors = [terms[0], *terms[1:3], poem["title"]]
        for anchor in anchors:
            queries.append(
                {
                    "query": f"{anchor} 影视 片段",
                    "line": poem["line"],
                    "poem": f"{poem['author']}《{poem['title']}》",
                }
            )
            queries.append(
                {
                    "query": f"{anchor} 电影 电视剧",
                    "line": poem["line"],
                    "poem": f"{poem['author']}《{poem['title']}》",
                }
            )
    deduped: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in queries:
        if item["query"] in seen:
            continue
        seen.add(item["query"])
        deduped.append(item)
        if len(deduped) >= max_queries:
            break
    return deduped


def search_ytdlp(query: str, max_results: int) -> list[dict[str, Any]]:
    proc = run(
        [
            "yt-dlp",
            "--no-warnings",
            "--flat-playlist",
            "--playlist-end",
            str(max_results),
            "--dump-json",
            f"ytsearch{max_results}:{query}",
        ],
        timeout=120,
    )
    rows: list[dict[str, Any]] = []
    for line in proc.stdout.splitlines():
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        if payload.get("_type") == "playlist":
            continue
        rows.append(payload)
    return rows


def candidate_url(row: dict[str, Any]) -> str:
    url = safe_text(row.get("webpage_url") or row.get("url"))
    video_id = safe_text(row.get("id"))
    if url.startswith("http"):
        return url
    if video_id:
        return f"https://www.youtube.com/watch?v={video_id}"
    return ""


def score_candidate(row: dict[str, Any], query_meta: dict[str, Any]) -> tuple[int, list[str]]:
    title = safe_text(row.get("title"))
    text = normalize(" ".join([title, safe_text(row.get("description")), safe_text(row.get("channel"))]))
    score = 0
    reasons: list[str] = []
    for term in query_meta.get("boost_terms") or []:
        if normalize(str(term)) in text:
            score += 8
            reasons.append(f"boost:{term}")
            break
    for term in line_terms(query_meta["line"]):
        if normalize(term) in text:
            score += 8 if len(term) > 6 else 4
            reasons.append(f"matched:{term}")
            break
    for term in GOOD_TERMS:
        if term.lower() in text:
            score += 3
            reasons.append(f"good:{term}")
            break
    for term in BAD_TERMS:
        if term.lower() in text:
            score -= 7
            reasons.append(f"bad:{term}")
    duration = row.get("duration")
    if isinstance(duration, (int, float)):
        if 20 <= duration <= 900:
            score += 2
            reasons.append("duration_ok")
        elif duration > 2400:
            score -= 3
            reasons.append("duration_long")
    if not title:
        score -= 5
    return score, reasons


def collect_candidates(word: str, max_queries: int, max_results: int) -> list[dict[str, Any]]:
    candidates: dict[str, dict[str, Any]] = {}
    for query_meta in build_queries(word, max_queries):
        for row in search_ytdlp(query_meta["query"], max_results):
            url = candidate_url(row)
            if not url:
                continue
            score, reasons = score_candidate(row, query_meta)
            existing = candidates.get(url)
            candidate = {
                "url": url,
                "id": safe_text(row.get("id")),
                "title": safe_text(row.get("title")),
                "channel": safe_text(row.get("channel") or row.get("uploader")),
                "duration": row.get("duration"),
                "query": query_meta["query"],
                "poem_line": query_meta["line"],
                "poem": query_meta["poem"],
                "score": score,
                "reasons": reasons,
            }
            if existing is None or score > int(existing.get("score") or 0):
                candidates[url] = candidate
    return sorted(candidates.values(), key=lambda item: int(item.get("score") or 0), reverse=True)


def select_diverse(candidates: list[dict[str, Any]], *, limit: int, min_score: int) -> list[dict[str, Any]]:
    eligible = [item for item in candidates if int(item.get("score") or 0) >= min_score]
    pool = eligible or candidates
    selected: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    seen_queries: set[str] = set()
    for item in pool:
        query = safe_text(item.get("query"))
        url = safe_text(item.get("url"))
        if not url or url in seen_urls or query in seen_queries:
            continue
        selected.append(item)
        seen_urls.add(url)
        seen_queries.add(query)
        if len(selected) >= limit:
            return selected
    for item in pool:
        url = safe_text(item.get("url"))
        if not url or url in seen_urls:
            continue
        selected.append(item)
        seen_urls.add(url)
        if len(selected) >= limit:
            break
    return selected


def download_candidate(candidate: dict[str, Any], out_dir: Path, index: int) -> dict[str, Any] | None:
    before = set(out_dir.glob(f"clip_{index:02d}_*"))
    output_template = str(out_dir / f"clip_{index:02d}_%(id)s.%(ext)s")
    cmd = [
        "yt-dlp",
        "--no-playlist",
        "-f",
        "bv*[height<=720]+ba/b[height<=720]/best[height<=720]/best",
        "--merge-output-format",
        "mp4",
        "-o",
        output_template,
        str(candidate["url"]),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if proc.returncode != 0:
        failed = dict(candidate)
        failed["download_error"] = proc.stderr[-1200:] or proc.stdout[-1200:]
        return failed
    after = set(out_dir.glob(f"clip_{index:02d}_*"))
    new_files = sorted(after - before)
    if not new_files:
        new_files = sorted(out_dir.glob(f"clip_{index:02d}_*.mp4"))
    if not new_files:
        failed = dict(candidate)
        failed["download_error"] = "yt-dlp finished but no output file was found"
        return failed
    downloaded = dict(candidate)
    downloaded["local_path"] = str(new_files[0].resolve())
    return downloaded


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--word", default="草", help="飞花令关键字，例如 草/花/木")
    parser.add_argument("--limit", type=int, default=4, help="最多下载多少个候选视频")
    parser.add_argument("--max-queries", type=int, default=8, help="最多展开多少个诗句检索式")
    parser.add_argument("--max-results", type=int, default=6, help="每个检索式最多取多少条搜索结果")
    parser.add_argument("--min-score", type=int, default=3, help="候选下载最低分；本地测试可调低")
    parser.add_argument("--out-dir", type=Path, default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if not shutil.which("yt-dlp"):
        raise RuntimeError("yt-dlp is required for online candidate collection.")

    word = str(args.word or "草")[:1]
    out_dir = (args.out_dir or ONLINE_DIR / f"{word}_{time.strftime('%Y%m%d_%H%M%S')}").resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    candidates = collect_candidates(word, max_queries=max(1, args.max_queries), max_results=max(1, args.max_results))
    selected = select_diverse(candidates, limit=max(1, args.limit), min_score=args.min_score)

    manifest: dict[str, Any] = {
        "word": word,
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "mode": "local_test_not_for_publication",
        "selection_note": "Search-result match only; publishing/commercial rights and in-video line verification are not cleared.",
        "candidates": candidates,
        "selected": selected,
        "downloads": [],
    }
    (out_dir / "source_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.dry_run:
        print(json.dumps({"out_dir": str(out_dir), "selected": selected}, ensure_ascii=False, indent=2))
        return

    downloads: list[dict[str, Any]] = []
    for index, candidate in enumerate(selected):
        result = download_candidate(candidate, out_dir, index)
        if result:
            downloads.append(result)

    manifest["downloads"] = downloads
    manifest["downloaded_files"] = [item["local_path"] for item in downloads if item.get("local_path")]
    (out_dir / "source_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"out_dir": str(out_dir), "downloaded_files": manifest["downloaded_files"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
