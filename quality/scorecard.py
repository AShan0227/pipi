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


def _subtitle_overflow_metrics(state: PipiState) -> dict[str, Any]:
    empty = {
        "subtitle_overflow_event_count": 0,
        "subtitle_max_visible_len": 0,
        "subtitle_orphan_event_count": 0,
        "subtitle_fast_cps_event_count": 0,
        "subtitle_too_long_duration_count": 0,
        "subtitle_too_short_duration_count": 0,
    }
    render = state.render_output
    if not render or not render.subtitle_path:
        return empty
    path = Path(render.subtitle_path)
    if not path.exists():
        return empty
    try:
        import pysubs2
        from rendering.subtitle import _visible_len

        subs = pysubs2.load(str(path))
    except Exception:
        return empty
    cfg = state.config.get("output", {}).get("subtitles", {}) if state.config else {}
    try:
        max_chars = int(cfg.get("max_chars") or state.config.get("subtitles", {}).get("max_chars") or 11)
    except Exception:
        max_chars = 11
    limit = max_chars + 2
    lengths: list[int] = []
    orphan_count = 0
    fast_cps_count = 0
    too_long_duration_count = 0
    too_short_duration_count = 0
    for event in subs.events:
        text = event.plaintext.strip()
        if not text:
            continue
        length = _visible_len(text)
        lengths.append(length)
        duration_ms = max(1, event.end - event.start)
        cps = length / (duration_ms / 1000)
        if length < 4:
            orphan_count += 1
        if cps > 19:
            fast_cps_count += 1
        if duration_ms > 2200:
            too_long_duration_count += 1
        if duration_ms < 500:
            too_short_duration_count += 1
    overflow = sum(1 for length in lengths if length > limit)
    return {
        "subtitle_overflow_event_count": overflow,
        "subtitle_max_visible_len": max(lengths, default=0),
        "subtitle_orphan_event_count": orphan_count,
        "subtitle_fast_cps_event_count": fast_cps_count,
        "subtitle_too_long_duration_count": too_long_duration_count,
        "subtitle_too_short_duration_count": too_short_duration_count,
    }


def _bottom_title_fit_metrics(state: PipiState, resolution: tuple[int, ...]) -> dict[str, Any]:
    try:
        from PIL import Image, ImageDraw
        from rendering import layout

        if len(resolution) != 2 or not layout.is_layout_enabled(state):
            return {"bottom_title_fits": True, "bottom_title_lines": 0}
        width, height = resolution
        rects = layout._layout_rects(layout.layout_config(state), width, height)
        image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        fit_width = width - 144
        fit_height = height - rects["title_y"] - 120
        font, lines, line_step = layout._fit_title(layout._best_title(state), draw, fit_width, fit_height)
        fits = (
            len(lines) <= 4
            and len(lines) * line_step <= fit_height
            and all(layout._text_w(line, font, draw) <= fit_width for line in lines)
        )
        return {"bottom_title_fits": bool(fits), "bottom_title_lines": len(lines)}
    except Exception:
        return {"bottom_title_fits": True, "bottom_title_lines": 0}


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
            "repeated_video_clip_count": 0,
            "max_video_clip_reuse": 0,
            "repeated_video_scene_count": 0,
            "max_video_scene_reuse": 0,
        }
    parent_counts: dict[str, int] = {}
    clip_counts: dict[str, int] = {}
    scene_counts: dict[str, int] = {}
    for shot in sb.shots:
        if shot.visual_engine != "broll":
            continue
        parent = ""
        clip = ""
        scene = ""
        raw = (shot.visual_prompt or "").strip()
        if raw.startswith("{"):
            try:
                payload = json.loads(raw)
            except Exception:
                payload = {}
            if isinstance(payload, dict):
                local_or_source = payload.get("local_path") or payload.get("source_url") or ""
                start = payload.get("start_seconds")
                end = payload.get("end_seconds")
                parent = str(
                    payload.get("parent_key")
                    or payload.get("source_url")
                    or payload.get("local_path")
                    or payload.get("title")
                    or ""
                )
                clip = str(payload.get("clip_key") or f"{local_or_source}:{start}:{end}" or payload.get("title") or "")
                scene = str(payload.get("source_scene_key") or payload.get("clip_key") or "")
        if not parent:
            parent = raw[:160]
        if not clip:
            clip = raw[:220]
        if not scene:
            scene = clip
        if parent:
            parent_counts[parent] = parent_counts.get(parent, 0) + 1
        if clip:
            clip_counts[clip] = clip_counts.get(clip, 0) + 1
        if scene:
            scene_counts[scene] = scene_counts.get(scene, 0) + 1
    parent_repeats = [count for count in parent_counts.values() if count > 1]
    clip_repeats = [count for count in clip_counts.values() if count > 1]
    scene_repeats = [count for count in scene_counts.values() if count > 1]
    return {
        "broll_parent_count": sum(parent_counts.values()),
        "broll_unique_parent_count": len(parent_counts),
        "repeated_video_parent_count": len(parent_repeats),
        "max_video_parent_reuse": max(parent_counts.values(), default=0),
        "repeated_video_clip_count": len(clip_repeats),
        "max_video_clip_reuse": max(clip_counts.values(), default=0),
        "repeated_video_scene_count": len(scene_repeats),
        "max_video_scene_reuse": max(scene_counts.values(), default=0),
    }


