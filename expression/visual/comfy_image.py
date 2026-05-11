"""ComfyUI-backed concept image renderer.

This engine is intentionally opt-in. It is for generated concept visuals only,
after real material has been tried. If ComfyUI is disabled or unavailable, the
visual pipeline falls back to the local no-text image_motion template.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from apis.comfyui_client import ComfyUIClient, ComfyUIError, load_workflow_template
from core.state import PipiState, Shot
from expression.visual.image_motion import _enrich_prompt_for_image, _static_hold


def _cfg(state: PipiState) -> dict:
    return dict(((state.config or {}).get("visual_generation", {}) or {}).get("comfyui", {}) or {})


def _enabled(state: PipiState) -> bool:
    cfg = _cfg(state)
    return bool(cfg.get("enabled", False))


def _prompt_for_shot(shot: Shot, state: PipiState) -> str:
    segment_text = ""
    if state.final_script:
        segment = next((seg for seg in state.final_script.segments if seg.seg_id == shot.segment_id), None)
        segment_text = segment.text if segment else ""
    prompt = " ".join(part for part in [shot.visual_prompt, shot.caption_overlay, segment_text] if part)
    return prompt.strip() or "AI news concept visual, documentary style, no text, no watermark"


def render(shot: Shot, out_path: str, state: PipiState) -> str:
    cfg = _cfg(state)
    if not _enabled(state):
        raise ComfyUIError("ComfyUI renderer is disabled")
    if cfg.get("strict_source_boundary", True) and shot.visual_engine != "comfy_image":
        raise ComfyUIError("ComfyUI can only render explicit comfy_image shots")

    workflow_path = str(cfg.get("workflow_path") or "").strip()
    if not workflow_path:
        raise ComfyUIError("ComfyUI workflow_path is not configured")

    sb = state.storyboard
    width, height = sb.resolution if sb else (1080, 1920)
    fps = sb.fps if sb else 30
    duration = max(shot.duration, 0.5)
    prompt = _enrich_prompt_for_image(_prompt_for_shot(shot, state))
    negative = str(cfg.get("negative_prompt") or "readable text, watermark, logo, distorted UI")
    seed = int(cfg.get("seed") or int(hashlib.sha1(prompt.encode("utf-8")).hexdigest()[:8], 16))

    image_dir = Path(state.config.get("cache_dir", "./data/cache")) / "comfyui"
    image_dir.mkdir(parents=True, exist_ok=True)
    image_path = image_dir / f"{hashlib.md5(f'{prompt}|{seed}'.encode('utf-8')).hexdigest()[:16]}.png"

    client = ComfyUIClient(
        str(cfg.get("base_url") or "http://127.0.0.1:8188"),
        timeout=float(cfg.get("request_timeout_seconds") or 60),
    )
    if not client.is_available():
        raise ComfyUIError("ComfyUI server is not available")

    if not image_path.exists():
        workflow = load_workflow_template(workflow_path)
        client.generate_image_from_workflow(
            workflow,
            prompt=prompt,
            negative_prompt=negative,
            width=int(cfg.get("width") or min(width, 1024)),
            height=int(cfg.get("height") or min(height, 1024)),
            seed=seed,
            timeout_seconds=float(cfg.get("timeout_seconds") or 180),
            out_path=image_path,
        )

    out = Path(out_path)
    ok = _static_hold(image_path, out, duration=duration, width=width, height=height, fps=fps)
    if not ok:
        raise ComfyUIError("ComfyUI image-to-video encoding failed")

    shot.asset_status = "ready_generated_comfyui"
    state.add_decision(
        agent="visual.comfyui",
        decision_type="generated_concept_visual",
        chosen={
            "shot_id": shot.shot_id,
            "base_url": client.base_url,
            "workflow_path": workflow_path,
            "image_path": str(image_path),
        },
        rationale="ComfyUI is used only for explicit generated concept visuals, not factual evidence.",
        confidence=0.7,
    )
    return str(out)
