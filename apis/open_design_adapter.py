"""Optional open-design / HyperFrames manifest adapter.

This adapter does not call open-design by default. It exports the structured
VisualSpec payloads Pipi already uses into a local manifest shape that an
open-design/HyperFrames workspace can consume later.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core.state import PipiState, Shot
from core.visual_spec import VisualSpec, parse_visual_spec, public_visual_spec


def open_design_cfg(state: PipiState) -> dict[str, Any]:
    return dict(((state.config or {}).get("visual_generation", {}) or {}).get("open_design", {}) or {})


def is_enabled(state: PipiState) -> bool:
    return bool(open_design_cfg(state).get("enabled", False))


def repo_available(repo_path: str | Path | None) -> bool:
    if not repo_path:
        return False
    root = Path(repo_path).expanduser()
    return root.exists() and (root / "package.json").exists()


def visual_spec_manifest(spec: VisualSpec, *, state: PipiState, shot: Shot | None = None) -> dict[str, Any]:
    spec = public_visual_spec(spec)
    sb = state.storyboard
    width, height = sb.resolution if sb else (1080, 1920)
    colors = ((state.brand or {}).get("visual_brand", {}) or {}).get("colors", {}) or {}
    return {
        "schema": "pipi.open_design.v1",
        "target": {
            "kind": "hyperframes",
            "export": "mp4",
            "width": width,
            "height": height,
            "fps": sb.fps if sb else 30,
        },
        "shot": {
            "shot_id": shot.shot_id if shot else None,
            "segment_id": shot.segment_id if shot else None,
            "duration": shot.duration if shot else None,
        },
        "brand": {
            "channel_name": (state.brand or {}).get("channel_name", "PIPI 播客"),
            "colors": {
                "background": colors.get("bg_dark", "#090B10"),
                "text": colors.get("text", "#FFFFFF"),
                "accent": spec.accent or colors.get("accent", "#6EE7D8"),
                "primary": colors.get("primary", "#FFD60A"),
            },
        },
        "component": {
            "name": spec.component,
            "kicker": spec.kicker,
            "title": spec.title,
            "subtitle": spec.subtitle,
            "body": spec.body,
            "metrics": spec.metrics,
            "items": spec.items,
            "source": {
                "name": spec.source_name,
                "url": spec.source_url,
            },
        },
        "rules": {
            "no_internal_pipeline_words": True,
            "do_not_present_generated_visuals_as_evidence": True,
            "real_material_remains_primary": True,
        },
    }


def export_manifest_for_shot(state: PipiState, shot: Shot, out_dir: str | Path | None = None) -> Path | None:
    if not is_enabled(state):
        return None
    spec = parse_visual_spec(shot.visual_prompt)
    if not spec:
        return None

    cfg = open_design_cfg(state)
    if cfg.get("export_manifests", True) is False:
        return None

    base = Path(out_dir or cfg.get("manifests_dir") or Path(state.config.get("data_dir", "./data")) / "open_design_manifests")
    run_dir = base / state.run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    path = run_dir / f"{shot.shot_id}.json"
    path.write_text(
        json.dumps(visual_spec_manifest(spec, state=state, shot=shot), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return path
