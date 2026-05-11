"""Run a local MoneyPrinterTurbo AB-test baseline.

This script intentionally feeds MoneyPrinterTurbo with PIPI-collected local
open-video materials. It avoids stock-video API keys and lets MPT handle its
own voice, subtitle, material preprocessing, and final composition.
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MPT_ROOT = ROOT / "external" / "MoneyPrinterTurbo"


def _load_pipi_script(run_id: str) -> str:
    state_path = ROOT / "data" / "runs" / run_id / "state_editor.json"
    data = json.loads(state_path.read_text(encoding="utf-8"))
    script = data.get("final_script") or {}
    lines = []
    for seg in script.get("segments") or []:
        text = str(seg.get("text") or "").strip()
        if text:
            lines.append(text)
    if not lines:
        raise RuntimeError(f"No final_script segments in {state_path}")
    return "\n".join(lines)


def _material_paths(run_id: str) -> list[Path]:
    state_path = ROOT / "data" / "runs" / run_id / "state_editor.json"
    data = json.loads(state_path.read_text(encoding="utf-8"))
    image_paths: list[Path] = []
    for asset in (data.get("material_pack") or {}).get("assets") or []:
        if asset.get("kind") != "web_screenshot":
            continue
        local_path = asset.get("local_path")
        if not local_path:
            continue
        path = (ROOT / local_path).resolve() if not Path(local_path).is_absolute() else Path(local_path)
        if path.exists() and path.suffix.lower() in {".png", ".jpg", ".jpeg"}:
            image_paths.append(path)

    video_dir = ROOT / "data" / "runs" / run_id / "materials" / "videos"
    paths = sorted(video_dir.glob("*.mp4")) + sorted(video_dir.glob("*.webm")) + sorted(video_dir.glob("*.mov"))
    video_paths = [p.resolve() for p in paths if p.exists() and p.stat().st_size > 0]
    paths = image_paths[:6] + video_paths
    if not paths:
        raise RuntimeError(f"No local video materials found in {video_dir}")
    return paths


def main() -> None:
    run_id = sys.argv[1] if len(sys.argv) > 1 else "run_7759f8fda39d"
    sys.path.insert(0, str(MPT_ROOT))

    if not (MPT_ROOT / "config.toml").exists():
        shutil.copyfile(MPT_ROOT / "config.example.toml", MPT_ROOT / "config.toml")

    from app.models.schema import MaterialInfo, VideoAspect, VideoConcatMode, VideoParams
    from app.services import task
    from app.utils import utils

    task_id = f"pipi_ab_{run_id}"
    script = _load_pipi_script(run_id)
    materials = [
        MaterialInfo(provider="local", url=str(path), duration=0)
        for path in _material_paths(run_id)
    ]
    params = VideoParams(
        video_subject="0509 AI 大事：Anthropic 增长、Meta AI 转型、OncoAgent 与基准测试争议",
        video_script=script,
        video_terms=[],
        video_aspect=VideoAspect.portrait.value,
        video_concat_mode=VideoConcatMode.sequential.value,
        video_transition_mode=None,
        video_clip_duration=4,
        video_count=1,
        video_source="local",
        video_materials=materials,
        video_language="zh-CN",
        voice_name="zh-CN-YunxiNeural-Male",
        voice_rate=1.12,
        bgm_type="random",
        bgm_volume=0.08,
        subtitle_enabled=True,
        subtitle_position="bottom",
        font_name="STHeitiMedium.ttc",
        font_size=58,
        stroke_width=2.0,
        text_fore_color="#FFFFFF",
        text_background_color=False,
        n_threads=2,
        paragraph_number=7,
    )

    result = task.start(task_id, params, stop_at="video")
    out = {
        "task_id": task_id,
        "task_dir": utils.task_dir(task_id),
        "result": result,
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
