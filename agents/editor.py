"""Editor (剪辑) - 把所有 voice + visual + bgm + 字幕拼成最终视频"""
from __future__ import annotations

import json
import shutil
from collections import Counter
from datetime import datetime
from pathlib import Path

from core.state import PipiState
from rendering.timeline import compose_video, timeline_transitions_enabled

REAL_MATERIAL_ENGINES = {"broll", "clip_search", "screenshot", "screen_capture"}


def _timestamped_video_path(out_dir: Path, now: datetime | None = None) -> Path:
    generated_at = (now or datetime.now().astimezone()).strftime("%Y%m%d_%H%M%S")
    base = out_dir / f"PIPI_{generated_at}.mp4"
    if not base.exists():
        return base
    for index in range(2, 100):
        candidate = out_dir / f"PIPI_{generated_at}_{index:02d}.mp4"
        if not candidate.exists():
            return candidate
    return out_dir / f"PIPI_{generated_at}_{datetime.now().astimezone().microsecond:06d}.mp4"


def _pre_render_audit(state: PipiState) -> dict:
    shots = list(state.storyboard.shots if state.storyboard else [])
    def indexed_clip_duration(shot) -> float | None:
        if str(getattr(shot, "visual_engine", "") or "") != "broll":
            return None
        try:
            payload = json.loads(str(getattr(shot, "visual_prompt", "") or "{}"))
        except Exception:
            return None
        if not isinstance(payload, dict) or payload.get("kind") not in {"semantic_clip", "video_clip", "film_clip"}:
            return None
        try:
            start = float(payload.get("start_seconds"))
            end = float(payload.get("end_seconds"))
        except Exception:
            return None
        duration = end - start
        return duration if duration > 0.25 else None

    fallback_shots = [
        sh.shot_id
        for sh in shots
        if str(sh.visual_engine) in REAL_MATERIAL_ENGINES
        and str(sh.asset_status or "").startswith("ready_fallback")
    ]
    missing_assets = [
        sh.shot_id
        for sh in shots
        if not sh.asset_path or not Path(str(sh.asset_path)).exists()
    ]
    transition_values = Counter(
        value
        for sh in shots
        for value in [sh.transition_in, sh.transition_out]
        if value
    )
    action_unit_by_id = {unit.unit_id: unit for unit in getattr(state, "action_units", [])}

    def expected_shot_duration(shot) -> float:
        action_unit_id = str(getattr(shot, "action_unit_id", "") or "").strip()
        unit = action_unit_by_id.get(action_unit_id)
        if unit and getattr(unit, "duration_ms", 0):
            return max(0.35, float(unit.duration_ms) / 1000.0)
        return float(getattr(shot, "duration", 0.0) or 0.0)

    overlong_action_unit_shots = [
        {
            "shot_id": sh.shot_id,
            "duration": round(expected_shot_duration(sh), 3),
            "clip_duration": round(float(clip_duration), 3),
            "action_unit_id": str(getattr(sh, "action_unit_id", "") or ""),
        }
        for sh in shots
        if (clip_duration := indexed_clip_duration(sh)) is not None
        and expected_shot_duration(sh) > clip_duration + 0.35
    ]
    motion_specs = sum(1 for sh in shots if getattr(sh, "motion_spec", None))
    report = {
        "total_shots": len(shots),
        "ready_fallback_real_material_shots": fallback_shots,
        "missing_asset_shots": missing_assets,
        "overlong_action_unit_shots": overlong_action_unit_shots,
        "transition_values": dict(transition_values),
        "motion_spec_shots": motion_specs,
        "timeline_transition_mode": "fade_handles" if timeline_transitions_enabled(state) else "hard_concat",
        "transition_metadata_consumed": bool(timeline_transitions_enabled(state)),
    }
    state.add_decision(
        agent="editor",
        decision_type="pre_render_material_transition_audit",
        chosen=report,
        rationale="最终合成审计 transition/motion_spec。timeline 采用不改时长的 fade handles 时会消费 transition_in/out；否则只做硬切记录。",
        confidence=0.82,
    )
    if fallback_shots:
        state.add_error(
            agent="editor",
            severity="warning",
            message=f"真实素材镜头存在 fallback，占位不应被当成真实素材: {fallback_shots[:6]}",
        )
    if overlong_action_unit_shots:
        state.add_error(
            agent="editor",
            severity="warning",
            message=f"有镜头长于其动作单元，可能导致循环或切半截: {overlong_action_unit_shots[:4]}",
        )
    if transition_values and not timeline_transitions_enabled(state) and any(key not in {"cut", "none"} for key in transition_values):
        state.add_error(
            agent="editor",
            severity="warning",
            message="timeline 当前未消费 transition_in/transition_out；非 cut 转场只作为 MotionSpec 元数据记录。",
        )
    return report


def run(state: PipiState) -> PipiState:
    if not state.storyboard or not state.voice_clips:
        state.add_error(
            agent="editor",
            severity="error",
            message="缺少 storyboard 或 voice_clips，无法剪辑",
        )
        return state

    out_dir = Path(state.config.get("data_dir", "./data")) / "runs" / state.run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = _timestamped_video_path(out_dir)
    alias_path = out_dir / "final.mp4"
    _pre_render_audit(state)

    try:
        result = compose_video(state, out_path)
        try:
            if Path(result.video_path).resolve() != alias_path.resolve():
                shutil.copy2(result.video_path, alias_path)
        except Exception as copy_error:
            state.add_error(
                agent="editor",
                severity="warning",
                message=f"兼容副本 final.mp4 写入失败: {copy_error}",
            )
        state.render_output = result
        state.add_decision(
            agent="editor",
            decision_type="render_output",
            chosen={
                "video_path": result.video_path,
                "compat_video_path": str(alias_path),
                "duration": result.duration,
                "size_mb": round(result.file_size_bytes / 1_048_576, 2),
            },
        )
    except Exception as e:
        import traceback
        state.add_error(
            agent="editor", severity="error", message=str(e),
            traceback=traceback.format_exc(),
        )
    return state
