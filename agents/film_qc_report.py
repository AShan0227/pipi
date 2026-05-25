"""QC report for film_explainer outputs."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from core.film_schema import FilmClipBinding, FilmRightsReport
from core.state import PipiState


def _run_dir(state: PipiState) -> Path:
    return state.to_run_dir(Path(state.config.get("data_dir", "./data")))


def _bindings(state: PipiState) -> list[FilmClipBinding]:
    rows = ((state.story_package or {}).get("film_clip_bindings") or [])
    return [FilmClipBinding.model_validate(row) for row in rows if isinstance(row, dict)]


def _rights(state: PipiState) -> FilmRightsReport | None:
    row = ((state.story_package or {}).get("film_rights_manifest") or {})
    if isinstance(row, dict) and row:
        return FilmRightsReport.model_validate(row)
    return None


def _media_probe(path: str | None) -> dict[str, Any]:
    if not path or not Path(path).exists():
        return {}
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height", "-of", "json", path],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if proc.returncode != 0:
        return {}
    try:
        return json.loads(proc.stdout or "{}")
    except Exception:
        return {}


def _latest_decision(state: PipiState, agent: str, decision_type: str) -> dict[str, Any]:
    for decision in reversed(state.decisions or []):
        if decision.agent == agent and decision.decision_type == decision_type:
            return dict(decision.chosen or {})
    return {}


def build_film_qc_report(state: PipiState) -> dict[str, Any]:
    bindings = _bindings(state)
    rights = _rights(state)
    render = state.render_output
    issues: list[dict[str, Any]] = []
    if not state.final_script:
        issues.append({"severity": "error", "rule_id": "script_missing", "message": "缺少影视解说稿"})
    if not bindings:
        issues.append({"severity": "error", "rule_id": "bindings_missing", "message": "缺少片段绑定"})
    if state.final_script and bindings and len(bindings) != len(state.final_script.segments):
        issues.append(
            {
                "severity": "warn",
                "rule_id": "binding_count_mismatch",
                "segments": len(state.final_script.segments),
                "bindings": len(bindings),
            }
        )
    low = [b.binding_id for b in bindings if b.match_score and b.match_score < 0.22]
    if low:
        issues.append({"severity": "warn", "rule_id": "low_semantic_match", "bindings": low[:8]})
    weak = [
        {
            "binding_id": b.binding_id,
            "failed_channels": b.failed_channels,
            "channel_scores": b.channel_scores,
        }
        for b in bindings
        if b.failed_channels
    ]
    if weak:
        issues.append({"severity": "warn", "rule_id": "weak_multimodal_match", "bindings": weak[:8]})
    rhythm = [
        {
            "binding_id": b.binding_id,
            "rhythm_notes": b.rhythm_notes,
        }
        for b in bindings
        if b.rhythm_notes
    ]
    if rhythm:
        issues.append({"severity": "warn", "rule_id": "film_rhythm_issue", "bindings": rhythm[:8]})
    long_flags = [b.binding_id for b in bindings if "max_single_clip_cap" in b.risk_flags]
    if long_flags:
        issues.append({"severity": "info", "rule_id": "clip_at_duration_cap", "bindings": long_flags[:8]})
    mid_speech = [b.binding_id for b in bindings if "mid_speech_cut_risk" in b.risk_flags or "mid_speech_cut_risk" in b.failed_channels]
    if mid_speech:
        issues.append({"severity": "error", "rule_id": "hook_mid_speech_cut_risk", "bindings": mid_speech[:8]})
    if rights:
        for issue in rights.issues:
            issues.append({"severity": issue.get("severity", "warn"), "rule_id": f"rights:{issue.get('rule_id')}", "detail": issue})
    if render and not render.has_subtitles:
        issues.append({"severity": "warn", "rule_id": "subtitle_not_burned", "message": "最终视频没有确认烧入字幕"})
    subtitle_decision = _latest_decision(state, "subtitle", "subtitle_timing")
    if subtitle_decision and int(subtitle_decision.get("subtitle_director_hard_issue_count") or 0) > 0:
        issues.append(
            {
                "severity": "warn",
                "rule_id": "subtitle_director_hard_issues",
                "count": subtitle_decision.get("subtitle_director_hard_issue_count"),
                "sample": subtitle_decision.get("subtitle_director_issues_sample"),
            }
        )
    probe = _media_probe(render.video_path if render else None)
    audio_probe = _media_probe(render.audio_path if render else None)
    return {
        "profile": "film_explainer",
        "status": "fail" if any(i.get("severity") == "error" for i in issues) else "review",
        "metrics": {
            "segments": len(state.final_script.segments) if state.final_script else 0,
            "bindings": len(bindings),
            "avg_match_score": round(sum(b.match_score for b in bindings) / max(1, len(bindings)), 4),
            "total_source_seconds": round(sum(b.duration for b in bindings), 3),
            "render_video": render.video_path if render else "",
            "render_audio": render.audio_path if render else "",
            "render_duration": render.duration if render else 0.0,
            "render_probe": probe,
            "audio_probe": audio_probe,
            "weak_multimodal_matches": len(weak),
            "rhythm_notes": len(rhythm),
        },
        "issues": issues,
        "recommendations": [
            "低语义匹配片段需要人工预览，必要时重跑 semantic_film_clip_binder。",
            "商业发布前复核 rights_manifest.json 和平台规则。",
            "如果没有字幕文件，优先补字幕或开启 ASR 后再生成正式版。",
            "爆点开场出现 mid_speech_cut_risk 时不要发布，先换候选或提高 max_dialogue_teaser_seconds。",
            "weak_multimodal_match 表示稿子句子和画面只在单通道命中，需要人工预览或重跑选段。",
        ],
    }


def _write_markdown(report: dict[str, Any], path: Path) -> None:
    lines = [
        "# Film Explainer QC",
        "",
        f"- status: {report.get('status')}",
        f"- segments: {report.get('metrics', {}).get('segments')}",
        f"- bindings: {report.get('metrics', {}).get('bindings')}",
        f"- avg_match_score: {report.get('metrics', {}).get('avg_match_score')}",
        f"- total_source_seconds: {report.get('metrics', {}).get('total_source_seconds')}",
        "",
        "## Issues",
    ]
    for issue in report.get("issues") or []:
        lines.append(f"- `{issue.get('severity')}` `{issue.get('rule_id')}` {json.dumps(issue, ensure_ascii=False)}")
    lines.extend(["", "## Recommendations"])
    for item in report.get("recommendations") or []:
        lines.append(f"- {item}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run(state: PipiState) -> PipiState:
    report = build_film_qc_report(state)
    run_dir = _run_dir(state)
    json_path = run_dir / "film_qc_report.json"
    md_path = run_dir / "film_qc_report.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_markdown(report, md_path)
    state.story_package = dict(state.story_package or {})
    state.story_package["film_qc_report"] = report
    state.story_package["film_qc_report_path"] = str(md_path)
    state.add_decision(
        agent="film_qc_report",
        decision_type="film_qc_report",
        chosen={"status": report.get("status"), "issues": len(report.get("issues") or []), "path": str(md_path)},
        rationale="生成影视解说专用 QC：稿画对应、片段占比、字幕、版权清单和重剪建议。",
        confidence=0.76,
    )
    return state
