"""Convenience runner for the film_explainer profile."""
from __future__ import annotations

import copy
import json
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from core.film_schema import safe_film_slug
from core.state import PipiState
from core.studio import Studio


def _deep_merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for key, value in (patch or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def load_film_profile_config(root: Path) -> dict[str, Any]:
    path = root / "config" / "film_explainer.yaml"
    if not path.exists():
        return {}
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def _probe_video_size(path: Path) -> tuple[int, int]:
    try:
        proc = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height",
                "-of",
                "json",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=20,
        )
        if proc.returncode != 0:
            return 0, 0
        streams = (json.loads(proc.stdout or "{}").get("streams") or [])
        first = streams[0] if streams else {}
        return int(first.get("width") or 0), int(first.get("height") or 0)
    except Exception:
        return 0, 0


def _source_aspect(path: Path) -> str:
    width, height = _probe_video_size(path)
    return "portrait" if height > width else "landscape"


def make_film_state(
    *,
    studio: Studio | None = None,
    video: str | Path,
    subtitle: str | Path | None = None,
    topic: str = "",
    style: str = "剧情解说",
    length: int = 60,
    aspect: str = "source",
    spoiler: str = "full",
    rights: str = "personal_review",
    render: bool = True,
    asr: bool = False,
    asr_language: str = "auto",
    asr_model_size: str = "base",
    llm_screenwriter: bool = False,
) -> tuple[Studio, PipiState]:
    studio = studio or Studio()
    studio.set_profile("film_explainer")
    film_cfg = load_film_profile_config(studio.root)
    studio.studio_cfg = _deep_merge(studio.studio_cfg, film_cfg)
    data_dir = studio.root / "data" / "film_explainer"
    studio.studio_cfg["data_dir"] = str(data_dir)
    film_section = studio.studio_cfg.setdefault("film_explainer", {})
    video_path = Path(video).expanduser().resolve()
    subtitle_path = Path(subtitle).expanduser().resolve() if subtitle else None
    aspect_mode = str(aspect or "source").strip().lower()
    if aspect_mode in {"source", "auto", "original"}:
        target_aspect = _source_aspect(video_path)
        film_section["resolution"] = "source"
    else:
        target_aspect = "portrait" if aspect_mode == "portrait" else "landscape"
        if str(film_section.get("resolution") or "").strip().lower() in {"source", "auto", "original"}:
            film_section["resolution"] = [720, 1280] if target_aspect == "portrait" else [1280, 720]
    film_section.update(
        {
            "input_video": str(video_path),
            "subtitle_path": str(subtitle_path) if subtitle_path else "",
            "topic": topic,
            "style": style,
            "spoiler": spoiler,
            "rights_policy": rights,
            "title": film_section.get("title") or safe_film_slug(video_path),
        }
    )
    asr_section = film_section.setdefault("asr", {})
    asr_section.update(
        {
            "enabled": bool(asr),
            "language": asr_language,
            "model_size": asr_model_size,
        }
    )
    film_section.setdefault("llm_screenwriter", {})["enabled"] = bool(llm_screenwriter)
    if not render:
        studio.studio_cfg.setdefault("pipeline", {})["enabled_nodes"] = [
            "film_asr_subtitle_extractor",
            "film_ingestor",
            "film_scene_vector_index",
            "film_character_tracker",
            "film_semantic_analyzer",
            "film_story_analyzer",
            "film_hook_selector",
            "film_visual_hook_analyzer",
            "film_teaser_hook",
            "film_screenwriter",
            "film_story_screenwriter_llm",
            "semantic_film_clip_binder",
            "film_rights_guard",
            "film_qc_report",
            "film_preview_review_loop",
        ]
    state = studio.make_state(
        user_brief=topic or f"{safe_film_slug(video_path)}影视解说",
        aspect=target_aspect,
        length=length,
        content_language="zh",
        dialogue_mode="single",
    )
    timestamp = datetime.now().astimezone().strftime("%Y%m%d_%H%M%S")
    state.run_id = f"{safe_film_slug(video_path)}_{timestamp}"
    return studio, state


def run_film_explainer(**kwargs: Any) -> PipiState:
    _studio, state = make_film_state(**kwargs)
    return run_film_sequence(state)


def run_film_sequence(state: PipiState) -> PipiState:
    """Run the film profile as a simple linear chain.

    The main PIPI studio still registers film_explainer as a normal pipeline
    profile. This helper keeps the dedicated ``pipi film`` and script entrypoint
    usable in lightweight local environments where LangGraph is not installed.
    """
    from agents import (
        editor,
        film_asr_subtitle_extractor,
        film_auto_clip_selector,
        film_character_tracker,
        film_clip_binder,
        film_director,
        film_hook_selector,
        film_ingestor,
        film_preview_review_loop,
        film_qc_report,
        film_rights_guard,
        film_scene_vector_index,
        film_screenwriter,
        film_semantic_analyzer,
        film_story_analyzer,
        film_story_screenwriter_llm,
        film_teaser_hook,
        film_visual_hook_analyzer,
        semantic_film_clip_binder,
    )
    from expression.voice.engine import voice_pipeline

    registry = {
        "film_asr_subtitle_extractor": film_asr_subtitle_extractor.run,
        "film_ingestor": film_ingestor.run,
        "film_scene_vector_index": film_scene_vector_index.run,
        "film_character_tracker": film_character_tracker.run,
        "film_semantic_analyzer": film_semantic_analyzer.run,
        "film_story_analyzer": film_story_analyzer.run,
        "film_hook_selector": film_hook_selector.run,
        "film_visual_hook_analyzer": film_visual_hook_analyzer.run,
        "film_teaser_hook": film_teaser_hook.run,
        "film_screenwriter": film_screenwriter.run,
        "film_story_screenwriter_llm": film_story_screenwriter_llm.run,
        "film_clip_binder": film_clip_binder.run,
        "film_auto_clip_selector": film_auto_clip_selector.run,
        "semantic_film_clip_binder": semantic_film_clip_binder.run,
        "film_director": film_director.run,
        "film_rights_guard": film_rights_guard.run,
        "voice": voice_pipeline,
        "editor": editor.run,
        "film_qc_report": film_qc_report.run,
        "film_preview_review_loop": film_preview_review_loop.run,
    }
    nodes = (((state.config or {}).get("pipeline") or {}).get("enabled_nodes") or [])
    if not nodes:
        nodes = [
            "film_asr_subtitle_extractor",
            "film_ingestor",
            "film_scene_vector_index",
            "film_character_tracker",
            "film_semantic_analyzer",
            "film_story_analyzer",
            "film_hook_selector",
            "film_visual_hook_analyzer",
            "film_teaser_hook",
            "film_screenwriter",
            "film_story_screenwriter_llm",
            "semantic_film_clip_binder",
            "film_rights_guard",
            "film_director",
            "voice",
            "editor",
            "film_qc_report",
            "film_preview_review_loop",
        ]
    data_dir = Path(state.config.get("data_dir", "./data"))
    for name in nodes:
        runner = registry.get(str(name))
        if runner is None:
            state.add_error(agent="film_runner", severity="error", message=f"unknown film node: {name}")
            continue
        state.transition(str(name))
        updated = runner(state)
        if updated is not None:
            state = updated
        try:
            state.save_snapshot(data_dir)
        except Exception:
            pass
        if name == "film_rights_guard":
            manifest = ((state.story_package or {}).get("film_rights_manifest") or {})
            if (
                isinstance(manifest, dict)
                and manifest.get("status") == "blocked"
                and bool(((state.config or {}).get("film_explainer") or {}).get("fail_on_rights_error", True))
            ):
                break
    return state