def _is_real_material_shot(shot) -> bool:
    if shot.visual_engine not in REAL_MATERIAL_ENGINES:
        return False
    status = str(getattr(shot, "asset_status", "") or "")
    if status.startswith("ready_fallback"):
        return False
    if shot.visual_engine == "broll":
        try:
            payload = json.loads((shot.visual_prompt or "").strip())
        except Exception:
            return False
        if not isinstance(payload, dict):
            return False
        return payload.get("kind") in {"semantic_clip", "video_clip", "open_video"} and bool(
            payload.get("local_path") or payload.get("source_url")
        )
    return True


_CLAIM_PURPOSES = {"hook", "setup", "reveal", "evidence", "main_info", "data", "counter"}


def _claim_lineage_metrics(state: PipiState) -> dict[str, Any]:
    script = state.final_script
    if not script:
        return {
            "claim_segment_count": 0,
            "claim_lineage_bound_count": 0,
            "unsupported_claim_count": 0,
            "source_bound_claim_count": 0,
            "lineage_bound_claim_ratio": 0.0,
            "unsupported_claim_segment_ids": [],
        }
    claim_segments = [
        segment
        for segment in script.segments
        if (segment.purpose or "").lower() in _CLAIM_PURPOSES
    ]
    unsupported: list[str] = []
    bound = 0
    source_bound = 0
    for segment in claim_segments:
        lineage = getattr(segment, "claim_lineage", None)
        evidence_ids = list(getattr(segment, "evidence_ids", []) or [])
        material_ids = list(getattr(segment, "material_ids", []) or [])
        source_urls = list(getattr(segment, "source_urls", []) or [])
        support_level = str(getattr(lineage, "support_level", "") or "")
        has_binding = bool(evidence_ids or material_ids or source_urls)
        if has_binding and support_level != "unsupported":
            bound += 1
        if source_urls or support_level == "source":
            source_bound += 1
        if not has_binding or support_level == "unsupported":
            unsupported.append(segment.seg_id)
    total = len(claim_segments)
    return {
        "claim_segment_count": total,
        "claim_lineage_bound_count": bound,
        "unsupported_claim_count": len(unsupported),
        "source_bound_claim_count": source_bound,
        "lineage_bound_claim_ratio": round(bound / max(total, 1), 3),
        "unsupported_claim_segment_ids": unsupported[:12],
    }


