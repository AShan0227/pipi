#!/usr/bin/env python3
"""Render a film_explainer cut from a script/timecode plan.

This is the controlled path for reference-style film explainers: an LLM or a
human decides the narration and exact source ranges, then PIPI handles clip
materialization, TTS, subtitles, audio mix, and final render.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agents import editor, film_director, film_preview_review_loop, film_qc_report, film_rights_guard
from core.env import load_env
from core.film_runner import make_film_state
from core.film_schema import FilmClipBinding, FilmIndex, FilmScene, FilmSource, safe_film_slug
from core.state import PipiState, Script, Segment, Speaker
from expression.voice.engine import voice_pipeline
from telemetry import configure as configure_log


def _probe_video(path: Path) -> dict[str, Any]:
    proc = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=codec_type,width,height",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {proc.stderr[:300]}")
    payload = json.loads(proc.stdout or "{}")
    streams = payload.get("streams") or []
    video_stream = next((row for row in streams if row.get("codec_type") == "video"), {})
    return {
        "duration": float((payload.get("format") or {}).get("duration") or 0.0),
        "width": int(video_stream.get("width") or 0),
        "height": int(video_stream.get("height") or 0),
        "has_audio": any(row.get("codec_type") == "audio" for row in streams),
    }


def _estimate_duration(text: str) -> float:
    return max(2.2, min(7.2, len(str(text or "").strip()) / 4.8))


def _write_script_markdown(script: Script, path: Path) -> None:
    lines = [f"# {script.title}", "", f"- hook: {script.hook}", f"- estimated_duration: {script.estimated_duration:.1f}s", ""]
    for segment in script.segments:
        lines.extend([f"## {segment.seg_id} {segment.purpose}", segment.text, ""])
    path.write_text("\n".join(lines), encoding="utf-8")


def _build_state(video: Path, plan: dict[str, Any], *, rights: str, aspect: str) -> PipiState:
    _studio, state = make_film_state(
        video=video,
        topic=str(plan.get("title") or f"{safe_film_slug(video)} 手动剪辑"),
        style=str(plan.get("style") or "深度解说"),
        length=int(plan.get("length") or 90),
        aspect=aspect,
        rights=rights,
        render=True,
    )
    state.run_id = f"{safe_film_slug(video)}_manual_{datetime.now().astimezone().strftime('%Y%m%d_%H%M%S')}"
    film_cfg = state.config.setdefault("film_explainer", {})
    film_cfg["source_audio_db_below_voice"] = float(plan.get("source_audio_db_below_voice", 9.0))
    film_cfg["source_audio_policy"] = str(plan.get("source_audio_policy") or "ambience_under")
    film_cfg["max_single_clip_seconds"] = float(plan.get("max_single_clip_seconds", 8.0))
    film_cfg["max_total_source_seconds"] = float(plan.get("max_total_source_seconds", 90.0))
    bgm_path = str(plan.get("bgm_path") or "").strip()
    if bgm_path:
        state.config.setdefault("output", {})["bgm_path"] = str(Path(bgm_path).expanduser().resolve())
    subtitle_cfg = plan.get("subtitles") or plan.get("subtitle") or {}
    if not isinstance(subtitle_cfg, dict):
        subtitle_cfg = {}
    mask_source_subtitles = bool(
        plan.get("mask_source_subtitles")
        or plan.get("cover_source_subtitles")
        or subtitle_cfg.get("mask_source_subtitles")
        or subtitle_cfg.get("cover_source_subtitles")
    )
    if subtitle_cfg or mask_source_subtitles:
        output_cfg = state.config.setdefault("output", {})
        merged_subtitle_cfg = dict(output_cfg.get("subtitles") or {})
        merged_subtitle_cfg.update(subtitle_cfg)
        if mask_source_subtitles:
            merged_subtitle_cfg.setdefault("position", "lower_black_bar")
            merged_subtitle_cfg.setdefault("subtitle_y_ratio", 0.957)
            merged_subtitle_cfg.setdefault("alignment", 2)
            merged_subtitle_cfg.setdefault("font_size", 52)
            merged_subtitle_cfg.setdefault("outline", 3)
            merged_subtitle_cfg.setdefault("shadow", 1)
            merged_subtitle_cfg["mask_source_subtitles"] = True
            mask_cfg = dict(merged_subtitle_cfg.get("source_subtitle_mask") or {})
            mask_cfg.setdefault("y", 0.835)
            mask_cfg.setdefault("height", 0.165)
            mask_cfg.setdefault("color", "black")
            mask_cfg.setdefault("alpha", 1.0)
            merged_subtitle_cfg["source_subtitle_mask"] = mask_cfg
        output_cfg["subtitles"] = merged_subtitle_cfg

    probe = _probe_video(video)
    source = FilmSource(
        source_id=f"film_{safe_film_slug(video)}",
        path=str(video),
        title=str(plan.get("source_title") or safe_film_slug(video)),
        duration=float(probe["duration"]),
        width=int(probe["width"]),
        height=int(probe["height"]),
        has_audio=bool(probe["has_audio"]),
        rights_policy=rights,
    )

    segments: list[Segment] = []
    bindings: list[FilmClipBinding] = []
    scenes: list[FilmScene] = []
    for idx, row in enumerate(plan.get("segments") or [], start=1):
        if not isinstance(row, dict):
            continue
        text = str(row.get("text") or "").strip()
        if not text:
            continue
        start = max(0.0, float(row.get("start") or 0.0))
        end = max(start + 0.8, float(row.get("end") or start + 4.0))
        scene_id = str(row.get("scene_id") or f"manual_scene_{idx:03d}")
        seg_id = str(row.get("seg_id") or f"manual_seg_{idx:03d}")
        purpose = str(row.get("purpose") or ("hook" if idx == 1 else "explain"))
        hint = str(row.get("visual_hint") or row.get("note") or "")
        segments.append(
            Segment(
                seg_id=seg_id,
                order=idx,
                purpose=purpose,
                text=text,
                speaker=Speaker.NARRATOR,
                estimated_duration=float(row.get("estimated_duration") or _estimate_duration(text)),
                visual_style="film_clip",
                visual_hint=hint,
                caption_style=str(row.get("caption_style") or "default"),
                intensity=float(row.get("intensity") or (0.82 if idx <= 2 else 0.64)),
                material_ids=[scene_id],
            )
        )
        scenes.append(
            FilmScene(
                scene_id=scene_id,
                start=start,
                end=end,
                detector="manual_reference_plan",
                subtitle_text=str(row.get("evidence") or ""),
                keywords=[str(item) for item in row.get("keywords", []) if str(item).strip()],
            )
        )
        bindings.append(
            FilmClipBinding(
                binding_id=f"manual_binding_{idx:04d}",
                segment_id=seg_id,
                beat_id=scene_id,
                source_path=str(video),
                start=start,
                end=end,
                reason=str(row.get("reason") or "manual reference-style binding"),
                source_scene_id=scene_id,
                match_score=float(row.get("match_score") or 1.0),
                matched_terms=[str(item) for item in row.get("matched_terms", []) if str(item).strip()],
            )
        )

    if not segments:
        raise RuntimeError("plan has no usable segments")

    script = Script(
        topic_id=source.source_id,
        title=str(plan.get("title") or f"{source.title} 解说"),
        hook=str(plan.get("hook") or segments[0].text),
        segments=segments,
        outro=str(plan.get("outro") or ""),
        estimated_duration=sum(segment.estimated_duration for segment in segments),
        dialogue_mode="single",
        notes="manual_reference_cut",
    )
    index = FilmIndex(source=source, scenes=scenes, notes=["manual_reference_plan"])
    run_dir = Path(state.config.get("data_dir", "./data")) / "runs" / state.run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "manual_plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    (run_dir / "film_index.json").write_text(index.model_dump_json(indent=2), encoding="utf-8")
    (run_dir / "clip_bindings.json").write_text(
        json.dumps([binding.model_dump() for binding in bindings], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (run_dir / "script.json").write_text(script.model_dump_json(indent=2), encoding="utf-8")
    _write_script_markdown(script, run_dir / "script.md")
    _write_script_markdown(script, run_dir / "script_enhanced.md")

    state.final_script = script
    state.draft_script = script
    state.story_package = {
        "film_index": index.model_dump(),
        "film_index_path": str(run_dir / "film_index.json"),
        "film_clip_bindings": [binding.model_dump() for binding in bindings],
        "film_clip_bindings_path": str(run_dir / "clip_bindings.json"),
        "film_script_path": str(run_dir / "script.md"),
        "film_script_enhanced_path": str(run_dir / "script_enhanced.md"),
    }
    return state


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a controlled film_explainer edit from a JSON timecode plan.")
    parser.add_argument("--video", required=True, help="本地影视文件路径")
    parser.add_argument("--plan", required=True, help="JSON plan with segments[text,start,end]")
    parser.add_argument("--aspect", default="source", choices=["source", "portrait", "landscape"])
    parser.add_argument(
        "--rights",
        default="personal_review",
        choices=["personal_review", "authorized", "licensed", "public_domain"],
    )
    args = parser.parse_args()

    load_env()
    configure_log()
    video = Path(args.video).expanduser().resolve()
    plan = json.loads(Path(args.plan).expanduser().read_text(encoding="utf-8"))
    state = _build_state(video, plan, rights=args.rights, aspect=args.aspect)
    data_dir = Path(state.config.get("data_dir", "./data"))
    for name, runner in [
        ("film_rights_guard", film_rights_guard.run),
        ("film_director", film_director.run),
        ("voice", voice_pipeline),
        ("editor", editor.run),
        ("film_qc_report", film_qc_report.run),
        ("film_preview_review_loop", film_preview_review_loop.run),
    ]:
        state.transition(name)
        updated = runner(state)
        if updated is not None:
            state = updated
        state.save_snapshot(data_dir)

    run_dir = data_dir / "runs" / state.run_id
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
