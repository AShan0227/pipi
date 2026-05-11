"""视觉/品牌一致性检查"""
from __future__ import annotations

from pathlib import Path

from core.state import PipiState
from core.visual_spec import parse_visual_spec


REAL_MATERIAL_ENGINES = {"screenshot", "screen_capture", "clip_search", "broll"}


def _subtitle_gaps(state: PipiState) -> list[float]:
    render = state.render_output
    if not render or not render.subtitle_path:
        return []
    path = Path(render.subtitle_path)
    if not path.exists():
        return []
    try:
        import pysubs2
        subs = pysubs2.load(str(path))
    except Exception:
        return []

    events = sorted((e.start, e.end) for e in subs.events if e.end > e.start)
    if not events:
        return [float(render.duration or 0)]

    gaps: list[float] = []
    cursor = 0
    for start, end in events:
        if start > cursor:
            gaps.append((start - cursor) / 1000)
        cursor = max(cursor, end)
    total_ms = int((render.duration or 0) * 1000)
    if total_ms > cursor:
        gaps.append((total_ms - cursor) / 1000)
    return gaps


def check_consistency(state: PipiState) -> dict:
    issues = []
    sb = state.storyboard
    if not sb:
        return {"score": 0.0, "issues": ["no storyboard"]}

    # 1. 横竖屏一致
    if sb.aspect != state.target_aspect:
        issues.append(f"分镜横竖屏 ({sb.aspect}) 与目标 ({state.target_aspect}) 不符")

    # 2. 分辨率
    expected_w, expected_h = state.config.get("output", {}).get(
        "default_resolution", {}
    ).get(state.target_aspect, [1080, 1920])
    if list(sb.resolution) != [expected_w, expected_h]:
        issues.append(f"分辨率 {sb.resolution} 与期望 ({expected_w}, {expected_h}) 不符")

    # 3. shot 长度合理性
    too_long = [s for s in sb.shots if s.duration > 8]
    if too_long:
        issues.append(f"{len(too_long)} 个 shot 时长 > 8s，节奏偏慢")

    # 4. 真实素材占比。AI 图可以用，但不能变成整条视频的主体。
    total_shots = len(sb.shots) or 1
    real_shots = [s for s in sb.shots if s.visual_engine in REAL_MATERIAL_ENGINES]
    real_ratio = len(real_shots) / total_shots
    source_backed = list(real_shots)
    code_shots = [s for s in sb.shots if s.visual_engine == "code_video"]
    structured_code = []
    for shot in code_shots:
        spec = parse_visual_spec(shot.visual_prompt)
        if spec:
            structured_code.append(shot)
            if spec.component == "source_card":
                source_backed.append(shot)
    source_backed_ratio = len(source_backed) / total_shots
    if real_ratio < 0.20 and source_backed_ratio < 0.35:
        issues.append(f"真实/来源支撑镜头占比过低 ({source_backed_ratio:.0%})，需要更多网页截图/来源卡/真实片段")

    # 5. image_motion 占比。它适合兜底，不适合全片主菜。
    ai_motion = [s for s in sb.shots if s.visual_engine == "image_motion"]
    ai_ratio = len(ai_motion) / total_shots
    if ai_ratio > 0.45:
        issues.append(f"AI 生成图镜头占比过高 ({ai_ratio:.0%})，观感容易不连贯")

    code_ratio = len(code_shots) / total_shots
    if code_ratio > 0.50 and len(structured_code) < len(code_shots):
        issues.append(f"code_video 占比偏高且卡片结构化不足 ({len(structured_code)}/{len(code_shots)})")

    # 6. 配音覆盖。少一个 voice clip，字幕/视频时间线都可能漂。
    if state.final_script:
        voice_ids = {vc.segment_id for vc in state.voice_clips}
        missing_voice = [s.seg_id for s in state.final_script.segments if s.seg_id not in voice_ids]
        if missing_voice:
            issues.append(f"{len(missing_voice)} 个脚本段缺少 voice clip")

    # 7. 字幕连续性。超过 2 秒空窗，短视频观感会明显断。
    gaps = _subtitle_gaps(state)
    max_gap = max(gaps, default=0.0)
    if max_gap > 2.0:
        issues.append(f"字幕最大空窗 {max_gap:.1f}s，需要对齐实际剪辑时间线")

    score = max(0.0, 1.0 - 0.2 * len(issues))
    return {
        "score": round(score, 3),
        "issues": issues,
        "metrics": {
            "real_material_ratio": round(real_ratio, 3),
            "source_backed_ratio": round(source_backed_ratio, 3),
            "image_motion_ratio": round(ai_ratio, 3),
            "code_video_ratio": round(code_ratio, 3),
            "structured_code_ratio": round(len(structured_code) / max(len(code_shots), 1), 3),
            "subtitle_max_gap_seconds": round(max_gap, 3),
        },
    }
