"""Visual 主流程 - 给每个 shot 生成视频/图像素材

设计原则（2026-04-28 重构后）：
- code_video 只用于"必须有文字版面"的场景：标题卡 / 数据图 / 对比表
- 普通陈述/类比/上下文 → image_motion (Pollinations + Ken Burns)
- AI 生成视频 → ai_gen (HappyHorse 等)，失败回落 image_motion
- 检索式 → broll (Pexels)，失败回落 image_motion
- 新闻片段 → clip_search (yt-dlp)，失败回落 broll → image_motion
- reaction / freeze_frame 保留（综艺感）

调用链：
  ai_gen / broll / clip_search 失败 → image_motion → code_video（最后兜底）
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from core.state import PipiState, Shot
from expression.visual import (
    ai_gen, animation, broll, clip_search, code_video, image_motion, reactions, screenshot,
)


def _fallback_chain(shot: Shot, asset_path: Path, state: PipiState) -> None:
    """主 engine 失败时的降级链
    image_motion 是关键 - 用 AI 生图 + Ken Burns，不依赖任何 API key
    """
    try:
        image_motion.render(shot, str(asset_path), state)
        shot.asset_path = str(asset_path)
        shot.asset_status = "ready_fallback_image_motion"
        return
    except Exception:
        pass
    try:
        code_video.render(shot, str(asset_path), state, force_fallback=True)
        shot.asset_path = str(asset_path)
        shot.asset_status = "ready_fallback_code_video"
    except Exception as e:
        state.add_error(agent="visual", severity="error",
                        message=f"shot {shot.shot_id} all fallbacks failed: {e}")


def generate_shot(state: PipiState, shot: Shot, out_dir: Path) -> Shot:
    """为单个 shot 生成素材"""
    asset_path = out_dir / f"{shot.shot_id}.mp4"
    shot.asset_status = "generating"
    engine = shot.visual_engine

    try:
        if engine == "code_video":
            code_video.render(shot, str(asset_path), state)
        elif engine == "image_motion":
            image_motion.render(shot, str(asset_path), state)
        elif engine == "ai_gen":
            try:
                ai_gen.render(shot, str(asset_path), state)
            except Exception as e:
                state.add_error(agent="visual", severity="warning",
                                message=f"ai_gen 失败回落 image_motion: {e}")
                image_motion.render(shot, str(asset_path), state)
        elif engine == "broll":
            try:
                broll.render(shot, str(asset_path), state)
            except Exception as e:
                state.add_error(agent="visual", severity="warning",
                                message=f"broll 失败回落 image_motion: {e}")
                image_motion.render(shot, str(asset_path), state)
        elif engine == "clip_search":
            try:
                clip_search.render(shot, str(asset_path), state)
            except Exception as e:
                state.add_error(agent="visual", severity="warning",
                                message=f"clip_search 失败回落 image_motion: {e}")
                image_motion.render(shot, str(asset_path), state)
        elif engine == "screenshot":
            try:
                screenshot.render(shot, str(asset_path), state)
            except Exception as e:
                state.add_error(agent="visual", severity="warning",
                                message=f"screenshot 失败回落 image_motion: {e}")
                image_motion.render(shot, str(asset_path), state)
        elif engine == "animation":
            try:
                animation.render(shot, str(asset_path), state)
            except Exception as e:
                state.add_error(agent="visual", severity="warning",
                                message=f"animation 失败回落 image_motion: {e}")
                image_motion.render(shot, str(asset_path), state)
        elif engine in ("reaction", "freeze_frame"):
            reactions.render(shot, str(asset_path), state)
        else:
            # 未知 engine 默认 image_motion
            image_motion.render(shot, str(asset_path), state)

        shot.asset_path = str(asset_path)
        if shot.asset_status == "generating":
            shot.asset_status = "ready"
    except Exception as e:
        shot.asset_status = "failed"
        state.add_error(agent="visual", severity="warning",
                        message=f"shot {shot.shot_id} ({engine}) failed: {e}")
        _fallback_chain(shot, asset_path, state)

    # 验证产出尺寸 - 太小说明是退化的文字卡
    if shot.asset_path and Path(shot.asset_path).exists():
        size_kb = Path(shot.asset_path).stat().st_size / 1024
        if size_kb < 80 and engine not in ("code_video", "freeze_frame", "reaction"):
            # 抽检：本应有真实画面的 shot 文件太小，强制重做
            state.add_error(agent="visual", severity="warning",
                            message=f"shot {shot.shot_id} 产出仅 {size_kb:.0f}KB，强制 image_motion 重做")
            _fallback_chain(shot, asset_path, state)

    return shot


def visual_pipeline(state: PipiState) -> PipiState:
    if not state.storyboard:
        return state

    out_dir = Path(state.config.get("data_dir", "./data")) / "runs" / state.run_id / "visual"
    out_dir.mkdir(parents=True, exist_ok=True)

    shots = state.storyboard.shots
    # 控制并发 - pollinations 同时太多请求会被限流
    max_workers = int(state.config.get("expression", {}).get("visual_concurrency", 3))
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = [pool.submit(generate_shot, state, sh, out_dir) for sh in shots]
        for fut in as_completed(futures):
            try:
                fut.result(timeout=600)
            except Exception as e:
                state.add_error(agent="visual", severity="error", message=str(e))

    ready = sum(1 for sh in shots if sh.asset_status.startswith("ready"))
    engines_used = {}
    for sh in shots:
        engines_used[sh.asset_status] = engines_used.get(sh.asset_status, 0) + 1
    state.add_decision(
        agent="visual",
        decision_type="assets_generated",
        chosen={"ready": ready, "total": len(shots), "by_status": engines_used},
    )
    return state
