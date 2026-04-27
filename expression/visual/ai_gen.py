"""AI 视频生成 shot - 走 quota_pool"""
from __future__ import annotations

from pathlib import Path

from apis.quota_pool import call_with_pool, DEFAULT_POOL
from apis.video_gen import GENERATORS
from core.state import PipiState, Shot


def render(shot: Shot, out_path: str, state: PipiState) -> str:
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    aspect = "portrait" if state.target_aspect == "portrait" else "landscape"

    prompt = shot.visual_prompt or "AI tech illustration, modern style"
    duration = max(min(shot.duration, 10.0), 3.0)

    extra = {
        "duration": duration,
        "aspect": aspect,
        "resolution": "1080p",
    }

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
    state.add_decision(
        agent="visual.ai_gen",
        decision_type="video_api_chosen",
        chosen=used_api,
        rationale="quota_pool 自动选最优",
    )
    return actual_path
