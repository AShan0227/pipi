#!/usr/bin/env python3
"""Render a local vibe-motion style explainer animation demo."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.state import PipiState, Shot
from core.visual_spec import public_motion_spec
from expression.visual.vibe_motion import build_vibe_motion_spec


def render_demo(out_path: Path, duration: float, width: int, height: int, fps: int) -> Path:
    state = PipiState(
        config={
            "visual_generation": {
                "vibe_motion": {
                    "enabled": True,
                    "provider": "remotion",
                    "accent": "#E83B46",
                    "max_screen_text_chars": 8,
                }
            }
        }
    )
    shot = Shot(
        segment_id="demo",
        order=1,
        duration=duration,
        visual_engine="vibe_motion",
        visual_prompt=json.dumps(
            {
                "title": "科普动画",
                "keywords": ["结构化", "可调参", "本地渲染"],
                "steps": ["脚本", "对象", "时间轴", "镜头", "视频"],
            },
            ensure_ascii=False,
        ),
    )
    spec = build_vibe_motion_spec(shot, state)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    spec_path = out_path.with_suffix(".motion.json")
    spec_path.write_text(
        json.dumps(public_motion_spec(spec).model_dump(mode="json"), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    cmd = [
        "node",
        str(ROOT / "style/motion_renderer/render.mjs"),
        "--spec",
        str(spec_path),
        "--out",
        str(out_path),
        "--width",
        str(width),
        "--height",
        str(height),
        "--fps",
        str(fps),
        "--duration",
        f"{duration:.3f}",
        "--provider",
        "remotion",
    ]
    subprocess.run(cmd, cwd=ROOT, check=True)
    return out_path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(ROOT / "data/tmp/vibe_motion_demo/vibe_motion_explainer_demo.mp4"))
    parser.add_argument("--duration", type=float, default=10.0)
    parser.add_argument("--width", type=int, default=720)
    parser.add_argument("--height", type=int, default=1280)
    parser.add_argument("--fps", type=int, default=24)
    args = parser.parse_args()

    out = render_demo(Path(args.out), args.duration, args.width, args.height, args.fps)
    print(out)


if __name__ == "__main__":
    main()
