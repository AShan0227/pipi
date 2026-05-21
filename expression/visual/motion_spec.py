"""MotionSpec renderer facade.

MotionSpec is the contract layer for optional Revideo/Motion Canvas rendering.
PIPI does not install Node packages here. A project can later provide:

  style/motion_renderer/render.mjs

with this CLI contract:

  node render.mjs --spec shot.motion.json --out shot.mp4 --width 1080 --height 1920 --fps 30 --duration 3.0

If the configured command or renderer is unavailable, this module falls back to
the existing local html_anim/image_motion path so the visual pipeline remains
deliverable.
"""
from __future__ import annotations

import json
import shlex
import shutil
import subprocess
from pathlib import Path
from typing import Any

from core.state import PipiState, Shot
from core.visual_spec import (
    MotionSpec,
    VisualSpec,
    compact_text,
    dump_visual_spec,
    parse_motion_spec,
    public_motion_spec,
    sanitize_public_text,
)
from expression.visual import html_anim, image_motion


def motion_renderer_config(state: PipiState | None) -> dict[str, Any]:
    output_cfg = ((state.config or {}).get("output", {}) if state and state.config else {}) or {}
    cfg = dict(output_cfg.get("motion_renderer") or {})
    cfg.setdefault("enabled", False)
    cfg.setdefault("command", "node")
    cfg.setdefault("entry", "./style/motion_renderer/render.mjs")
    cfg.setdefault("apply_to_existing_material", True)
    cfg.setdefault("fallback_to_original", True)
    cfg.setdefault("fallback_provider", "native")
    cfg.setdefault("timeout_seconds", 180)
    return cfg


def _resolution(state: PipiState | None) -> tuple[int, int, int]:
    try:
        if state and state.storyboard:
            width, height = state.storyboard.resolution
            return int(width), int(height), int(state.storyboard.fps)
    except Exception:
        pass
    return 1080, 1920, 30


def _command_tokens(command: object) -> list[str]:
    if isinstance(command, (list, tuple)):
        return [str(part) for part in command if str(part).strip()]
    raw = str(command or "").strip()
    return shlex.split(raw) if raw else []


def _command_exists(command: str) -> bool:
    path = Path(command).expanduser()
    if path.is_absolute() or "/" in command:
        return path.exists()
    return shutil.which(command) is not None


def _resolve_project_path(value: object) -> Path:
    path = Path(str(value or "")).expanduser()
    if path.is_absolute():
        return path
    return Path.cwd() / path


def _node_renderer_available(cfg: dict[str, Any]) -> tuple[bool, str]:
    if not cfg.get("enabled", False):
        return False, "disabled"
    tokens = _command_tokens(cfg.get("command"))
    if not tokens:
        return False, "empty command"
    if not _command_exists(tokens[0]):
        return False, f"missing command: {tokens[0]}"
    return True, "available"


def _motion_spec_path(out_path: str) -> Path:
    out_p = Path(out_path)
    return out_p.with_suffix(".motion.json")