def _motion_asset_layer_metrics(state: PipiState, total_shots: int) -> dict[str, Any]:
    sb = state.storyboard
    if not sb:
        return {
            "motion_spec_shot_count": 0,
            "motion_layered_shot_count": 0,
            "motion_spec_ratio": 0.0,
            "asset_layer_count": 0,
            "asset_layer_bound_count": 0,
            "asset_layer_bound_ratio": 0.0,
            "brand_asset_layer_count": 0,
            "brand_asset_layer_bound_count": 0,
            "brand_asset_path_ratio": 0.0,
        }
    motion_spec_shot_count = 0
    motion_layered_shot_count = 0
    asset_layer_count = 0
    asset_layer_bound_count = 0
    brand_asset_layer_count = 0
    brand_asset_layer_bound_count = 0
    for shot in sb.shots:
        spec = getattr(shot, "motion_spec", None)
        if isinstance(spec, dict) and spec:
            motion_spec_shot_count += 1
            layers = spec.get("asset_layers")
            if isinstance(layers, list):
                for layer in layers:
                    if not isinstance(layer, dict):
                        continue
                    asset_layer_count += 1
                    has_path = bool(str(layer.get("path") or "").strip())
                    if has_path:
                        asset_layer_bound_count += 1
                    if str(layer.get("type") or "") == "brand_icon":
                        brand_asset_layer_count += 1
                        if has_path:
                            brand_asset_layer_bound_count += 1
        if getattr(shot, "asset_status", "") == "ready_motion_layer":
            motion_layered_shot_count += 1
    total = max(total_shots, 1)
    return {
        "motion_spec_shot_count": motion_spec_shot_count,
        "motion_layered_shot_count": motion_layered_shot_count,
        "motion_spec_ratio": round(motion_spec_shot_count / total, 3),
        "asset_layer_count": asset_layer_count,
        "asset_layer_bound_count": asset_layer_bound_count,
        "asset_layer_bound_ratio": round(asset_layer_bound_count / max(asset_layer_count, 1), 3),
        "brand_asset_layer_count": brand_asset_layer_count,
        "brand_asset_layer_bound_count": brand_asset_layer_bound_count,
        "brand_asset_path_ratio": round(brand_asset_layer_bound_count / max(brand_asset_layer_count, 1), 3),
    }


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
    claim_lineage_metrics = _claim_lineage_metrics(state)
    motion_asset_metrics = _motion_asset_layer_metrics(state, len(sb.shots))
    subtitle_gap = _subtitle_max_gap_seconds(state)
    subtitle_overflow_metrics = _subtitle_overflow_metrics(state)
    bottom_title_metrics = _bottom_title_fit_metrics(state, resolution)

    if real_ratio < 0.20 and source_backed_ratio < 0.35:
        score -= 12
        issues.append(f"真实/来源支撑镜头占比偏低 ({source_backed_ratio:.0%})")
        recommendations.append("优先把官方博客、GitHub、论文页转成截图或来源卡。")
    if claim_lineage_metrics["claim_segment_count"] and claim_lineage_metrics["unsupported_claim_count"]:
        penalty = min(15, int(claim_lineage_metrics["unsupported_claim_count"]) * 4)
        score -= penalty
        issues.append(
            "脚本存在未绑定证据的事实段 "
            f"{claim_lineage_metrics['unsupported_claim_count']}/"
            f"{claim_lineage_metrics['claim_segment_count']}"
        )
        recommendations.append("先用 claim_lineage/material_backfill 补齐每个事实段的来源或素材，再交给 director。")
    gate_cfg = (((state.config or {}).get("quality_gates", {}) or {}).get("frontier_editorial", {}) or {})
    if gate_cfg.get("enabled", False):
        min_real = float(gate_cfg.get("min_real_material_ratio", 0.65))
        min_motion = float(gate_cfg.get("min_motion_spec_ratio", 0.80))
        min_brand_paths = float(gate_cfg.get("min_brand_asset_path_ratio", 0.60))
        require_lineage = bool(gate_cfg.get("require_claim_lineage", True))
        if real_ratio < min_real:
            score -= 8
            issues.append(f"前沿部质量门：真实底层素材占比不足 ({real_ratio:.0%} < {min_real:.0%})")
            recommendations.append("优先补截图、公开视频片段或屏录，别让纯生成画面承担事实段。")
        if motion_asset_metrics["motion_spec_ratio"] < min_motion:
            score -= 10
            issues.append(
                "前沿部质量门：可执行 MotionSpec 镜头不足 "
                f"({motion_asset_metrics['motion_spec_ratio']:.0%} < {min_motion:.0%})"
            )
            recommendations.append("保持 motion_prompt_planner -> motion_designer -> motion_spec overlay 全链路开启。")
        if motion_asset_metrics["brand_asset_path_ratio"] < min_brand_paths:
            score -= 8
            issues.append(
                "前沿部质量门：品牌/图标上层图层缺本地可发布资产 "
                f"({motion_asset_metrics['brand_asset_path_ratio']:.0%} < {min_brand_paths:.0%})"
            )
            recommendations.append("让 asset_scout 注入 reference_label，或在 manual_assets 配置已授权 logo/icon。")
        if require_lineage and claim_lineage_metrics["unsupported_claim_count"]:
            score -= 8
            issues.append("前沿部质量门：事实段必须做到 unbound_claims=0")
            recommendations.append("先绑定每个事实段的 material_ids/source_urls，再进入动效包装。")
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
    hard_video_repeats = (
        video_reuse_metrics["repeated_video_clip_count"]
        + video_reuse_metrics["repeated_video_scene_count"]
    )
    parent_overuse = video_reuse_metrics["max_video_parent_reuse"] > 4
    if hard_video_repeats > 0 or parent_overuse:
        score -= min(10, hard_video_repeats * 4 + (3 if parent_overuse else 0))
        if hard_video_repeats > 0:
            issues.append(
                "本地视频素材 clip/scene 重复 "
                f"{hard_video_repeats} 组，最高片段复用 {video_reuse_metrics['max_video_clip_reuse']} 次，"
                f"最高场景复用 {video_reuse_metrics['max_video_scene_reuse']} 次，"
                f"最高父源复用 {video_reuse_metrics['max_video_parent_reuse']} 次"
            )
            recommendations.append("同一 clip/scene 不要重复；同一父视频可使用不同场景，但要控制上限。")
        else:
            issues.append(f"同一父视频使用偏多，最高复用 {video_reuse_metrics['max_video_parent_reuse']} 次")
            recommendations.append("继续扩充 ready 视频素材，减少同一原视频承担过多段落。")
    if render and not render.has_subtitles:
        score -= 10
        issues.append("最终视频没有字幕")
    if subtitle_gap > 2.0:
        score -= 10
        issues.append(f"字幕最大空窗 {subtitle_gap:.1f}s")
        recommendations.append("按最终音频时间线重算 ASS 字幕，而不是按脚本估算。")
    if subtitle_overflow_metrics["subtitle_overflow_event_count"] > 0:
        score -= min(10, subtitle_overflow_metrics["subtitle_overflow_event_count"] * 2)
        issues.append(
            f"字幕存在 {subtitle_overflow_metrics['subtitle_overflow_event_count']} 条可能越界"
        )
        recommendations.append("缩短字幕 max_chars，或把长英文标题拆成多段显示。")
    subtitle_readability_penalty = (
        subtitle_overflow_metrics["subtitle_orphan_event_count"]
        + subtitle_overflow_metrics["subtitle_fast_cps_event_count"]
        + subtitle_overflow_metrics["subtitle_too_long_duration_count"]
        + subtitle_overflow_metrics["subtitle_too_short_duration_count"]
    )
    if subtitle_readability_penalty > 0:
        score -= min(8, subtitle_readability_penalty * 2)
        issues.append(
            "字幕可读性异常："
            f"孤儿 {subtitle_overflow_metrics['subtitle_orphan_event_count']} 条，"
            f"过快 {subtitle_overflow_metrics['subtitle_fast_cps_event_count']} 条，"
            f"过长停留 {subtitle_overflow_metrics['subtitle_too_long_duration_count']} 条，"
            f"过短停留 {subtitle_overflow_metrics['subtitle_too_short_duration_count']} 条"
        )
        recommendations.append("用 subtitle_segmenter 重新按词级时间戳、停顿和画面类型切 cue。")
    if not bottom_title_metrics["bottom_title_fits"]:
        score -= 6
        issues.append("底部大标题可能越界")
        recommendations.append("底部大标题必须先压缩成短概括，再按安全区折行。")
    blocking_errors = [
        err for err in state.errors
        if str(getattr(err, "severity", "") or "").lower() in {"error", "critical"}
    ]
    warning_errors = [
        err for err in state.errors
        if str(getattr(err, "severity", "") or "").lower() not in {"error", "critical"}
    ]
    if blocking_errors:
        score -= min(20, len(blocking_errors) * 5)
        issues.append(f"run 中存在 {len(blocking_errors)} 条阻断错误")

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
            **claim_lineage_metrics,
            **motion_asset_metrics,
            "subtitle_max_gap_seconds": subtitle_gap,
            **subtitle_overflow_metrics,
            **bottom_title_metrics,
            "error_count": len(blocking_errors),
            "warning_count": len(warning_errors),
            "critic_scores": critic_scores,
        },
    }


def write_scorecard(state: PipiState, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(score_state(state), indent=2, ensure_ascii=False), encoding="utf-8")
    return path
