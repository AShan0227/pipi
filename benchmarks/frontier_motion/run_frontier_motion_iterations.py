"""Run PIPI full-chain iterations for icon-led editorial motion quality.

This benchmark is intentionally reference-inspired rather than a clone check.
It scores whether PIPI uses the short-video motion grammar the user wants:
brand/icon stages, evidence stages, compare boards, metric hits, glitch turns,
short labels, and actual motion-layer rendering.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from collections import Counter
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT_DIR = ROOT / "benchmarks" / "frontier_motion" / "results"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cli import _configure_run_timeouts
from core.decision_trace import export_trace
from core.state import PipiState
from core.studio import Studio
from quality.scorecard import score_state, write_scorecard


FRONTIER_PRESETS = {
    "brand_cover_collision",
    "hero_logo_stage",
    "mascot_bubble_commentary",
    "source_stage_highlight",
    "brand_compare_board",
    "metric_icon_hit",
    "glitch_turn_cut",
    "terminal_type_run",
    "takeaway_asset_stack",
}

TARGET_BRIEFS = [
    "围绕 DeepSeek、Claude Code、OpenAI 的 AI 工具对比，做一条差评前沿部风格的科技评论短视频：要有图标主视觉、来源证据、观点反转和结论。",
    "讲最近 AI 编程工具的争议：DeepSeek、Claude Code、Cursor、GitHub Copilot 谁更值得大学生本地部署使用，强调对比和证据。",
    "用科技评论口吻讲一个 AI 产品更新：开场要像产品 logo 舞台，中段有官方来源截图，结尾有明确判断。",
    "做一条 AI 模型/工具横评短视频，要求开场强冲击、品牌图标对撞、对比板、关键数字和故障式观点转场。",
]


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


def _contact_sheet(video: str | Path | None, out_path: Path) -> str:
    if not video or not Path(video).exists():
        return ""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(video),
        "-vf",
        "fps=1/4,scale=270:-1,tile=4x3",
        "-frames:v",
        "1",
        str(out_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return str(out_path) if proc.returncode == 0 and out_path.exists() else ""


def _weighted_text_len(text: str) -> float:
    total = 0.0
    for ch in str(text or ""):
        if "\u4e00" <= ch <= "\u9fff":
            total += 1.0
        elif ch.isdigit():
            total += 0.55
        elif ch.isspace():
            total += 0.25
        else:
            total += 0.62
    return total


def _frontier_motion_score(state: PipiState) -> dict[str, Any]:
    shots = list(state.storyboard.shots if state.storyboard else [])
    preset_counts: Counter[str] = Counter()
    component_counts: Counter[str] = Counter()
    layer_type_counts: Counter[str] = Counter()
    screen_text_lengths: list[float] = []
    motion_layered = 0
    for shot in shots:
        spec = shot.motion_spec or {}
        if not isinstance(spec, dict):
            continue
        preset = str(spec.get("preset") or "")
        component = str(spec.get("component") or "")
        if preset:
            preset_counts[preset] += 1
        if component:
            component_counts[component] += 1
        for layer in spec.get("asset_layers") or []:
            if isinstance(layer, dict):
                layer_type_counts[str(layer.get("type") or "")] += 1
                if layer.get("text"):
                    screen_text_lengths.append(_weighted_text_len(str(layer.get("text"))))

    for decision in state.decisions:
        if decision.decision_type == "motion_layer_applied":
            motion_layered += 1

    total = max(len(shots), 1)
    frontier_count = sum(count for preset, count in preset_counts.items() if preset in FRONTIER_PRESETS)
    text_ok = not screen_text_lengths or sum(1 for n in screen_text_lengths if n <= 12) / len(screen_text_lengths)
    style_points = 0.0
    style_points += min(frontier_count / max(total * 0.62, 1), 1.0) * 28
    style_points += min(layer_type_counts.get("brand_icon", 0) / 2, 1.0) * 14
    style_points += min(layer_type_counts.get("speech_bubble", 0) / 2, 1.0) * 12
    style_points += (1 if preset_counts.get("source_stage_highlight") else 0) * 10
    style_points += (1 if preset_counts.get("brand_compare_board") else 0) * 10
    style_points += (1 if preset_counts.get("metric_icon_hit") else 0) * 8
    style_points += (1 if preset_counts.get("glitch_turn_cut") or preset_counts.get("mascot_bubble_commentary") else 0) * 8
    style_points += min(motion_layered / total, 1.0) * 6
    style_points += float(text_ok) * 4

    gaps: list[str] = []
    if not preset_counts.get("brand_cover_collision"):
        gaps.append("开场缺少品牌/图标舞台。")
    if layer_type_counts.get("brand_icon", 0) < 2:
        gaps.append("品牌图标卡不足，画面会退回普通素材或文字卡。")
    if not preset_counts.get("source_stage_highlight"):
        gaps.append("缺少来源证据舞台，科技评论可信度不够。")
    if not preset_counts.get("brand_compare_board"):
        gaps.append("缺少产品对比板，难形成前沿部式横评画面。")
    if not preset_counts.get("metric_icon_hit"):
        gaps.append("关键数字没有形成视觉冲击。")
    if not (preset_counts.get("glitch_turn_cut") or preset_counts.get("mascot_bubble_commentary")):
        gaps.append("观点反转缺少故障/气泡式节奏标点。")
    if motion_layered == 0:
        gaps.append("MotionSpec 没有实际应用到成片素材。")
    elif motion_layered < total:
        gaps.append(f"MotionSpec 只应用到 {motion_layered}/{total} 个镜头。")

    return {
        "frontier_motion_score": round(min(style_points, 100.0), 2),
        "frontier_preset_count": frontier_count,
        "preset_counts": dict(preset_counts),
        "component_counts": dict(component_counts),
        "layer_type_counts": dict(layer_type_counts),
        "motion_layered": motion_layered,
        "short_label_ratio": round(float(text_ok), 3),
        "gaps": gaps,
    }


def _row_from_state(state: PipiState, elapsed: float, out_dir: Path) -> dict[str, Any]:
    artifacts_dir = out_dir / "artifacts" / state.run_id
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    scorecard_path = write_scorecard(state, artifacts_dir / "scorecard.json")
    trace_path = export_trace(state, artifacts_dir)
    state_path = artifacts_dir / "state_final.json"
    state_path.write_text(state.model_dump_json(indent=2), encoding="utf-8")
    copied_video = _safe_copy(state.render_output.video_path if state.render_output else None, artifacts_dir)
    contact_path = _contact_sheet(copied_video, artifacts_dir / "contact_sheet.jpg")
    card = score_state(state)
    frontier = _frontier_motion_score(state)
    return {
        "run_id": state.run_id,
        "ok": card.get("score", 0) >= 80 and not state.errors and frontier["frontier_motion_score"] >= 70,
        "elapsed_seconds": round(elapsed, 2),
        "video_path": copied_video,
        "contact_sheet": contact_path,
        "state_path": str(state_path),
        "trace_path": str(trace_path),
        "scorecard_path": str(scorecard_path),
        "score": card.get("score", 0),
        "grade": card.get("grade"),
        "issues": card.get("issues", []),
        "errors": [err.model_dump(mode="json") for err in state.errors[:8]],
        "frontier_motion": frontier,
    }


def _failure_row(run_id: str, exc: BaseException, elapsed: float) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "ok": False,
        "elapsed_seconds": round(elapsed, 2),
        "score": 0,
        "grade": "F",
        "issues": [f"{type(exc).__name__}: {exc}"],
        "errors": [],
        "frontier_motion": {"frontier_motion_score": 0, "gaps": ["完整链路失败，先修复异常。"]},
    }


def _write_summary(rows: list[dict[str, Any]], path: Path) -> None:
    scores = [float((row.get("frontier_motion") or {}).get("frontier_motion_score") or 0) for row in rows]
    gaps: Counter[str] = Counter()
    presets: Counter[str] = Counter()
    for row in rows:
        fm = row.get("frontier_motion") or {}
        gaps.update(fm.get("gaps") or [])
        presets.update(fm.get("preset_counts") or {})
    payload = {
        "total": len(rows),
        "ok": sum(1 for row in rows if row.get("ok")),
        "failed": sum(1 for row in rows if not row.get("ok")),
        "frontier_score_min": round(min(scores), 2) if scores else 0,
        "frontier_score_avg": round(sum(scores) / len(scores), 2) if scores else 0,
        "frontier_score_max": round(max(scores), 2) if scores else 0,
        "gap_counts": dict(gaps.most_common(20)),
        "preset_totals": dict(presets),
        "failed_run_ids": [row.get("run_id") for row in rows if not row.get("ok")],
        "updated_at": datetime.now().isoformat(timespec="seconds"),
    }
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def _prepare_env(args: argparse.Namespace) -> dict[str, str]:
    profile = _configure_run_timeouts(quick=args.quick, llm_timeout=args.llm_timeout)
    os.environ.setdefault("PIPI_OPENAI_MAX_ATTEMPTS", "1")
    os.environ.setdefault("PIPI_CODEX_CLI_MAX_ATTEMPTS", "1")
    os.environ.setdefault("PIPI_LLM_ROUTE_CIRCUIT_BREAKER", "1")
    os.environ.setdefault("PIPI_WHISPER_LOCAL_ONLY", "1")
    os.environ["PIPI_PIPELINE_PROFILE"] = args.profile
    os.environ["PIPI_MOTION_RENDERER_PROVIDER"] = args.motion_provider
    if args.quick:
        os.environ["PIPI_AUDIENCE_TIMEOUT_SECONDS"] = os.getenv("PIPI_FRONTIER_AUDIENCE_TIMEOUT_SECONDS", "1")
    return profile


def main() -> int:
    parser = argparse.ArgumentParser(description="Run frontier-editorial motion quality iterations.")
    parser.add_argument("--count", type=int, default=20)
    parser.add_argument("--length", type=int, default=75)
    parser.add_argument("--aspect", default="portrait")
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--llm-timeout", type=int, default=45)
    parser.add_argument("--run-timeout", type=int, default=1200)
    parser.add_argument("--profile", default="experimental")
    parser.add_argument("--motion-provider", default="revideo")
    parser.add_argument("--out-dir", type=Path, default=None)
    parser.add_argument("--prefix", default=None)
    parser.add_argument("--brief", default=None)
    parser.add_argument("--full-material-index", action="store_true", help="Keep expensive scene detection and broader video indexing enabled.")
    args = parser.parse_args()

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = (args.out_dir or DEFAULT_OUT_DIR / f"frontier20_{stamp}").resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = out_dir / "runs.jsonl"
    summary_path = out_dir / "summary.json"
    profile = _prepare_env(args)
    (out_dir / "env_profile.json").write_text(json.dumps(profile, indent=2, ensure_ascii=False), encoding="utf-8")

    studio = Studio(ROOT)
    studio.set_profile(args.profile)
    rows: list[dict[str, Any]] = []
    for index in range(1, args.count + 1):
        run_id = f"{args.prefix or 'run_frontier_motion'}_{stamp}_{index:02d}"
        brief = args.brief or TARGET_BRIEFS[(index - 1) % len(TARGET_BRIEFS)]
        started = time.time()
        try:
            state = studio.make_state(user_brief=brief, aspect=args.aspect, length=args.length, dialogue_mode=None)
            state.run_id = run_id
            if not args.full_material_index:
                scout_cfg = state.config.setdefault("material_scout", {})
                scout_cfg["enabled"] = True
                scout_cfg["fetch_articles"] = False
                scout_cfg["prefetch_screenshots"] = True
                scout_cfg["source_video_discovery"] = False
                scout_cfg["download_source_videos"] = False
                scout_cfg["open_media"] = False
                scout_cfg["fallback_open_video"] = False
                scout_cfg["download_open_videos"] = False
                scout_cfg["stock_video_search"] = False
                scout_cfg["precheck_video_queries"] = False
                scout_cfg["download_video_query_candidates"] = False
                scout_cfg["max_source_urls"] = min(int(scout_cfg.get("max_source_urls", 10)), 4)
                scout_cfg["max_prefetch_screenshots"] = min(int(scout_cfg.get("max_prefetch_screenshots", 7)), 3)
                scout_cfg["max_source_video_pages"] = min(int(scout_cfg.get("max_source_video_pages", 6)), 2)
                scout_cfg["max_source_videos"] = min(int(scout_cfg.get("max_source_videos", 6)), 2)
                scout_cfg["max_open_media_queries"] = min(int(scout_cfg.get("max_open_media_queries", 8)), 3)
                scout_cfg["max_open_video_downloads"] = min(int(scout_cfg.get("max_open_video_downloads", 6)), 1)
                scout_cfg["max_video_query_downloads"] = min(int(scout_cfg.get("max_video_query_downloads", 3)), 1)
                index_cfg = state.config.setdefault("material_indexer", {})
                index_cfg["scene_detect_enabled"] = False
                index_cfg["action_unit_motion_score_enabled"] = False
                index_cfg["clip_embedding_enabled"] = False
                index_cfg["chroma_enabled"] = False
                index_cfg["max_clips_per_video"] = min(int(index_cfg.get("max_clips_per_video", 10)), 3)
                state.config.setdefault("material_memory", {})["chroma_enabled"] = False
                curator_cfg = state.config.setdefault("material_curator", {})
                curator_cfg["clip_embedding_match"] = False
                curator_cfg["material_memory_recall"] = False
                backfill_cfg = state.config.setdefault("material_backfill", {})
                backfill_cfg["enabled"] = False
                backfill_cfg["max_requests"] = min(int(backfill_cfg.get("max_requests", 6)), 2)
                backfill_cfg["max_source_urls_per_request"] = min(int(backfill_cfg.get("max_source_urls_per_request", 2)), 1)
                backfill_cfg["max_screenshots_per_request"] = min(int(backfill_cfg.get("max_screenshots_per_request", 2)), 1)
                backfill_cfg["max_open_queries_per_request"] = min(int(backfill_cfg.get("max_open_queries_per_request", 2)), 1)
                backfill_cfg["download_open_videos"] = False
                state.config.setdefault("audience_simulation", {})["enabled"] = False
            state.config.setdefault("output", {}).setdefault("motion_renderer", {})["provider"] = args.motion_provider
            state.config.setdefault("output", {}).setdefault("motion_renderer", {})["enabled"] = True
            state.config.setdefault("output", {}).setdefault("motion_renderer", {})["apply_to_existing_material"] = True
            with _time_limit(args.run_timeout):
                result = studio.run(state)
            row = _row_from_state(result, time.time() - started, out_dir)
        except Exception as exc:  # noqa: BLE001
            row = _failure_row(run_id, exc, time.time() - started)
        rows.append(row)
        with jsonl_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
        _write_summary(rows, summary_path)
        fm = row.get("frontier_motion") or {}
        print(
            f"[{index}/{args.count}] score={row.get('score')} "
            f"frontier={fm.get('frontier_motion_score')} "
            f"motion_layered={fm.get('motion_layered')} "
            f"ok={row.get('ok')} run_id={run_id}",
            flush=True,
        )
        if fm.get("gaps"):
            print(f"  gaps: {fm.get('gaps')[:3]}", flush=True)

    _write_summary(rows, summary_path)
    print(summary_path)
    return 0 if all(row.get("ok") for row in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