def _render_with_node(spec: MotionSpec, shot: Shot, out_path: str, state: PipiState) -> bool:
    cfg = motion_renderer_config(state)
    available, reason = _node_renderer_available(cfg)
    if not available:
        state.add_decision(
            agent="visual.motion_spec",
            decision_type="node_renderer_skipped",
            chosen={"shot_id": shot.shot_id, "reason": reason},
            confidence=0.8,
        )
        return False

    width, height, fps = _resolution(state)
    duration = max(spec.duration or shot.duration, 0.5)
    spec_path = _motion_spec_path(out_path)
    spec_path.parent.mkdir(parents=True, exist_ok=True)
    spec_path.write_text(
        json.dumps(public_motion_spec(spec).model_dump(mode="json"), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    cmd = _command_tokens(cfg.get("command"))
    entry = str(cfg.get("entry") or "").strip()
    if entry:
        cmd.append(str(_resolve_project_path(entry)))
    cmd.extend(
        [
            "--spec",
            str(spec_path),
            "--out",
            out_path,
            "--width",
            str(width),
            "--height",
            str(height),
            "--fps",
            str(fps),
            "--duration",
            f"{duration:.3f}",
        ]
    )
    provider = str(cfg.get("provider") or "").strip()
    if provider:
        cmd.extend(["--provider", provider])

    timeout = float(cfg.get("timeout_seconds", 180))

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except Exception as exc:
        state.add_error(
            agent="visual.motion_spec",
            severity="warning",
            message=f"motion_spec Node renderer failed, falling back locally: {exc}",
        )
        return False

    if proc.returncode != 0 or not Path(out_path).exists():
        fallback_provider = str(cfg.get("fallback_provider") or "native").strip()
        if fallback_provider and provider and provider != fallback_provider:
            fallback_cmd = list(cmd)
            try:
                provider_index = fallback_cmd.index("--provider")
                fallback_cmd[provider_index + 1] = fallback_provider
            except (ValueError, IndexError):
                fallback_cmd.extend(["--provider", fallback_provider])
            try:
                Path(out_path).unlink(missing_ok=True)
                fallback_proc = subprocess.run(
                    fallback_cmd,
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                )
                if fallback_proc.returncode == 0 and Path(out_path).exists():
                    shot.asset_status = "ready_motion_spec"
                    state.add_decision(
                        agent="visual.motion_spec",
                        decision_type="node_renderer_provider_fallback_used",
                        chosen={
                            "shot_id": shot.shot_id,
                            "from_provider": provider,
                            "to_provider": fallback_provider,
                            "spec_path": str(spec_path),
                            "out_path": out_path,
                        },
                        rationale=(proc.stderr or proc.stdout or "")[:240],
                        confidence=0.78,
                    )
                    return True
            except Exception as exc:
                proc_stderr = f"{proc.stderr[:200]} | fallback {fallback_provider} failed: {exc}"
            else:
                proc_stderr = f"{proc.stderr[:200]} | fallback {fallback_provider} failed: {fallback_proc.stderr[:200]}"
        else:
            proc_stderr = proc.stderr[:240]
        state.add_error(
            agent="visual.motion_spec",
            severity="warning",
            message=f"motion_spec Node renderer unavailable, falling back locally: {proc_stderr[:320]}",
        )
        return False

    shot.asset_status = "ready_motion_spec"
    state.add_decision(
        agent="visual.motion_spec",
        decision_type="node_renderer_used",
        chosen={"shot_id": shot.shot_id, "spec_path": str(spec_path), "out_path": out_path},
        confidence=0.9,
    )
    return True


def visual_spec_from_motion(spec: MotionSpec) -> VisualSpec:
    public = public_motion_spec(spec)
    source = public.source_asset
    callout_items = [
        compact_text(callout.label or callout.text, 22)
        for callout in public.callouts
        if (callout.label or callout.text)
    ]
    beat_items = [
        compact_text(beat.text or f"{beat.action}:{beat.target}".strip(":"), 22)
        for beat in public.beats
        if (beat.text or beat.target)
    ]
    items = [item for item in [*callout_items, *beat_items] if item][:5]
    title = sanitize_public_text(source.title or source.url or source.asset_id)
    if not title:
        title = {
            "asset_focus": "证据焦点",
            "source_zoom": "来源细节",
            "source_stage": "来源细节",
            "callout_overlay": "关键标注",
            "metric_pop": "数字强调",
            "compare_slide": "对比推进",
            "brand_compare": "产品对比",
            "brand_asset_scene": "产品焦点",
            "tech_hud": "技术界面",
            "editorial_collage": "观点拼贴",
            "timeline_beat": "时间线",
            "process_reveal": "流程展开",
            "transition_bridge": "换个角度看",
            "takeaway_pulse": "重点判断",
        }.get(public.component, "结构动画")
    component = {
        "transition_bridge": "transition_card",
        "process_reveal": "process_card",
        "compare_slide": "compare_card",
        "brand_compare": "compare_card",
        "brand_asset_scene": "reaction_card",
        "source_stage": "source_card",
        "tech_hud": "process_card",
        "editorial_collage": "quote_card",
        "metric_pop": "data_card",
        "takeaway_pulse": "takeaway_card",
        "timeline_beat": "timeline_card",
    }.get(public.component, "source_card")
    body = "；".join(items[:3])
    return VisualSpec(
        component=component,  # type: ignore[arg-type]
        kicker="结构动画",
        title=compact_text(title, 44),
        subtitle=compact_text(public.preset.replace("_", " "), 58),
        body=compact_text(body, 84),
        source_name=compact_text(source.title or source.asset_id, 36),
        source_url=compact_text(source.url, 60),
        items=items,
        accent=public.accent,
    )


def _fallback_html_anim(spec: MotionSpec, shot: Shot, out_path: str, state: PipiState) -> bool:
    fallback_spec = visual_spec_from_motion(spec)
    original_prompt = shot.visual_prompt
    try:
        shot.visual_prompt = dump_visual_spec(
            fallback_spec.component,
            kicker=fallback_spec.kicker,
            title=fallback_spec.title,
            subtitle=fallback_spec.subtitle,
            body=fallback_spec.body,
            source_name=fallback_spec.source_name,
            source_url=fallback_spec.source_url,
            metrics=fallback_spec.metrics,
            items=fallback_spec.items,
            accent=fallback_spec.accent,
        )
        html_anim.render(shot, out_path, state)
        shot.asset_status = "ready_motion_spec_fallback_html_anim"
        state.add_decision(
            agent="visual.motion_spec",
            decision_type="local_renderer_used",
            chosen={"shot_id": shot.shot_id, "renderer": "html_anim"},
            confidence=0.75,
        )
        return True
    except Exception as exc:
        state.add_error(
            agent="visual.motion_spec",
            severity="warning",
            message=f"motion_spec html_anim fallback failed, using no-text motion: {exc}",
        )
        return False
    finally:
        shot.visual_prompt = original_prompt


def _fallback_image_motion(spec: MotionSpec, shot: Shot, out_path: str, state: PipiState) -> str:
    original_prompt = shot.visual_prompt
    original_overlay = shot.caption_overlay
    source = public_motion_spec(spec).source_asset
    prompt = "AI news documentary source material, structured motion focus, no readable text, no watermark"
    if source.title:
        prompt = f"{source.title}, {prompt}"
    try:
        shot.visual_prompt = prompt
        shot.caption_overlay = ""
        image_motion.render(shot, out_path, state)
        shot.asset_status = "ready_motion_spec_fallback_image_motion"
        return out_path
    finally:
        shot.visual_prompt = original_prompt
        shot.caption_overlay = original_overlay


def render(shot: Shot, out_path: str, state: PipiState) -> str:
    spec = parse_motion_spec(shot.visual_prompt)
    if not spec:
        raise RuntimeError("motion_spec requires a pipi.motion.v1 MotionSpec prompt")
    if not spec.duration:
        spec = spec.model_copy(update={"duration": max(shot.duration, 0.5)})

    if _render_with_node(spec, shot, out_path, state):
        return out_path
    if _fallback_html_anim(spec, shot, out_path, state):
        return out_path
    return _fallback_image_motion(spec, shot, out_path, state)


def render_motion_layer(shot: Shot, state: PipiState) -> bool:
    """Apply a MotionSpec to an already-rendered material shot.

    This is the production path for PIPI: director/material layers choose real
    video or screenshots first, ``motion_designer`` writes a MotionSpec, and the
    optional Node renderer adds camera motion/callouts without replacing the
    factual source visual.
    """
    cfg = motion_renderer_config(state)
    if not cfg.get("enabled", False) or not cfg.get("apply_to_existing_material", True):
        return False
    if not shot.motion_spec or not shot.asset_path:
        return False
    source_path = Path(str(shot.asset_path))
    if not source_path.exists():
        return False

    try:
        payload = dict(shot.motion_spec)
        source = dict(payload.get("source_asset") or {})
        source["path"] = str(source_path)
        if not source.get("kind") or source.get("kind") == "none":
            source["kind"] = "local_image" if source_path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".bmp"} else "local_video"
        payload["source_asset"] = source
        spec = MotionSpec.model_validate(payload)
    except Exception as exc:
        state.add_error(
            agent="visual.motion_spec",
            severity="warning",
            message=f"invalid shot.motion_spec skipped for {shot.shot_id}: {exc}",
        )
        return False

    output_path = source_path.with_name(f"{source_path.stem}.motion.mp4")
    previous_status = shot.asset_status
    if not _render_with_node(spec, shot, str(output_path), state):
        if cfg.get("fallback_to_original", True):
            shot.asset_path = str(source_path)
            shot.asset_status = previous_status
        return False
    shot.asset_path = str(output_path)
    shot.asset_status = "ready_motion_layer"
    state.add_decision(
        agent="visual.motion_spec",
        decision_type="motion_layer_applied",
        chosen={
            "shot_id": shot.shot_id,
            "source_path": str(source_path),
            "out_path": str(output_path),
            "component": spec.component,
            "preset": spec.preset,
        },
        confidence=0.86,
    )
    return True
