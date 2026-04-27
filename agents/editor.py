"""Editor (剪辑) - 把所有 voice + visual + bgm + 字幕拼成最终视频"""
from __future__ import annotations

from pathlib import Path

from core.state import PipiState
from rendering.timeline import compose_video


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
    out_path = out_dir / "final.mp4"

    try:
        result = compose_video(state, out_path)
        state.render_output = result
        state.add_decision(
            agent="editor",
            decision_type="render_output",
            chosen={
                "video_path": result.video_path,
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
