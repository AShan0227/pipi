"""Objective run scorecard for Pipi videos."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core.state import PipiState
from core.visual_spec import parse_visual_spec
from quality.consistency import REAL_MATERIAL_ENGINES


def _subtitle_max_gap_seconds(state: PipiState) -> float:
    render = state.render_output
    if not render or not render.subtitle_path:
        return 0.0
    path = Path(render.subtitle_path)
    if not path.exists():
        return 0.0
    try:
        import pysubs2

        subs = pysubs2.load(str(path))
    except Exception:
        return 0.0

    events = sorted((event.start, event.end) for event in subs.events if event.end > event.start)
    if not events:
        return float(render.duration or 0)

    gaps: list[float] = []
    cursor = 0
    for start, end in events:
        if start > cursor:
            gaps.append((start - cursor) / 1000)
        cursor = max(cursor, end)
    total_ms = int((render.duration or 0) * 1000)
    if total_ms > cursor:
        gaps.append((total_ms - cursor) / 1000)
    return round(max(gaps, default=0.0), 3)


def _last_critic_decision(state: PipiState) -> dict[str, Any]:
    for decision in reversed(state.decisions):
        if decision.agent == "critic" and decision.decision_type == "quality_verdict":
            return decision.chosen if isinstance(decision.chosen, dict) else {}
    return {}


def _grade(score: int) -> str:
    if score >= 90:
        return "A"
    if score >= 80:
        return "B"
    if score >= 70:
        return "C"
    if score >= 60:
        return "D"
    return "F"


def _video_parent_reuse_metrics(state: PipiState) -> dict[str, int]:
    sb = state.storyboard
    if not sb:
        return {
            "broll_parent_count": 0,
            "broll_unique_parent_count": 0,
            "repeated_video_parent_count": 0,
            "max_video_parent_reuse": 0,
        }
    counts: dict[str, int] = {}
    for shot in sb.shots:
        if shot.visual_engine != "broll":
            continue
        parent = ""
        raw = (shot.visual_prompt or "").strip()
        if raw.startswith("{"):
            try:
                payload = json.loads(raw)
            except Exception:
                payload = {}
            if isinstance(payload, dict):
                parent = str(
                    payload.get("parent_key")
                    or payload.get("source_url")
                    or payload.get("local_path")
                    or payload.get("title")
                    or ""
                )
        if not parent:
            parent = raw[:160]
        if parent:
            counts[parent] = counts.get(parent, 0) + 1
    repeats = [count for count in counts.values() if count > 1]
    return {
        "broll_parent_count": sum(counts.values()),
        "broll_unique_parent_count": len(counts),
        "repeated_video_parent_count": len(repeats),
        "max_video_parent_reuse": max(counts.values(), default=0),
    }


def _is_real_material_shot(shot) -> bool:
    if shot.visual_engine not in REAL_MATERIAL_ENGINES:
        return False
    status = str(getattr(shot, "asset_status", "") or "")
    return not status.startswith("ready_fallback")


def score_state(state: PipiState) -> dict[str, Any]:
    sb = state.storyboard
    render = state.render_output
    issues: list[str] = []
    recommendations: list[str] = []
    score = 100

    if not sb:
        return {
            "score": 0,
            "grade": "F",
            "issues": ["no storyboard"],
            "recommendations": ["先跑通 director/storyboard 阶段。"],
            "metrics": {},
        }

    expected_w, expected_h = state.config.get("output", {}).get("default_resolution", {}).get(
        state.target_aspect,
        [1080, 1920],
    )
    resolution = tuple(render.resolution if render else sb.resolution)
    resolution_ok = list(resolution) == [expected_w, expected_h]
    if not resolution_ok:
        score -= 12
        issues.append(f"输出分辨率 {resolution} 不是目标 {expected_w}x{expected_h}")
        recommendations.append("统一 storyboard 和最终 render_output 的分辨率配置。")

    total = len(sb.shots) or 1
    engine_counts: dict[str, int] = {}
    for shot in sb.shots:
        engine_counts[shot.visual_engine] = engine_counts.get(shot.visual_engine, 0) + 1

    real_count = sum(1 for shot in sb.shots if _is_real_material_shot(shot))
    image_motion_count = engine_counts.get("image_motion", 0)
    code_count = engine_counts.get("code_video", 0)
    code_specs = 0
    source_spec_count = 0
    component_counts: dict[str, int] = {}
    for shot in sb.shots:
        if shot.visual_engine != "code_video":
            continue
        spec = parse_visual_spec(shot.visual_prompt)
        if not spec:
            continue
        code_specs += 1
        component_counts[spec.component] = component_counts.get(spec.component, 0) + 1
        if spec.component == "source_card":
            source_spec_count += 1

    real_ratio = real_count / total
    source_backed_ratio = (real_count + source_spec_count) / total
    image_motion_ratio = image_motion_count / total
    code_ratio = code_count / total
    visual_spec_ratio = code_specs / max(code_count, 1)
    longest_shot = max((shot.duration for shot in sb.shots), default=0.0)
    long_shots_over_6_5 = sum(1 for shot in sb.shots if shot.duration > 6.5)
    source_max_seconds = max(
        (shot.duration for shot in sb.shots if shot.visual_engine in {"screenshot", "screen_capture"}),
        default=0.0,
    )
    video_reuse_metrics = _video_parent_reuse_metrics(state)
    subtitle_gap = _subtitle_max_gap_seconds(state)

    if real_ratio < 0.20 and source_backed_ratio < 0.35:
        score -= 12
        issues.append(f"真实/来源支撑镜头占比偏低 ({source_backed_ratio:.0%})")
        recommendations.append("优先把官方博客、GitHub、论文页转成截图或来源卡。")
    if image_motion_ratio > 0.35:
        score -= 10
        issues.append(f"AI 生图动效占比偏高 ({image_motion_ratio:.0%})")
        recommendations.append("把纯 AI 图替换为截图、数据动画或观点卡。")
    if code_ratio > 0.50 and visual_spec_ratio < 0.90:
        score -= 8
        issues.append(f"code_video 占比高且结构化卡片覆盖不足 ({visual_spec_ratio:.0%})")
        recommendations.append("让 code_video 使用 VisualSpec，避免一堆普通文字兜底卡。")
    if longest_shot > 8.0:
        score -= 8
        issues.append(f"最长镜头 {longest_shot:.1f}s，节奏偏慢")
        recommendations.append("把长镜头拆成证据、数据、判断三个小镜头。")
    if long_shots_over_6_5:
        score -= min(10, long_shots_over_6_5 * 3)
        issues.append(f"{long_shots_over_6_5} 个镜头超过 6.5s")
    if source_max_seconds > 3.5:
        score -= 6
        issues.append(f"来源截图最长停留 {source_max_seconds:.1f}s")
        recommendations.append("来源卡控制在 2.4-3.0 秒，后面接观点卡或数据动画。")
    if video_reuse_metrics["repeated_video_parent_count"] > 0:
        score -= min(10, video_reuse_metrics["repeated_video_parent_count"] * 4)
        issues.append(
            f"本地视频素材来源重复 {video_reuse_metrics['repeated_video_parent_count']} 组，最高复用 {video_reuse_metrics['max_video_parent_reuse']} 次"
        )
        recommendations.append("同一父视频最多服务一个段落，缺口优先补抓或改为数据/观点卡。")
    if render and not render.has_subtitles:
        score -= 10
        issues.append("最终视频没有字幕")
    if subtitle_gap > 2.0:
        score -= 10
        issues.append(f"字幕最大空窗 {subtitle_gap:.1f}s")
        recommendations.append("按最终音频时间线重算 ASS 字幕，而不是按脚本估算。")
    if state.errors:
        score -= min(20, len(state.errors) * 5)
        issues.append(f"run 中存在 {len(state.errors)} 条错误")

    critic = _last_critic_decision(state)
    critic_scores = critic.get("scores", {}) if isinstance(critic, dict) else {}
    if critic.get("verdict") == "reject":
        score -= 10
        issues.append("critic 判定为 reject")

    score = max(0, min(100, int(round(score))))
    return {
        "score": score,
        "grade": _grade(score),
        "issues": issues,
        "recommendations": list(dict.fromkeys(recommendations)),
        "metrics": {
            "resolution": f"{resolution[0]}x{resolution[1]}" if len(resolution) == 2 else str(resolution),
            "resolution_ok": resolution_ok,
            "shot_count": len(sb.shots),
            "engine_counts": engine_counts,
            "real_material_ratio": round(real_ratio, 3),
            "source_backed_ratio": round(source_backed_ratio, 3),
            "image_motion_ratio": round(image_motion_ratio, 3),
            "code_video_ratio": round(code_ratio, 3),
            "visual_spec_ratio": round(visual_spec_ratio, 3),
            "visual_component_counts": component_counts,
            "longest_shot_seconds": round(longest_shot, 3),
            "long_shots_over_6_5": long_shots_over_6_5,
            "source_max_seconds": round(source_max_seconds, 3),
            **video_reuse_metrics,
            "subtitle_max_gap_seconds": subtitle_gap,
            "error_count": len(state.errors),
            "critic_scores": critic_scores,
        },
    }


def write_scorecard(state: PipiState, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(score_state(state), indent=2, ensure_ascii=False), encoding="utf-8")
    return path
