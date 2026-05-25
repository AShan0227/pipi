#!/usr/bin/env python3
"""Run the local film_explainer profile."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.env import load_env
from core.film_runner import run_film_explainer
from telemetry import configure as configure_log


def main() -> int:
    parser = argparse.ArgumentParser(description="Run PIPI film_explainer on a legal local video file.")
    parser.add_argument("--video", required=True, help="本地影视文件路径")
    parser.add_argument("--subtitle", default="", help="可选本地字幕文件 .srt/.vtt/.ass")
    parser.add_argument("--topic", default="", help="解说主题/标题")
    parser.add_argument("--style", default="剧情解说", help="剧情解说 | 悬疑解说 | 深度解说 | 爽感解说")
    parser.add_argument("--length", type=int, default=60, help="目标成片秒数")
    parser.add_argument("--aspect", default="source", choices=["source", "portrait", "landscape"], help="source 会按片源宽高自动决定画幅")
    parser.add_argument("--spoiler", default="full", choices=["none", "partial", "full"])
    parser.add_argument("--asr", action="store_true", help="没有字幕时先用本机 ASR 生成时间码字幕")
    parser.add_argument("--asr-language", default="auto", help="ASR 语言，auto/en/zh 等")
    parser.add_argument("--asr-model-size", default="base", help="faster-whisper 模型：tiny/base/small/medium/large-v3")
    parser.add_argument("--llm-screenwriter", action="store_true", help="用 LLM 根据时间码剧情重写解说稿")
    parser.add_argument(
        "--rights",
        default="personal_review",
        choices=["personal_review", "authorized", "licensed", "public_domain"],
        help="片源授权/复核状态",
    )
    parser.add_argument("--no-render", action="store_true", help="只跑索引、稿子、片段绑定和版权清单")
    args = parser.parse_args()

    load_env()
    configure_log()
    state = run_film_explainer(
        video=Path(args.video),
        subtitle=Path(args.subtitle) if args.subtitle else None,
        topic=args.topic,
        style=args.style,
        length=args.length,
        aspect=args.aspect,
        spoiler=args.spoiler,
        rights=args.rights,
        render=not args.no_render,
        asr=args.asr,
        asr_language=args.asr_language,
        asr_model_size=args.asr_model_size,
        llm_screenwriter=args.llm_screenwriter,
    )
    run_dir = Path(state.config.get("data_dir", "./data")) / "runs" / state.run_id
    print(f"run_id: {state.run_id}")
    print(f"run_dir: {run_dir}")
    if state.render_output:
        print(f"video: {state.render_output.video_path}")
    if state.errors:
        print(f"errors: {len(state.errors)}")
        for err in state.errors[:8]:
            print(f"- [{err.severity}] {err.agent}: {err.message[:220]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
