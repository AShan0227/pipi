"""Run Pipi's fixed AI-news benchmark repeatedly and collect quality regressions."""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any


BENCH_DIR = Path(__file__).resolve().parent
ROOT = BENCH_DIR.parents[1]
DEFAULT_PROMPT = BENCH_DIR / "prompts" / "ai_news_20260506.json"
DEFAULT_OUT_DIR = BENCH_DIR / "results" / "stress"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from benchmarks.video_ab.run_pipi_ai_news import render
from core.state import PipiState
from core.visual_spec import parse_visual_spec
from quality.scorecard import score_state


def _url_from_prompt(text: str | None) -> str:
    import re

    match = re.search(r"https?://[^\s'\"<>]+", text or "")
    return match.group(0) if match else ""


def _state_path(run_id: str) -> Path:
    return ROOT / "data" / "runs" / run_id / "state_vision_critic.json"


def _inspect_state(run_id: str, output_path: Path | None, elapsed: float) -> dict[str, Any]:
    path = _state_path(run_id)
    result: dict[str, Any] = {
        "run_id": run_id,
        "elapsed_seconds": round(elapsed, 2),
        "state_path": str(path),
        "output_path": str(output_path) if output_path else "",
        "ok": False,
    }
    if not path.exists():
        result["issues"] = ["missing state_vision_critic.json"]
        return result

    state = PipiState.model_validate_json(path.read_text(encoding="utf-8"))
    card = score_state(state)
    sb = state.storyboard
    shots = list(sb.shots if sb else [])
    source_urls = [_url_from_prompt(shot.visual_prompt) for shot in shots if shot.visual_engine == "screenshot"]
    repeated_urls = sorted(url for url, count in Counter(source_urls).items() if url and count > 1)

    code_titles: list[str] = []
    component_counts: Counter[str] = Counter()
    for shot in shots:
        if shot.visual_engine != "code_video":
            continue
        spec = parse_visual_spec(shot.visual_prompt)
        if spec:
            code_titles.append(spec.title)
            component_counts[spec.component] += 1
        elif shot.caption_overlay:
            code_titles.append(shot.caption_overlay)

    consecutive_titles: list[str] = []
    for before, after in zip(code_titles, code_titles[1:]):
        if before and before == after:
            consecutive_titles.append(before)

    not_ready = [
        {"shot_id": shot.shot_id, "engine": shot.visual_engine, "status": shot.asset_status}
        for shot in shots
        if not str(shot.asset_status).startswith("ready")
    ]

    output_exists = bool(output_path and output_path.exists())
    output_size_mb = round(output_path.stat().st_size / 1_048_576, 2) if output_exists and output_path else 0.0
    issues = list(card.get("issues", []))
    if repeated_urls:
        issues.append(f"重复 screenshot URL: {len(repeated_urls)}")
    if consecutive_titles:
        issues.append(f"连续重复 code_video 标题: {len(consecutive_titles)}")
    if not_ready:
        issues.append(f"{len(not_ready)} 个 shot asset_status 非 ready")
    if not output_exists:
        issues.append("output mp4 missing")
    if state.errors:
        issues.append(f"state.errors={len(state.errors)}")

    result.update(
        {
            "ok": not issues and card.get("score", 0) >= 90,
            "issues": issues,
            "scorecard": card,
            "engine_counts": card.get("metrics", {}).get("engine_counts", {}),
            "component_counts": dict(component_counts),
            "repeated_source_urls": repeated_urls,
            "consecutive_code_titles": consecutive_titles,
            "not_ready_assets": not_ready,
            "state_error_count": len(state.errors),
            "state_errors": [err.model_dump() for err in state.errors[:5]],
            "output_exists": output_exists,
            "output_size_mb": output_size_mb,
        }
    )
    return result


def _write_summary(rows: list[dict[str, Any]], path: Path) -> None:
    failures = [row for row in rows if not row.get("ok")]
    score_values = [row.get("scorecard", {}).get("score", 0) for row in rows if row.get("scorecard")]
    engine_totals: Counter[str] = Counter()
    component_totals: Counter[str] = Counter()
    issue_totals: Counter[str] = Counter()
    for row in rows:
        engine_totals.update(row.get("engine_counts", {}))
        component_totals.update(row.get("component_counts", {}))
        issue_totals.update(row.get("issues", []))

    summary = {
        "total": len(rows),
        "ok": sum(1 for row in rows if row.get("ok")),
        "failed": len(failures),
        "score_min": min(score_values) if score_values else 0,
        "score_avg": round(sum(score_values) / len(score_values), 2) if score_values else 0,
        "score_max": max(score_values) if score_values else 0,
        "engine_totals": dict(engine_totals),
        "component_totals": dict(component_totals),
        "issue_totals": dict(issue_totals),
        "failed_run_ids": [row.get("run_id") for row in failures],
        "updated_at": datetime.now().isoformat(timespec="seconds"),
    }
    path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Pipi AI-news benchmark repeatedly.")
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--prompt", type=Path, default=DEFAULT_PROMPT)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--prefix", default=f"run_20260506_stress_{datetime.now().strftime('%Y%m%d_%H%M%S')}")
    parser.add_argument("--start", type=int, default=1)
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = args.out_dir / "runs.jsonl"
    summary_path = args.out_dir / "summary.json"
    rows: list[dict[str, Any]] = []

    for offset in range(args.count):
        index = args.start + offset
        run_id = f"{args.prefix}_{index:03d}"
        started = time.time()
        output_path: Path | None = None
        try:
            output_path = render(args.prompt, run_id)
            row = _inspect_state(run_id, output_path, time.time() - started)
        except Exception as exc:
            row = {
                "run_id": run_id,
                "elapsed_seconds": round(time.time() - started, 2),
                "ok": False,
                "issues": [f"exception: {type(exc).__name__}: {exc}"],
                "state_path": str(_state_path(run_id)),
                "output_path": str(output_path) if output_path else "",
            }

        rows.append(row)
        with jsonl_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        _write_summary(rows, summary_path)
        status = "OK" if row.get("ok") else "ISSUE"
        score = row.get("scorecard", {}).get("score", "-")
        print(f"[{index}/{args.start + args.count - 1}] {status} score={score} run_id={run_id} issues={row.get('issues', [])}", flush=True)

    _write_summary(rows, summary_path)
    print(summary_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
