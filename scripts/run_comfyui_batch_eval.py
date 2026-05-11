"""Run a 5-theme full-pipeline eval with optional ComfyUI slots.

This is a practical batch harness for Pipi development. It runs the normal
Studio graph end to end, records video paths and diagnostics, and enables
ComfyUI only when a server and workflow are actually available.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import time
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

import sys

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from apis.comfyui_client import ComfyUIClient
from core.material_readiness import summarize_material_readiness
from core.studio import Studio
from telemetry import configure as configure_log


DEFAULT_TOPICS = [
    "0507 AI 大事：模型发布、论文、开源项目和监管动态，做成一条有观点的短视频",
    "AI 模型排行榜和基准测试变化：哪些数字值得讲，哪些榜单可能误导",
    "AI 编程工具与开发者工作流：从代码助手到自动化软件工程",
    "AI 视频生成与多模态创作工具：真实产品进展、素材和创作流程变化",
    "AI 安全、监管与企业落地：政府测试、企业部署和商业化信号",
]


def _configure_timeouts(*, quick: bool, llm_timeout: int | None = None) -> None:
    if llm_timeout is not None:
        os.environ["PIPI_OPENAI_TIMEOUT_SECONDS"] = str(max(3, llm_timeout))
    elif quick:
        # 8s is useful for stress tests, but too harsh for quality comparison:
        # it turns most creative nodes into deterministic fallback. Keep quick
        # mode faster than formal runs while still giving DeepSeek room to answer.
        os.environ["PIPI_OPENAI_TIMEOUT_SECONDS"] = os.getenv("PIPI_QUICK_LLM_TIMEOUT_SECONDS", "20")
        os.environ["PIPI_AUDIENCE_TIMEOUT_SECONDS"] = os.getenv("PIPI_QUICK_AUDIENCE_TIMEOUT_SECONDS", "20")
    else:
        os.environ["PIPI_OPENAI_TIMEOUT_SECONDS"] = os.getenv("PIPI_FORMAL_LLM_TIMEOUT_SECONDS", "60")
        os.environ.setdefault("PIPI_AUDIENCE_TIMEOUT_SECONDS", "45")
    os.environ.setdefault("PIPI_OPENAI_MAX_ATTEMPTS", "1")


def _comfyui_can_run(base_url: str, workflow_path: Path, *, wait_seconds: float = 0) -> tuple[bool, str]:
    if not workflow_path.exists():
        return False, f"workflow missing: {workflow_path}"
    client = ComfyUIClient(base_url, timeout=3)
    deadline = time.time() + max(0.0, wait_seconds)
    attempts = 0
    while True:
        attempts += 1
        if client.is_available():
            return True, f"available after {attempts} check(s)"
        if time.time() >= deadline:
            return False, f"server unavailable: {base_url}"
        time.sleep(1.0)


def _tighten_config(cfg: dict[str, Any], *, quick: bool) -> None:
    cfg.setdefault("expression", {})
    cfg["expression"]["visual_concurrency"] = 1 if quick else 2
    cfg.setdefault("material_scout", {})
    cfg["material_scout"]["max_source_urls"] = 4 if quick else 10
    cfg["material_scout"]["max_prefetch_screenshots"] = 2 if quick else 7
    cfg["material_scout"]["max_open_media"] = 3 if quick else 16
    cfg["material_scout"]["max_open_video_downloads"] = 1 if quick else 6
    cfg["material_scout"]["max_video_queries"] = 1 if quick else 7
    cfg["material_scout"]["video_query_timeout_seconds"] = 10 if quick else 20
    cfg.setdefault("material_backfill", {})
    cfg["material_backfill"]["max_requests"] = 1 if quick else 6
    cfg["material_backfill"]["max_open_video_downloads"] = 1 if quick else 2
    cfg["material_backfill"]["video_query_timeout_seconds"] = 8 if quick else 15
    cfg.setdefault("material_indexer", {})
    cfg["material_indexer"]["max_clips_per_video"] = 3 if quick else 10


def _summarize_state(state) -> dict[str, Any]:
    shots = state.storyboard.shots if state.storyboard else []
    assets = state.material_pack.assets if state.material_pack else []
    decisions = state.decisions or []
    readiness = summarize_material_readiness(state)
    comfy_decisions = [
        decision
        for decision in decisions
        if decision.agent == "visual.comfyui" or "comfy" in str(decision.chosen).lower()
    ]
    return {
        "run_id": state.run_id,
        "phase": state.current_phase,
        "video_path": state.render_output.video_path if state.render_output else "",
        "duration": state.render_output.duration if state.render_output else 0,
        "resolution": list(state.render_output.resolution) if state.render_output else [],
        "errors": [
            {"agent": err.agent, "severity": err.severity, "message": err.message}
            for err in state.errors[:12]
        ],
        "error_count": len(state.errors),
        "engines": dict(Counter(shot.visual_engine for shot in shots)),
        "asset_status": dict(Counter(shot.asset_status for shot in shots)),
        "material_assets": dict(Counter(asset.kind for asset in assets)),
        "ready_material_assets": readiness["by_ready_visual_kind"],
        "candidate_video_queries": readiness["candidate_video_queries"],
        "material_readiness": readiness,
        "comfyui_decisions": len(comfy_decisions),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--quick", action="store_true", help="Use short LLM timeouts and smaller material budgets.")
    parser.add_argument("--length", type=int, default=45, help="Target seconds per video.")
    parser.add_argument("--max-runs", type=int, default=5)
    parser.add_argument("--llm-timeout", type=int, default=None, help="Override LLM timeout seconds.")
    parser.add_argument(
        "--no-fallback-mode",
        action="store_true",
        help="Disable deterministic fallbacks so formal test failures are visible.",
    )
    parser.add_argument(
        "--topic",
        action="append",
        default=[],
        help="Run one custom topic. Can be passed multiple times.",
    )
    parser.add_argument("--enable-comfyui", action="store_true")
    parser.add_argument("--comfyui-url", default="http://127.0.0.1:8188")
    parser.add_argument("--wait-comfyui-seconds", type=float, default=20.0)
    parser.add_argument(
        "--workflow",
        default=str(ROOT / "config" / "comfyui_workflows" / "empty_image_api.json"),
        help="ComfyUI API workflow JSON. The bundled one is a no-model smoke workflow.",
    )
    parser.add_argument("--out", default=str(ROOT / "data" / "batches" / "comfyui_batch_eval.json"))
    args = parser.parse_args()

    configure_log()
    _configure_timeouts(quick=args.quick, llm_timeout=args.llm_timeout)
    workflow_path = Path(args.workflow).expanduser().resolve()
    comfy_ok, comfy_reason = _comfyui_can_run(
        args.comfyui_url,
        workflow_path,
        wait_seconds=args.wait_comfyui_seconds if args.enable_comfyui else 0,
    )
    enable_comfy = bool(args.enable_comfyui and comfy_ok)

    studio = Studio(ROOT)
    results: list[dict[str, Any]] = []
    topics = args.topic or DEFAULT_TOPICS[: max(1, args.max_runs)]
    topics = topics[: max(1, args.max_runs)]
    started = time.time()

    print(f"ComfyUI: {'enabled' if enable_comfy else 'disabled'} ({comfy_reason})")
    for idx, topic in enumerate(topics, start=1):
        print(f"\n[{idx}/{len(topics)}] {topic}")
        state = studio.make_state(
            user_brief=topic,
            aspect="portrait",
            length=args.length,
            dialogue_mode="single",
        )
        state.config = copy.deepcopy(state.config)
        _tighten_config(state.config, quick=args.quick)
        if args.no_fallback_mode:
            state.config.setdefault("pipeline", {})["no_fallback_mode"] = True
            state.config.setdefault("material_gate", {})["block_on_fail"] = True
        comfy_cfg = state.config.setdefault("visual_generation", {}).setdefault("comfyui", {})
        comfy_cfg["enabled"] = enable_comfy
        comfy_cfg["base_url"] = args.comfyui_url
        comfy_cfg["workflow_path"] = str(workflow_path)
        comfy_cfg["use_for_missing_material"] = enable_comfy
        comfy_cfg["max_shots_per_video"] = 1
        state = studio.run(state)
        summary = _summarize_state(state)
        summary["topic"] = topic
        summary["comfyui_enabled"] = enable_comfy
        results.append(summary)
        print(json.dumps(summary, ensure_ascii=False, indent=2)[:3000])

    report = {
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "elapsed_seconds": round(time.time() - started, 2),
        "quick": args.quick,
        "no_fallback_mode": args.no_fallback_mode,
        "length": args.length,
        "comfyui": {
            "requested": args.enable_comfyui,
            "enabled": enable_comfy,
            "reason": comfy_reason,
            "base_url": args.comfyui_url,
            "workflow_path": str(workflow_path),
        },
        "results": results,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nReport: {out}")


if __name__ == "__main__":
    main()
