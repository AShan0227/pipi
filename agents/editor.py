"""Editor (剪辑) - 把所有 voice + visual + bgm + 字幕拼成最终视频"""
from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path

from core.state import PipiState
from rendering.timeline import compose_video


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
