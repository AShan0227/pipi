"""Rights and source-usage guard for film_explainer.

This is not legal advice. It is a production guard that records provenance and
blocks obvious over-use patterns before the render stage.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core.film_schema import FilmClipBinding, FilmIndex, FilmRightsReport
from core.state import PipiState


def _run_dir(state: PipiState) -> Path:
    return state.to_run_dir(Path(state.config.get("data_dir", "./data")))


def _film_cfg(state: PipiState) -> dict[str, Any]:
    return dict(((state.config or {}).get("film_explainer") or {}))


def _index_from_state(state: PipiState) -> FilmIndex | None:
    payload = ((state.story_package or {}).get("film_index") or {})
    if not isinstance(payload, dict) or not payload:
        return None
    return FilmIndex.model_validate(payload)


def _bindings_from_state(state: PipiState) -> list[FilmClipBinding]:
    rows = ((state.story_package or {}).get("film_clip_bindings") or [])
    return [FilmClipBinding.model_validate(row) for row in rows if isinstance(row, dict)]


def _single_clip_limit(binding: FilmClipBinding, cfg: dict[str, Any], default: float) -> float:
    flags = set(binding.risk_flags or [])
    if "complete_visual_beat" in flags:
        return max(default, float(cfg.get("max_visual_teaser_seconds", 42.0)))
    return default


def build_rights_report(state: PipiState) -> FilmRightsReport:
    cfg = _film_cfg(state)
    index = _index_from_state(state)
    bindings = _bindings_from_state(state)
    rights_policy = str(cfg.get("rights_policy") or (index.source.rights_policy if index else "personal_review"))
    total = sum(binding.duration for binding in bindings)
    max_single_seen = max((binding.duration for binding in bindings), default=0.0)
    source_runtime = float(index.source.duration if index else 0.0)
    max_single_allowed = float(cfg.get("max_single_clip_seconds", 8.0))
    max_total_ratio = float(cfg.get("max_total_source_ratio", 0.25))
    max_total_seconds = float(cfg.get("max_total_source_seconds", 90.0))
    max_continuous_seconds = float(cfg.get("max_continuous_source_seconds", max_single_allowed * 1.6))
    issues: list[dict[str, Any]] = []
    recommendations = [
        "只使用你拥有授权、可评论使用或可公开发布的本地片源。",
        "影视解说应保持旁白评论、重组和分析，不要让成片替代原片观看。",
        "商业发布前需要人工复核授权、平台规则和片段占比。",
    ]
    for binding in bindings:
        binding_limit = _single_clip_limit(binding, cfg, max_single_allowed)
        if binding.duration > binding_limit + 0.01:
            issues.append(
                {
                    "severity": "error",
                    "rule_id": "single_clip_too_long",
                    "binding_id": binding.binding_id,
                    "seconds": round(binding.duration, 2),
                    "limit": binding_limit,
                }
            )
    sorted_bindings = sorted(bindings, key=lambda item: (item.source_path, item.start, item.end))
    continuous_start = None
    continuous_end = None
    continuous_ids: list[str] = []
    previous_source = ""
    for binding in sorted_bindings:
        if (
            continuous_start is None
            or binding.source_path != previous_source
            or binding.start > float(continuous_end or 0.0) + 0.35
        ):
            if continuous_start is not None and continuous_end is not None:
                span = continuous_end - continuous_start
                if span > max_continuous_seconds + 0.01:
                    issues.append(
                        {
                            "severity": "warn",
                            "rule_id": "continuous_source_span_high",
                            "seconds": round(span, 2),
                            "limit": max_continuous_seconds,
                            "bindings": continuous_ids,
                        }
                    )
            continuous_start = binding.start
            continuous_end = binding.end
            continuous_ids = [binding.binding_id]
            previous_source = binding.source_path
        else:
            continuous_end = max(float(continuous_end or binding.end), binding.end)
            continuous_ids.append(binding.binding_id)
    if continuous_start is not None and continuous_end is not None:
        span = continuous_end - continuous_start
        if span > max_continuous_seconds + 0.01:
            issues.append(
                {
                    "severity": "warn",
                    "rule_id": "continuous_source_span_high",
                    "seconds": round(span, 2),
                    "limit": max_continuous_seconds,
                    "bindings": continuous_ids,
                }
            )
    scene_counts: dict[str, int] = {}
    for binding in bindings:
        key = binding.source_scene_id or binding.beat_id
        if key:
            scene_counts[key] = scene_counts.get(key, 0) + 1
    repeated = {key: count for key, count in scene_counts.items() if count >= int(cfg.get("max_same_scene_reuse_warn", 3))}
    if repeated:
        issues.append({"severity": "warn", "rule_id": "same_scene_reused", "scenes": repeated})
    if total > max_total_seconds + 0.01:
        issues.append(
            {
                "severity": "warn",
                "rule_id": "total_source_seconds_high",
                "seconds": round(total, 2),
                "limit": max_total_seconds,
            }
        )
    if source_runtime > 0 and total / source_runtime > max_total_ratio:
        issues.append(
            {
                "severity": "warn",
                "rule_id": "source_ratio_high",
                "ratio": round(total / source_runtime, 4),
                "limit": max_total_ratio,
            }
        )
    if rights_policy in {"", "unknown", "personal_review"}:
        issues.append(
            {
                "severity": "warn",
                "rule_id": "rights_need_human_review",
                "rights_policy": rights_policy or "unknown",
            }
        )
    status = "blocked" if any(issue.get("severity") == "error" for issue in issues) else "review_required"
    if not issues and rights_policy in {"authorized", "public_domain", "licensed"}:
        status = "pass"
    return FilmRightsReport(
        status=status,
        rights_policy=rights_policy,
        total_source_seconds=round(total, 3),
        max_single_clip_seconds=round(max_single_seen, 3),
        source_runtime_seconds=round(source_runtime, 3),
        issues=issues,
        recommendations=recommendations,
    )


def run(state: PipiState) -> PipiState:
    report = build_rights_report(state)
    run_dir = _run_dir(state)
    path = run_dir / "rights_manifest.json"
    path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    state.story_package = dict(state.story_package or {})
    state.story_package["film_rights_manifest"] = report.model_dump()
    state.story_package["film_rights_manifest_path"] = str(path)
    fail_on_error = bool(_film_cfg(state).get("fail_on_rights_error", True))
    for issue in report.issues:
        severity = str(issue.get("severity") or "warning")
        state.add_error(
            agent="film_rights_guard",
            severity="error" if severity == "error" and fail_on_error else "warning",
            message=json.dumps(issue, ensure_ascii=False),
        )
    state.add_decision(
        agent="film_rights_guard",
        decision_type="film_rights_manifest",
        chosen={**report.model_dump(), "path": str(path)},
        rationale="影视 profile 必须把片源授权、单片段长度和总引用量显式落盘，供发布前人工复核。",
        confidence=0.72 if report.status != "blocked" else 0.35,
    )
    return state
