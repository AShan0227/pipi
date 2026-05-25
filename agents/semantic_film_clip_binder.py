"""Compatibility wrapper for film_explainer semantic clip binding.

The public node name stays ``semantic_film_clip_binder`` because existing
profiles and tests already depend on it. The actual implementation now lives in
``film_auto_clip_selector`` so the film profile gets action-unit matching,
dedupe and rhythm checks without changing downstream contracts.
"""
from __future__ import annotations

import json
from pathlib import Path

from agents.film_auto_clip_selector import build_auto_clip_selection
from agents.film_clip_binder import build_clip_bindings as build_sequential_bindings
from core.film_schema import FilmClipBinding
from core.state import PipiState


def _run_dir(state: PipiState) -> Path:
    return state.to_run_dir(Path(state.config.get("data_dir", "./data")))


def build_semantic_bindings(state: PipiState) -> list[FilmClipBinding]:
    bindings, report = build_auto_clip_selection(state)
    state.story_package = dict(state.story_package or {})
    state.story_package["film_auto_clip_selection_report"] = report
    return bindings or build_sequential_bindings(state)


def run(state: PipiState) -> PipiState:
    bindings = build_semantic_bindings(state)
    if not bindings:
        state.add_error(agent="semantic_film_clip_binder", severity="error", message="没有可用的语义片段绑定")
        return state
    run_dir = _run_dir(state)
    path = run_dir / "clip_bindings.json"
    semantic_path = run_dir / "semantic_clip_bindings.json"
    report_path = run_dir / "auto_clip_selection_report.json"
    payload = [binding.model_dump() for binding in bindings]
    report = ((state.story_package or {}).get("film_auto_clip_selection_report") or {})
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    semantic_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    state.story_package = dict(state.story_package or {})
    state.story_package["film_clip_bindings"] = payload
    state.story_package["film_clip_bindings_path"] = str(path)
    state.story_package["film_semantic_clip_bindings_path"] = str(semantic_path)
    state.story_package["film_auto_clip_selection_report"] = report
    state.story_package["film_auto_clip_selection_report_path"] = str(report_path)
    state.add_decision(
        agent="semantic_film_clip_binder",
        decision_type="semantic_segment_to_film_clip_bindings",
        chosen={
            "bindings": len(bindings),
            "avg_match_score": round(sum(b.match_score for b in bindings) / max(1, len(bindings)), 4),
            "risk_flags": sorted({flag for binding in bindings for flag in binding.risk_flags}),
            "path": str(path),
            "report_path": str(report_path),
        },
        rationale="调用 film_auto_clip_selector：按 action-unit 语义、剧情阶段、爆点候选、去重和节奏校验反向匹配电影片段。",
        confidence=0.84,
    )
    return state
