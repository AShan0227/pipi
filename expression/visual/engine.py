"""Visual 主流程 - 给每个 shot 生成视频/图像素材

设计原则（2026-04-28 重构后）：
- code_video 只用于"必须有文字版面"的场景：标题卡 / 数据图 / 对比表
- 普通陈述/类比/上下文 → image_motion (Pollinations + Ken Burns)
- AI 生成视频 → ai_gen (HappyHorse 等)，失败回落 image_motion
- 检索式 → broll (Pexels/本地开放视频)，失败优先回落无文字 image_motion
- 新闻片段 → clip_search (yt-dlp)，失败优先回落无文字 image_motion
- reaction / freeze_frame 保留（综艺感）

调用链：
  broll / clip_search 失败 → image_motion；code_video 只给结构化数据卡兜底
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from core.state import PipiState, Shot
from core.visual_spec import parse_motion_spec
from expression.visual import (
    ai_gen, animation, blank, broll, clip_search, code_video, comfy_image, html_anim, image_motion, motion_spec, reactions, screenshot,
)


_LOCAL_ANIMATION_ENGINES = {"animation", "html_anim", "motion_spec"}


def _no_text_visual_fallback_prompt(shot: Shot) -> None:
    shot.visual_prompt = (
        "AI news documentary context, product interface and newsroom workflow, "
        "stable vertical frame, no readable text, no watermark"
    )
    shot.caption_overlay = ""


def _no_fallback_mode(state: PipiState) -> bool:
    return bool(((state.config or {}).get("pipeline", {}) or {}).get("no_fallback_mode", False))


def _disabled_local_animation_engines(state: PipiState) -> set[str]:
    cfg = (((state.config or {}).get("visual_generation", {}) or {}).get("local_animation", {}) or {})
    if cfg.get("enabled", True):
        return set()
    engines = cfg.get("disabled_engines") or sorted(_LOCAL_ANIMATION_ENGINES)
    return {str(engine) for engine in engines}


def _render_animation_disabled_blank(shot: Shot, asset_path: Path, state: PipiState, engine: str | None) -> None:
    blank.render(shot, str(asset_path), state)
    shot.asset_path = str(asset_path)
    shot.asset_status = "ready_animation_disabled_blank"
    shot.caption_overlay = ""
    state.add_decision(
        agent="visual",
        decision_type="animation_engine_disabled",
        chosen={
            "shot_id": shot.shot_id,
            "engine": engine,
            "fallback": "blank",
        },
        rationale="Local synthetic animation engines are disabled; use black hold instead of low-quality cards or AI-generated filler.",
    )


def _fallback_chain(shot: Shot, asset_path: Path, state: PipiState, engine: str | None = None) -> None:
    """主 engine 失败时的降级链
    image_motion 是关键 - 用 AI 生图 + Ken Burns，不依赖任何 API key
    """
    if _no_fallback_mode(state):
        state.add_error(
            agent="visual",
            severity="error",
            message=f"shot {shot.shot_id} ({engine}) failed; no_fallback_mode 禁止视觉兜底",
        )
        return
    if engine in _disabled_local_animation_engines(state):
        _render_animation_disabled_blank(shot, asset_path, state, engine)
        return
    if engine == "screenshot":
        try:
            screenshot._render_no_text_source_fallback(shot, str(asset_path), state)
            shot.asset_path = str(asset_path)
            shot.asset_status = "ready_fallback_image_motion"
            return
        except Exception:
            pass
    if engine in {"animation", "motion_spec"}:
        try:
            _no_text_visual_fallback_prompt(shot)
            image_motion.render(shot, str(asset_path), state)
            shot.asset_path = str(asset_path)
            shot.asset_status = "ready_fallback_image_motion"
            return
        except Exception:
            pass
    if engine in {"broll", "clip_search", "screen_capture"}:
        try:
            _no_text_visual_fallback_prompt(shot)
            image_motion.render(shot, str(asset_path), state)
            shot.asset_path = str(asset_path)
            shot.asset_status = "ready_fallback_image_motion"
            return
        except Exception:
            pass
    try:
        image_motion.render(shot, str(asset_path), state)
        shot.asset_path = str(asset_path)
        if shot.asset_status == "failed":
            shot.asset_status = "ready_fallback_image_motion"
        elif not shot.asset_status.startswith("ready"):
            shot.asset_status = "ready_fallback_image_motion"
        return
    except Exception:
        pass
    shot.asset_status = "failed"
    state.add_error(
        agent="visual",
        severity="error",
        message=f"shot {shot.shot_id} all no-text fallbacks failed; text card fallback disabled",
    )


def generate_shot(state: PipiState, shot: Shot, out_dir: Path) -> Shot:
    """为单个 shot 生成素材"""
    asset_path = out_dir / f"{shot.shot_id}.mp4"
    shot.asset_status = "generating"
    engine = shot.visual_engine

    try:
        if engine in _disabled_local_animation_engines(state):
            _render_animation_disabled_blank(shot, asset_path, state, engine)
            return shot

        if engine == "code_video":
            code_video.render(shot, str(asset_path), state)
        elif engine == "blank":
            blank.render(shot, str(asset_path), state)
        elif engine == "html_anim":
            try:
                if parse_motion_spec(shot.visual_prompt):
                    motion_spec.render(shot, str(asset_path), state)
                else:
                    html_anim.render(shot, str(asset_path), state)
            except Exception as e:
                if _no_fallback_mode(state):
                    raise RuntimeError(f"html_anim failed with no_fallback_mode: {e}") from e
                state.add_error(agent="visual", severity="warning",
                                message=f"html_anim 失败回落无文字视觉: {e}")
                _no_text_visual_fallback_prompt(shot)
                image_motion.render(shot, str(asset_path), state)
                shot.asset_status = "ready_fallback_image_motion"
        elif engine == "image_motion":
            image_motion.render(shot, str(asset_path), state)
        elif engine == "ai_gen":
            try:
                ai_gen.render(shot, str(asset_path), state)
            except Exception as e:
                if _no_fallback_mode(state):
                    raise RuntimeError(f"ai_gen failed with no_fallback_mode: {e}") from e
                state.add_error(agent="visual", severity="warning",
                                message=f"ai_gen 失败回落 image_motion: {e}")
                image_motion.render(shot, str(asset_path), state)
        elif engine == "comfy_image":
            try:
                comfy_image.render(shot, str(asset_path), state)
            except Exception as e:
                if _no_fallback_mode(state):
                    raise RuntimeError(f"comfy_image failed with no_fallback_mode: {e}") from e
                state.add_error(agent="visual", severity="warning",
                                message=f"comfy_image 失败回落本地无文字视觉: {e}")
                _no_text_visual_fallback_prompt(shot)
                image_motion.render(shot, str(asset_path), state)
                shot.asset_status = "ready_fallback_image_motion_local"
        elif engine == "broll":
            try:
                broll.render(shot, str(asset_path), state)
            except Exception as e:
                if _no_fallback_mode(state):
                    raise RuntimeError(f"broll failed with no_fallback_mode: {e}") from e
                state.add_error(agent="visual", severity="warning",
                                message=f"broll 失败回落 image_motion: {e}")
                _no_text_visual_fallback_prompt(shot)
                image_motion.render(shot, str(asset_path), state)
                shot.asset_status = "ready_fallback_image_motion"
        elif engine == "clip_search":
            try:
                clip_search.render(shot, str(asset_path), state)
            except Exception as e:
                if _no_fallback_mode(state):
                    raise RuntimeError(f"clip_search failed with no_fallback_mode: {e}") from e
                state.add_error(agent="visual", severity="warning",
                                message=f"clip_search 失败回落 image_motion: {e}")
                _no_text_visual_fallback_prompt(shot)
                image_motion.render(shot, str(asset_path), state)
                shot.asset_status = "ready_fallback_image_motion"
        elif engine == "screenshot":
            try:
                screenshot.render(shot, str(asset_path), state)
            except Exception as e:
                if _no_fallback_mode(state):
                    raise RuntimeError(f"screenshot failed with no_fallback_mode: {e}") from e
                state.add_error(agent="visual", severity="warning",
                                message=f"screenshot 失败回落无文字视觉: {e}")
                screenshot._render_no_text_source_fallback(shot, str(asset_path), state)
                shot.asset_status = "ready_fallback_image_motion"
        elif engine == "motion_spec":
            try:
                motion_spec.render(shot, str(asset_path), state)
            except Exception as e:
                if _no_fallback_mode(state):
                    raise RuntimeError(f"motion_spec failed with no_fallback_mode: {e}") from e
                state.add_error(agent="visual", severity="warning",
                                message=f"motion_spec 失败回落无文字视觉: {e}")
                _no_text_visual_fallback_prompt(shot)
                image_motion.render(shot, str(asset_path), state)
                shot.asset_status = "ready_fallback_image_motion"
        elif engine == "animation":
            try:
                if parse_motion_spec(shot.visual_prompt):
                    motion_spec.render(shot, str(asset_path), state)
                else:
                    animation.render(shot, str(asset_path), state)
            except Exception as e:
                if _no_fallback_mode(state):
                    raise RuntimeError(f"animation failed with no_fallback_mode: {e}") from e
                state.add_error(agent="visual", severity="warning",
                                message=f"animation 失败回落无文字视觉: {e}")
                _no_text_visual_fallback_prompt(shot)
                image_motion.render(shot, str(asset_path), state)
                shot.asset_status = "ready_fallback_image_motion"
        elif engine in ("reaction", "freeze_frame"):
            shot.visual_prompt = (
                "AI news documentary context, product interface and newsroom workflow, "
                "stable vertical frame, no readable text, no watermark, local no-text template"
            )
            shot.caption_overlay = ""
            image_motion.render(shot, str(asset_path), state)
            shot.asset_status = "ready_no_text_image_motion"
        else:
            if _no_fallback_mode(state):
                raise RuntimeError(f"unknown visual_engine with no_fallback_mode: {engine}")
            # 未知 engine 默认 image_motion
            image_motion.render(shot, str(asset_path), state)

        shot.asset_path = str(asset_path)
        if shot.asset_status == "generating":
            shot.asset_status = "ready"
    except Exception as e:
        shot.asset_status = "failed"
        state.add_error(agent="visual", severity="error" if _no_fallback_mode(state) else "warning",
                        message=f"shot {shot.shot_id} ({engine}) failed: {e}")
        if not _no_fallback_mode(state):
            _fallback_chain(shot, asset_path, state, engine)

    # 验证产出尺寸 - 太小说明是退化的文字卡
    if shot.asset_path and Path(shot.asset_path).exists():
        size_kb = Path(shot.asset_path).stat().st_size / 1024
        static_ok = engine in ("animation", "blank", "code_video", "html_anim", "motion_spec", "screenshot", "freeze_frame", "reaction")
        local_video_ok = shot.asset_status == "ready_local_video" or (
            engine == "broll" and '"kind": "open_video"' in (shot.visual_prompt or "")
        )
        fallback_ok = shot.asset_status.startswith("ready_fallback")
        if size_kb < 80 and not static_ok and not fallback_ok and not local_video_ok:
            if _no_fallback_mode(state):
                shot.asset_status = "failed"
                state.add_error(
                    agent="visual",
                    severity="error",
                    message=f"shot {shot.shot_id} 产出仅 {size_kb:.0f}KB，no_fallback_mode 阻止补位重做",
                )
                return shot
            # 抽检：本应有真实画面的 shot 文件太小，强制补位重做。若补位成功，
            # 记为决策而不是错误，避免完整链路明明可交付却显示红灯。
            before_status = shot.asset_status
            _fallback_chain(shot, asset_path, state, engine)
            if shot.asset_status.startswith("ready"):
                state.add_decision(
                    agent="visual",
                    decision_type="asset_recovered",
                    chosen={
                        "shot_id": shot.shot_id,
                        "engine": engine,
                        "size_kb": round(size_kb, 1),
                        "from_status": before_status,
                        "to_status": shot.asset_status,
                    },
                )
            else:
                state.add_error(agent="visual", severity="warning",
                                message=f"shot {shot.shot_id} 产出仅 {size_kb:.0f}KB，补位失败")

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

    motion_layered = 0
    for shot in shots:
        if not str(shot.asset_status or "").startswith("ready"):
            continue
        try:
            if motion_spec.render_motion_layer(shot, state):
                motion_layered += 1
        except Exception as e:
            state.add_error(
                agent="visual",
                severity="warning",
                message=f"motion layer skipped for {shot.shot_id}: {e}",
            )

    ready = sum(1 for sh in shots if sh.asset_status.startswith("ready"))
    engines_used = {}
    for sh in shots:
        engines_used[sh.asset_status] = engines_used.get(sh.asset_status, 0) + 1
    state.add_decision(
        agent="visual",
        decision_type="assets_generated",
        chosen={"ready": ready, "total": len(shots), "by_status": engines_used, "motion_layered": motion_layered},
    )
    return state
