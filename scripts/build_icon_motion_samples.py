#!/usr/bin/env python3
"""Build 50 original icon-motion overlay samples for PIPI.

These samples are not finished videos. They are transparent animation materials
that can be composited over real source footage/screenshots. The style goal is
short-form tech explainer motion: icon nodes, evidence lines, verification
signals, comparison bridges and editorial transition energy.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
RENDERER = ROOT / "style" / "motion_renderer" / "render_overlay_asset.mjs"
DEFAULT_OUT = ROOT / "data" / "tmp"


PALETTES = [
    ["#76F4E6", "#FFD60A", "#FF4338", "#55DE69"],
    ["#76F4E6", "#FFFFFF", "#FFD60A", "#FF4338"],
    ["#55DE69", "#76F4E6", "#FFD60A", "#FFFFFF"],
    ["#FFD60A", "#76F4E6", "#FF4338", "#4D7CFF"],
    ["#FFFFFF", "#76F4E6", "#55DE69", "#FFD60A"],
]


ICON_SETS = [
    ["chip", "cloud", "lock", "database", "search"],
    ["search", "eye", "chain", "shield", "globe"],
    ["robot", "chip", "cloud", "cursor", "chart"],
    ["database", "chain", "shield", "lock", "eye"],
    ["globe", "rocket", "cloud", "chip", "chart"],
    ["brain", "chip", "database", "search", "shield"],
    ["phone", "cursor", "cloud", "lock", "chart"],
    ["cube", "database", "chain", "cloud", "chip"],
    ["rocket", "globe", "chart", "cursor", "shield"],
    ["robot", "brain", "eye", "search", "database"],
]


LAYOUTS = [
    "pipeline",
    "split",
    "orbit",
    "radar",
    "funnel",
    "timeline",
    "constellation",
    "stack",
    "compare",
    "ladder",
]


METAPHORS = [
    "a news claim is verified through multiple evidence checkpoints",
    "an AI product signal moves from source to user interface",
    "a model capability is separated from infrastructure noise",
    "a policy or platform decision creates a branching system effect",
    "a hidden data dependency becomes visible as a chain of proof",
    "a research result turns into product pressure across the market",
    "developer attention flows from repository to real adoption",
    "security confidence scans across several weak links",
    "compute demand moves through cloud, chip and customer layers",
    "a disputed claim is compared against grounded evidence",
]


@dataclass(frozen=True)
class Sample:
    index: int
    layout: str
    icons: list[str]
    palette: list[str]
    duration: float
    width: int
    height: int
    intensity: float
    metaphor: str

    @property
    def name(self) -> str:
        return f"{self.index:02d}_{self.layout}_{'-'.join(self.icons[:3])}"


def sample_at(index: int) -> Sample:
    layout = LAYOUTS[(index - 1) % len(LAYOUTS)]
    icons = ICON_SETS[((index - 1) // len(LAYOUTS) + index - 1) % len(ICON_SETS)]
    palette = PALETTES[(index - 1) % len(PALETTES)]
    duration = 1.8 + ((index - 1) % 5) * 0.16
    metaphor = METAPHORS[(index - 1) % len(METAPHORS)]
    # Keep the asset landscape by default. It will be alpha-composited inside
    # the PIPI source window and can be scaled by the director.
    return Sample(
        index=index,
        layout=layout,
        icons=icons,
        palette=palette,
        duration=round(duration, 2),
        width=1280,
        height=720,
        intensity=round(0.62 + ((index - 1) % 7) * 0.045, 3),
        metaphor=metaphor,
    )


def build_spec(sample: Sample) -> dict[str, Any]:
    return {
        "schema": "pipi.overlay_asset.v1",
        "id": f"icon_motion_sample_{sample.index:02d}_{sample.layout}",
        "template": "icon_explainer",
        "width": sample.width,
        "height": sample.height,
        "fps": 30,
        "duration": sample.duration,
        "transparent": True,
        "alpha_format": "prores_4444_mov",
        "palette": sample.palette,
        "layout": sample.layout,
        "icon_motifs": sample.icons,
        "icon_scale": 0.074 if sample.layout in {"orbit", "radar"} else 0.066,
        "intensity": sample.intensity,
        "avoid_regions": [
            {"name": "subtitle_band", "x": 0.0, "y": 0.72, "w": 1.0, "h": 0.28},
            {"name": "top_brand_tag", "x": 0.34, "y": 0.0, "w": 0.32, "h": 0.10},
            {"name": "center_face_or_product", "x": 0.36, "y": 0.20, "w": 0.28, "h": 0.28},
        ],
        "preferred_regions": [
            {"name": "source_window_air", "x": 0.08, "y": 0.10, "w": 0.84, "h": 0.56},
        ],
        "design_prompt": {
            "visual_metaphor": sample.metaphor,
            "motion_language": [
                "icon nodes",
                "proof lines",
                "soft scan sweep",
                "short-form tech explainer overlay",
            ],
            "source_text_is_not_screen_text": True,
            "forbidden": [
                "full sentence on screen",
                "subtitle duplication",
                "text card",
                "fake brand logo",
                "PIPI frame",
                "bottom title",
            ],
        },
        "usage": {
            "role": "transparent_icon_motion_overlay",
            "can_overlay_real_footage": True,
            "can_insert_as_broll": True,
            "needs_subtitle_layer": False,
            "safe_for_source_window": True,
        },
    }


def run(cmd: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=str(cwd or ROOT), text=True, capture_output=True, check=False)


def ffprobe_has_alpha(path: Path) -> bool:
    proc = run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=pix_fmt,codec_name",
            "-of",
            "json",
            str(path),
        ]
    )
    if proc.returncode != 0:
        return False
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return False
    stream = (data.get("streams") or [{}])[0]
    pix_fmt = str(stream.get("pix_fmt") or "")
    codec = str(stream.get("codec_name") or "")
    return "a" in pix_fmt or codec == "prores"


def render_one(spec_path: Path, mov_path: Path, preview_path: Path) -> tuple[bool, str]:
    proc = run(
        [
            "node",
            str(RENDERER),
            "--spec",
            str(spec_path),
            "--out",
            str(mov_path),
            "--preview-out",
            str(preview_path),
        ],
        cwd=ROOT,
    )
    if proc.returncode != 0:
        return False, (proc.stderr or proc.stdout or "render failed")[-1200:]
    if not mov_path.exists() or not preview_path.exists():
        return False, "render command succeeded but output file is missing"
    if not ffprobe_has_alpha(mov_path):
        return False, "alpha/prores validation failed"
    return True, "ok"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=50)
    parser.add_argument("--out-dir", type=Path)
    parser.add_argument("--render", action="store_true")
    args = parser.parse_args()

    timestamp = time.strftime("%Y%m%d_%H%M%S")
    out_dir = args.out_dir or (DEFAULT_OUT / f"icon_motion_50_{timestamp}")
    specs_dir = out_dir / "specs"
    mov_dir = out_dir / "alpha_mov"
    preview_dir = out_dir / "previews"
    specs_dir.mkdir(parents=True, exist_ok=True)
    mov_dir.mkdir(parents=True, exist_ok=True)
    preview_dir.mkdir(parents=True, exist_ok=True)

    assets: list[dict[str, Any]] = []
    for index in range(1, args.count + 1):
        sample = sample_at(index)
        spec = build_spec(sample)
        spec_path = specs_dir / f"{sample.name}.json"
        mov_path = mov_dir / f"{sample.name}.mov"
        preview_path = preview_dir / f"{sample.name}.preview.mp4"
        spec_path.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
        item: dict[str, Any] = {
            "index": index,
            "name": sample.name,
            "layout": sample.layout,
            "icons": sample.icons,
            "spec_path": str(spec_path),
            "alpha_mov": str(mov_path),
            "preview_mp4": str(preview_path),
            "rendered": False,
            "alpha_ok": False,
        }
        if args.render:
            ok, message = render_one(spec_path, mov_path, preview_path)
            item["rendered"] = ok
            item["alpha_ok"] = ok
            item["message"] = message
            print(json.dumps({"index": index, "name": sample.name, "ok": ok, "message": message}, ensure_ascii=False), flush=True)
            if not ok:
                assets.append(item)
                break
        assets.append(item)

    manifest = {
        "schema": "pipi.icon_motion_samples.v1",
        "count_requested": args.count,
        "count_written": len(assets),
        "rendered_ok": sum(1 for item in assets if item.get("rendered")),
        "alpha_ok": sum(1 for item in assets if item.get("alpha_ok")),
        "out_dir": str(out_dir),
        "assets": assets,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"out_dir": str(out_dir), "manifest": str(out_dir / "manifest.json"), "rendered_ok": manifest["rendered_ok"]}, ensure_ascii=False))
    return 0 if not args.render or manifest["rendered_ok"] == args.count else 1


if __name__ == "__main__":
    raise SystemExit(main())
