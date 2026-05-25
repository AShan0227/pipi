#!/usr/bin/env python3
"""Build transparent overlay animation asset specs from a finished PIPI run.

This is intentionally not a subtitle/text animation generator. It reads the
final script only to infer visual metaphors, motion rhythm and graphic motifs.
The generated specs are short transparent assets that can later be overlaid on
real footage or inserted as abstract motion b-roll.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any


PALETTES = {
    "default": ["#76F4E6", "#FFD60A", "#FF4338", "#55DE69"],
    "trust": ["#76F4E6", "#FFFFFF", "#55DE69", "#FFD60A"],
    "infra": ["#76F4E6", "#FFD60A", "#4D7CFF", "#FF4338"],
    "earth": ["#55DE69", "#76F4E6", "#FFD60A", "#FFFFFF"],
}


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _clean(text: object) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _digest(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]


def _voice_texts(state: dict[str, Any]) -> list[dict[str, Any]]:
    clips = state.get("voice_clips") or []
    out: list[dict[str, Any]] = []
    for index, clip in enumerate(clips):
        text = _clean(clip.get("display_text") or clip.get("text") or clip.get("subtitle_text") or clip.get("tts_text"))
        if not text:
            continue
        out.append(
            {
                "index": index,
                "segment_id": clip.get("segment_id") or clip.get("voice_id") or f"seg_{index}",
                "text": text,
                "duration": float(clip.get("duration") or 3.0),
            }
        )
    return out


def _bucket(text: str) -> str:
    lower = text.lower()
    if any(token in lower for token in ["credential", "synthid", "watermark", "provenance"]) or any(
        token in text for token in ["可信", "水印", "追溯", "验证", "来源"]
    ):
        return "trust"
    if any(token in lower for token in ["olmoearth", "earth", "remote"]) or any(token in text for token in ["地球", "遥感", "气候"]):
        return "earth"
    if any(token in lower for token in ["openai", "qwen", "cursor", "anthropic", "deepseek"]) or any(
        token in text for token in ["模型", "开发者", "工作流"]
    ):
        return "product"
    if any(token in text for token in ["基础设施", "部署", "政府", "企业", "落地", "入口"]):
        return "infra"
    return "default"


def _pick_segments(segments: list[dict[str, Any]], bucket: str, limit: int = 3) -> list[dict[str, Any]]:
    preferred = [seg for seg in segments if _bucket(seg["text"]) == bucket]
    if not preferred:
        preferred = segments
    return preferred[:limit]


def _spec(
    *,
    run_id: str,
    template: str,
    bucket: str,
    segments: list[dict[str, Any]],
    width: int,
    height: int,
    duration: float,
    visual_metaphor: str,
    motion_language: list[str],
    overlay_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    seed_text = "|".join(seg["text"] for seg in segments) or template
    spec = {
        "schema": "pipi.overlay_asset.v1",
        "id": f"{run_id}_{template}_{_digest(seed_text)}",
        "template": template,
        "width": width,
        "height": height,
        "fps": 30,
        "duration": duration,
        "transparent": True,
        "alpha_format": "prores_4444_mov",
        "palette": PALETTES.get(bucket, PALETTES["default"]),
        "source_segment_ids": [seg["segment_id"] for seg in segments],
        "design_prompt": {
            "visual_metaphor": visual_metaphor,
            "motion_language": motion_language,
            "source_text_digest": _digest(seed_text),
            "source_text_is_not_screen_text": True,
            "forbidden": [
                "full sentence on screen",
                "subtitle duplication",
                "PIPI frame",
                "bottom title bar",
                "brand logo without license",
                "decorative text card",
            ],
        },
        "usage": {
            "role": "transparent_overlay_material",
            "can_overlay_real_footage": True,
            "can_insert_as_broll": True,
            "needs_subtitle_layer": False,
            "safe_for_arbitrary_aspect": True,
        },
    }
    if overlay_context:
        spec.update(overlay_context)
    return spec


def build_specs(state: dict[str, Any], count: int) -> list[dict[str, Any]]:
    run_id = _clean(state.get("run_id") or "run")
    segments = _voice_texts(state)
    recipes = [
        {
            "template": "network_flow",
            "bucket": "infra",
            "width": 1920,
            "height": 1080,
            "duration": 3.2,
            "visual_metaphor": "infrastructure signals moving across a system backbone",
            "motion_language": ["curved signal routes", "glowing nodes", "parallax particle flow"],
            "overlay_context": {
                "composite_context": "talking_head_or_source_clip",
                "avoid_regions": [
                    {"name": "center_subject", "x": 0.33, "y": 0.08, "w": 0.34, "h": 0.52},
                    {"name": "subtitle_band", "x": 0.0, "y": 0.72, "w": 1.0, "h": 0.28},
                    {"name": "top_brand_tag", "x": 0.32, "y": 0.0, "w": 0.36, "h": 0.10},
                ],
                "preferred_regions": [
                    {"name": "left_air", "x": 0.04, "y": 0.12, "w": 0.24, "h": 0.50},
                    {"name": "right_air", "x": 0.72, "y": 0.14, "w": 0.24, "h": 0.50},
                    {"name": "upper_signal_band", "x": 0.10, "y": 0.05, "w": 0.80, "h": 0.07},
                ],
                "intensity": 0.55,
            },
        },
        {
            "template": "orbit_cluster",
            "bucket": "product",
            "width": 1080,
            "height": 1080,
            "duration": 3.0,
            "visual_metaphor": "competing product forces orbiting a central platform",
            "motion_language": ["orbital nodes", "energy rings", "soft pulse collision"],
        },
        {
            "template": "evidence_glow",
            "bucket": "trust",
            "width": 1280,
            "height": 720,
            "duration": 2.8,
            "visual_metaphor": "source evidence being verified and highlighted",
            "motion_language": ["draw-on highlight", "verification arc", "micro particle shimmer"],
            "overlay_context": {
                "composite_context": "source_screenshot",
                "focus_rect": {"x": 0.27, "y": 0.34, "w": 0.48, "h": 0.22},
                "focus_rect_source": "heuristic_source_headline_or_evidence_band",
                "avoid_regions": [
                    {"name": "subtitle_band", "x": 0.0, "y": 0.74, "w": 1.0, "h": 0.26},
                    {"name": "top_brand_tag", "x": 0.32, "y": 0.0, "w": 0.36, "h": 0.10},
                ],
                "intensity": 0.70,
            },
        },
        {
            "template": "beam_transition",
            "bucket": "default",
            "width": 1920,
            "height": 1080,
            "duration": 1.6,
            "visual_metaphor": "hard editorial turn between two claims",
            "motion_language": ["diagonal light wipe", "fast streaks", "impact flash"],
            "overlay_context": {
                "composite_context": "between_real_materials",
                "edge_bias": "left_edge",
                "intensity": 0.42,
                "avoid_regions": [
                    {"name": "subtitle_band", "x": 0.0, "y": 0.72, "w": 1.0, "h": 0.28},
                    {"name": "center_subject", "x": 0.30, "y": 0.12, "w": 0.40, "h": 0.48},
                ],
            },
        },
        {
            "template": "particle_sweep",
            "bucket": "earth",
            "width": 1080,
            "height": 1920,
            "duration": 3.0,
            "visual_metaphor": "data points drifting through a vertical observation field",
            "motion_language": ["soft data particles", "slow atmospheric sweep", "depth drift"],
            "overlay_context": {
                "composite_context": "ambient_overlay",
                "avoid_regions": [
                    {"name": "subtitle_band", "x": 0.0, "y": 0.72, "w": 1.0, "h": 0.28},
                    {"name": "center_subject", "x": 0.25, "y": 0.12, "w": 0.50, "h": 0.46},
                    {"name": "top_brand_tag", "x": 0.30, "y": 0.0, "w": 0.40, "h": 0.10},
                ],
                "preferred_regions": [
                    {"name": "left_depth", "x": 0.04, "y": 0.12, "w": 0.18, "h": 0.56},
                    {"name": "right_depth", "x": 0.78, "y": 0.14, "w": 0.18, "h": 0.54},
                    {"name": "upper_air", "x": 0.12, "y": 0.08, "w": 0.76, "h": 0.12},
                ],
                "intensity": 0.46,
            },
        },
    ]
    specs: list[dict[str, Any]] = []
    for recipe in recipes[: max(1, count)]:
        bucket = recipe["bucket"]
        specs.append(
            _spec(
                run_id=run_id,
                segments=_pick_segments(segments, bucket),
                **recipe,
            )
        )
    return specs


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--count", type=int, default=5)
    args = parser.parse_args()

    state = _read_json(args.state)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    specs = build_specs(state, args.count)
    manifest = {"schema": "pipi.overlay_asset_manifest.v1", "assets": []}
    for index, spec in enumerate(specs, start=1):
        spec_path = args.out_dir / f"{index:02d}_{spec['template']}.json"
        spec_path.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
        manifest["assets"].append({"spec_path": str(spec_path), **spec})
    (args.out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"out_dir": str(args.out_dir), "count": len(specs)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
