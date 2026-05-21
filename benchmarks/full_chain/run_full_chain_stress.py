"""Run PIPI's real end-to-end Studio pipeline repeatedly.

This is intentionally different from the fixed video_ab benchmark: it starts at
Studio.make_state(), lets scout/material/director/voice/render/publisher all run,
then writes a per-run scorecard and a compact aggregate summary.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import sys
import time
from collections import Counter
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT_DIR = ROOT / "benchmarks" / "full_chain" / "results"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cli import _configure_run_timeouts
from core.decision_trace import export_trace
from core.material_readiness import summarize_material_readiness
from core.state import PipiState
from core.studio import Studio
from quality.scorecard import score_state, write_scorecard


class RunTimeout(RuntimeError):
    pass


@contextmanager
def _time_limit(seconds: int | None) -> Iterator[None]:
    if not seconds or seconds <= 0:
        yield
        return

    def _raise_timeout(signum, frame):  # noqa: ANN001
        raise RunTimeout(f"run timed out after {seconds}s")

    previous = signal.signal(signal.SIGALRM, _raise_timeout)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


def _safe_copy(src: str | Path | None, dst_dir: Path) -> str:
    if not src:
        return ""
    path = Path(src)
    if not path.exists():
        return ""
    dst_dir.mkdir(parents=True, exist_ok=True)
    target = dst_dir / path.name
    if path.resolve() != target.resolve():
        shutil.copy2(path, target)
    return str(target)


def _fallback_count(state: PipiState) -> int:
    return sum(
        1
        for decision in state.decisions
        if decision.decision_type == "llm_fallback"
        or str(decision.chosen).find("fallback:") >= 0
    )


def _visual_engine_counts(state: PipiState) -> dict[str, int]:
    counts: Counter[str] = Counter()
    if state.storyboard:
        for shot in state.storyboard.shots:
            counts[shot.visual_engine] += 1
    return dict(counts)


def _row_from_state(state: PipiState, elapsed: float, out_dir: Path) -> dict[str, Any]:
    run_dir = ROOT / "data" / "runs" / state.run_id
    artifacts_dir = out_dir / "artifacts" / state.run_id
    scorecard_path = write_scorecard(state, artifacts_dir / "scorecard.json")
    trace_path = export_trace(state, artifacts_dir)
    state_path = artifacts_dir / "state_final.json"
    state_path.write_text(state.model_dump_json(indent=2), encoding="utf-8")

    copied_video = _safe_copy(state.render_output.video_path if state.render_output else None, artifacts_dir)
    copied_subtitle = _safe_copy(state.render_output.subtitle_path if state.render_output else None, artifacts_dir)
    card = score_state(state)
    readiness = summarize_material_readiness(state)
    costs = {
        "total_yuan": round(state.total_yuan_spent(), 4),
        "llm_fallback_count": _fallback_count(state),
    }
    return {
        "run_id": state.run_id,
        "ok": card.get("score", 0) >= 85 and not state.errors,
        "elapsed_seconds": round(elapsed, 2),
        "phase": state.current_phase,
        "video_path": copied_video,
        "subtitle_path": copied_subtitle,
        "run_dir": str(run_dir),
        "state_path": str(state_path),
        "trace_path": str(trace_path),
        "scorecard_path": str(scorecard_path),
        "score": card.get("score", 0),
        "grade": card.get("grade"),
        "issues": card.get("issues", []),
        "recommendations": card.get("recommendations", []),
        "metrics": card.get("metrics", {}),
        "material_readiness": readiness,
        "visual_engine_counts": _visual_engine_counts(state),
        "error_count": len(state.errors),
        "errors": [err.model_dump(mode="json") for err in state.errors[:8]],
        "costs": costs,
    }


def _failure_row(run_id: str, exc: BaseException, elapsed: float) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "ok": False,
        "elapsed_seconds": round(elapsed, 2),
        "phase": "exception",
        "score": 0,
        "grade": "F",
        "issues": [f"{type(exc).__name__}: {exc}"],
        "recommendations": ["先修复导致完整链路中断的异常，再继续质量压测。"],
        "metrics": {},
        "material_readiness": {},
        "visual_engine_counts": {},
        "error_count": 1,
        "errors": [],
    }


def _write_summary(rows: list[dict[str, Any]], path: Path) -> None:
    issue_counts: Counter[str] = Counter()
    recommendation_counts: Counter[str] = Counter()
    engine_counts: Counter[str] = Counter()
    material_totals: Counter[str] = Counter()
    scores: list[int] = []
    fallback_total = 0
    for row in rows:
        scores.append(int(row.get("score") or 0))
        issue_counts.update(row.get("issues", []))
        recommendation_counts.update(row.get("recommendations", []))
        engine_counts.update(row.get("visual_engine_counts", {}))
        summary = row.get("material_readiness", {})
        if isinstance(summary, dict):
            for key in ["ready_visual_assets", "ready_videos", "ready_screenshots", "animation_data"]:
                material_totals[key] += int(summary.get(key) or 0)
        fallback_total += int((row.get("costs") or {}).get("llm_fallback_count") or 0)

    payload = {
        "total": len(rows),
        "ok": sum(1 for row in rows if row.get("ok")),
        "failed": sum(1 for row in rows if not row.get("ok")),
        "score_min": min(scores) if scores else 0,
        "score_avg": round(sum(scores) / len(scores), 2) if scores else 0,
        "score_max": max(scores) if scores else 0,
        "llm_fallback_total": fallback_total,
        "issue_counts": dict(issue_counts.most_common(20)),
        "recommendation_counts": dict(recommendation_counts.most_common(20)),
        "visual_engine_totals": dict(engine_counts),
        "material_totals": dict(material_totals),
        "failed_run_ids": [row.get("run_id") for row in rows if not row.get("ok")],
        "updated_at": datetime.now().isoformat(timespec="seconds"),
    }
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def _prepare_env(args: argparse.Namespace) -> dict[str, str]:
    profile = _configure_run_timeouts(quick=args.quick, llm_timeout=args.llm_timeout)
    os.environ.setdefault("PIPI_OPENAI_MAX_ATTEMPTS", "1")
    os.environ.setdefault("PIPI_CODEX_CLI_MAX_ATTEMPTS", "1")
    os.environ.setdefault("PIPI_LLM_ROUTE_CIRCUIT_BREAKER", "1")
    os.environ["PIPI_LLM_ROUTE_COOLDOWN_SECONDS"] = str(args.route_cooldown)
    os.environ.setdefault("PIPI_FULL_CHAIN_STRESS", "1")
    os.environ.setdefault("PIPI_WHISPER_LOCAL_ONLY", "1")
    return profile


def main() -> int:
    parser = argparse.ArgumentParser(description="Run real PIPI full-chain stress tests.")
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--brief", default="今日 AI 大事：抓真实信息和素材，生成一条有观点的 PIPI 播客短视频")
    parser.add_argument("--length", type=int, default=120)
    parser.add_argument("--aspect", default="portrait")
    parser.add_argument("--duo", action="store_true")
    parser.add_argument("--quick", action="store_true", help="Use short LLM timeouts.")
    parser.add_argument("--llm-timeout", type=int, default=45)
    parser.add_argument("--run-timeout", type=int, default=900)
    parser.add_argument("--route-cooldown", type=int, default=180)
    parser.add_argument("--no-fallback-mode", action="store_true")
    parser.add_argument("--out-dir", type=Path, default=None)
    parser.add_argument("--prefix", default=None)
    args = parser.parse_args()

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = (args.out_dir or DEFAULT_OUT_DIR / f"full10_{stamp}").resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = out_dir / "runs.jsonl"
    summary_path = out_dir / "summary.json"
    profile = _prepare_env(args)
    (out_dir / "env_profile.json").write_text(json.dumps(profile, indent=2, ensure_ascii=False), encoding="utf-8")

    studio = Studio(ROOT)
    rows: list[dict[str, Any]] = []
    for index in range(1, args.count + 1):
        run_id = f"{args.prefix or 'run_full_chain'}_{stamp}_{index:02d}"
        started = time.time()
        try:
            state = studio.make_state(
                user_brief=args.brief,
                aspect=args.aspect,
                length=args.length,
                dialogue_mode="duo" if args.duo else None,
            )
            state.run_id = run_id
            if args.no_fallback_mode:
                state.config.setdefault("pipeline", {})["no_fallback_mode"] = True
                state.config.setdefault("material_gate", {})["block_on_fail"] = True
            with _time_limit(args.run_timeout):
                result = studio.run(state)
            row = _row_from_state(result, time.time() - started, out_dir)
        except Exception as exc:  # noqa: BLE001 - benchmark must record failures
            row = _failure_row(run_id, exc, time.time() - started)

        rows.append(row)
        with jsonl_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
        _write_summary(rows, summary_path)
        status = "OK" if row.get("ok") else "ISSUE"
        print(
            f"[{index}/{args.count}] {status} score={row.get('score')} "
            f"elapsed={row.get('elapsed_seconds')}s run_id={run_id} "
            f"issues={row.get('issues', [])[:3]}",
            flush=True,
        )

    _write_summary(rows, summary_path)
    print(summary_path)
    return 0 if all(row.get("ok") for row in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
