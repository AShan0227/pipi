"""Visual 主流程 - 给每个 shot 生成视频/图像素材"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from core.state import PipiState, Shot
from expression.visual import ai_gen, broll, clip_search, code_video, reactions


def generate_shot(state: PipiState, shot: Shot, out_dir: Path) -> Shot:
    """为单个 shot 生成素材"""
    asset_path = out_dir / f"{shot.shot_id}.mp4"
    shot.asset_status = "generating"

    try:
        engine = shot.visual_engine
        if engine == "code_video":
            code_video.render(shot, str(asset_path), state)
        elif engine == "ai_gen":
            ai_gen.render(shot, str(asset_path), state)
        elif engine == "broll":
            broll.render(shot, str(asset_path), state)
        elif engine == "clip_search":
            clip_search.render(shot, str(asset_path), state)
        elif engine in ("reaction", "freeze_frame"):
            reactions.render(shot, str(asset_path), state)
        else:
            # 兜底：纯色 + 文字
            code_video.render(shot, str(asset_path), state)

        shot.asset_path = str(asset_path)
        shot.asset_status = "ready"
    except Exception as e:
        shot.asset_status = "failed"
        state.add_error(
            agent="visual",
            severity="warning",
            message=f"shot {shot.shot_id} ({shot.visual_engine}) failed: {e}",
        )
        # 兜底用 code_video 重试
        try:
            code_video.render(shot, str(asset_path), state, force_fallback=True)
            shot.asset_path = str(asset_path)
            shot.asset_status = "ready"
        except Exception as e2:
            state.add_error(
                agent="visual", severity="error",
                message=f"shot {shot.shot_id} fallback also failed: {e2}",
            )
    return shot


def visual_pipeline(state: PipiState) -> PipiState:
    if not state.storyboard:
        return state

    out_dir = Path(state.config.get("data_dir", "./data")) / "runs" / state.run_id / "visual"
    out_dir.mkdir(parents=True, exist_ok=True)

    shots = state.storyboard.shots
    # 并发生成（每个 shot 独立）
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(generate_shot, state, sh, out_dir) for sh in shots]
        for fut in as_completed(futures):
            try:
                fut.result(timeout=600)
            except Exception as e:
                state.add_error(agent="visual", severity="error", message=str(e))

    ready = sum(1 for sh in shots if sh.asset_status == "ready")
    state.add_decision(
        agent="visual",
        decision_type="assets_generated",
        chosen={"ready": ready, "total": len(shots)},
    )
    return state
