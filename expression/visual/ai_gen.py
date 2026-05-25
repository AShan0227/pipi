"""AI 视频生成 shot - 走 quota_pool"""
from __future__ import annotations

from pathlib import Path

from apis.quota_pool import call_with_pool, DEFAULT_POOL
from apis.video_gen import GENERATORS
from core.state import PipiState, Shot
from expression.visual.seedance_prompt import build_seedance_prompt_plan


def _preferred_video_provider(state: PipiState) -> tuple[str, bool]:
    policy = (((state.config or {}).get("director") or {}).get("ai_gen_policy") or {})
    pool_cfg = ((state.config or {}).get("video_gen_pool") or {})
    provider = str(policy.get("provider") or pool_cfg.get("default_provider") or "seedance").strip().lower()
    strict = bool(policy.get("strict_provider", False) or pool_cfg.get("strict_provider", False))
    return provider, strict


def render(shot: Shot, out_path: str, state: PipiState) -> str:
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    aspect = "portrait" if state.target_aspect == "portrait" else "landscape"

    raw_prompt = shot.visual_prompt or "AI tech illustration, modern style"
    prompt_plan = build_seedance_prompt_plan(shot, state, raw_prompt)
    prompt = prompt_plan.prompt
    duration = max(min(shot.duration, 10.0), 3.0)

    extra = {
        "duration": duration,
        "aspect": aspect,
        "resolution": "1080p",
    }

    provider, strict_provider = _preferred_video_provider(state)
    selected_pool = DEFAULT_POOL
    if provider in DEFAULT_POOL:
        selected_pool = {provider: DEFAULT_POOL[provider]}
    try:
        actual_path, used_api = call_with_pool(
            generators=GENERATORS,
            prompt=prompt,
            out_path=out_path,
            require_quality=0.6,
            pool=selected_pool,
            extra_kwargs=extra,
        )
    except Exception as exc:
        if strict_provider or selected_pool is DEFAULT_POOL:
            raise
        state.add_error(
            agent="visual.ai_gen",
            severity="warning",
            message=f"preferred video provider {provider} unavailable, falling back to quota pool: {exc}",
        )
        actual_path, used_api = call_with_pool(
            generators=GENERATORS,
            prompt=prompt,
            out_path=out_path,
            require_quality=0.6,
            pool=DEFAULT_POOL,
            extra_kwargs=extra,
        )

    state.add_cost(
        provider=used_api,
        operation="video_gen",
        units=duration,
        yuan=DEFAULT_POOL[used_api].cost_per_call_yuan,
        note=f"shot={shot.shot_id} engine={used_api}",
    )
    if prompt_plan.changed:
        state.add_decision(
            agent="visual.seedance_prompt",
            decision_type="prompt_expanded",
            inputs={
                "shot_id": shot.shot_id,
                "segment_id": shot.segment_id,
                "raw_prompt": prompt_plan.raw_prompt,
            },
            chosen=prompt_plan.decision_payload(),
            rationale="把导演的 ai_gen 意图扩写成 Seedance 稳定视频提示词",
            confidence=0.82,
        )
    state.add_decision(
        agent="visual.ai_gen",
        decision_type="video_api_chosen",
        chosen=used_api,
        rationale="quota_pool 自动选最优；Seedance prompt 已扩写为可追溯镜头计划"
        if prompt_plan.changed
        else "quota_pool 自动选最优",
    )
    return actual_path
