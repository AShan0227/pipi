"""Render the shared AI-news AB prompt with MoneyPrinterTurbo.

The runner uses MoneyPrinterTurbo's native task service with fixed script input
and local image materials, so no stock-video or LLM API key is needed. TTS still
uses the project's configured Edge/Azure path.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any


BENCH_DIR = Path(__file__).resolve().parent
DEFAULT_PROMPT = BENCH_DIR / "prompts" / "ai_news_20260506.json"
MPT_DIR = BENCH_DIR / "external" / "MoneyPrinterTurbo"
RESULTS_DIR = BENCH_DIR / "results" / "moneyprinterturbo"


def _load_prompt(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _mpt_materials() -> list[Path]:
    resources = MPT_DIR / "test" / "resources"
    return [resources / f"{idx}.png" for idx in range(1, 10) if (resources / f"{idx}.png").exists()]


def render(prompt_path: Path, task_id: str) -> Path:
    payload = _load_prompt(prompt_path)
    sys.path.insert(0, str(MPT_DIR))
    os.chdir(MPT_DIR)

    from app.models.schema import MaterialInfo, VideoParams
    from app.services import task

    script = "\n".join(segment["text"] for segment in payload["segments_cn"])
    materials = [MaterialInfo(provider="local", url=str(path), duration=0) for path in _mpt_materials()]
    if not materials:
        raise SystemExit("No local MoneyPrinterTurbo materials found.")

    params = VideoParams(
        video_subject=payload["title_cn"],
        video_script=script,
        video_aspect="9:16",
        video_concat_mode="sequential",
        video_transition_mode=None,
        video_clip_duration=4,
        video_count=1,
        video_source="local",
        video_materials=materials,
        video_language="zh-CN",
        voice_name="zh-CN-XiaoxiaoNeural-Female",
        voice_volume=1.0,
        voice_rate=1.08,
        bgm_type="random",
        bgm_volume=0.12,
        subtitle_enabled=True,
        subtitle_position="bottom",
        font_name="STHeitiMedium.ttc",
        text_fore_color="#FFFFFF",
        text_background_color=True,
        font_size=62,
        stroke_color="#111111",
        stroke_width=1.5,
    )

    result = task.start(task_id=task_id, params=params, stop_at="video")
    if not result or not result.get("videos"):
        raise SystemExit("MoneyPrinterTurbo did not produce a video.")

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    output_path = RESULTS_DIR / f"{payload['id']}.mp4"
    shutil.copy2(result["videos"][0], output_path)
    print(output_path)
    return output_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Render the shared AI-news AB prompt with MoneyPrinterTurbo.")
    parser.add_argument("--prompt", type=Path, default=DEFAULT_PROMPT)
    parser.add_argument("--task-id", default="ab_ai_news_20260506")
    args = parser.parse_args()
    render(args.prompt, args.task_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
