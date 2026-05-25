"""Code-driven explainer animation for concept shots.

This renderer is the PIPI-facing version of the vibe-motion idea: let the
director describe a concept, convert it into a small object/time-line spec, and
render it locally with Remotion instead of asking a video model to invent
readable charts or UI text.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from core.state import PipiState, Shot
from core.visual_spec import MotionAssetLayer, MotionBeat, MotionSpec, compact_text, parse_motion_spec, sanitize_public_text
from expression.visual import blank, motion_spec


_PUNCT_RE = re.compile(r"[，。！？!?；;、：:\s]+")
_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9.+#/-]{1,24}|[\u4e00-\u9fff]{2,8}|\d[\d,.]*(?:%|％|万|亿|倍|个|家|次)?")


def _config(state: PipiState) -> dict[str, Any]:
    cfg = (((state.config or {}).get("visual_generation", {}) or {}).get("vibe_motion", {}) or {}).copy()
    cfg.setdefault("enabled", True)
    cfg.setdefault("max_screen_text_chars", 8)
    cfg.setdefault("provider", "remotion")
    cfg.setdefault("accent", "#E83B46")
    cfg.setdefault("fallback_to_blank", True)
    return cfg


def _segment_text(shot: Shot, state: PipiState) -> str:
    if not state.final_script:
        return ""
    for segment in state.final_script.segments:
        if segment.seg_id == shot.segment_id:
            return sanitize_public_text(segment.text)
    return ""


def _visual_payload(raw: str) -> dict[str, Any]:
    text = (raw or "").strip()
    if not text.startswith("{"):
        return {}
    try:
        payload = json.loads(text)
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _clean_label(value: object, limit: int) -> str:
    text = sanitize_public_text(value)
    text = re.sub(r"https?://\S+", "", text)
    text = " ".join(_PUNCT_RE.split(text)).strip()
    return compact_text(text, max(2, limit)) if text else ""


def _tokens(text: str, *, limit: int, max_items: int) -> list[str]:
    out: list[str] = []
    for match in _TOKEN_RE.findall(text or ""):
        token = _clean_label(match, limit)
        if not token or token in out:
            continue
        if token.lower() in {"http", "https", "com", "www"}:
            continue
        out.append(token)
        if len(out) >= max_items:
            break
    return out


def _headline(raw_prompt: str, segment_text: str, limit: int) -> str:
    payload = _visual_payload(raw_prompt)
    for key in ("headline", "title", "topic", "concept"):
        label = _clean_label(payload.get(key), 12)
        if label:
            return label
    for part in _PUNCT_RE.split(sanitize_public_text(raw_prompt)):
        label = _clean_label(part, 12)
        if 2 <= len(label) <= 12:
            return label
    tokens = _tokens(segment_text, limit=limit, max_items=3)
    if tokens:
        return compact_text(" ".join(tokens), 12)
    return "科普动画"


def _steps(raw_prompt: str, segment_text: str, limit: int) -> list[str]:
    payload = _visual_payload(raw_prompt)
    raw_steps = payload.get("steps") or payload.get("nodes") or payload.get("items")
    steps: list[str] = []
    if isinstance(raw_steps, list):
        for item in raw_steps:
            if isinstance(item, dict):
                item = item.get("label") or item.get("title") or item.get("text") or item.get("name")
            label = _clean_label(item, limit)
            if label and label not in steps:
                steps.append(label)
    if len(steps) < 4:
        steps.extend(token for token in _tokens(f"{raw_prompt} {segment_text}", limit=limit, max_items=5) if token not in steps)
    if len(steps) < 4:
        steps.extend(["脚本", "对象", "时间轴", "渲染"])
    return steps[:5]


def _keywords(raw_prompt: str, segment_text: str, limit: int) -> list[str]:
    payload = _visual_payload(raw_prompt)
    raw_keywords = payload.get("keywords") or payload.get("badges")
    keywords: list[str] = []
    if isinstance(raw_keywords, list):
        keywords = [_clean_label(item, limit) for item in raw_keywords]
    if len([kw for kw in keywords if kw]) < 3:
        keywords.extend(_tokens(f"{raw_prompt} {segment_text}", limit=limit, max_items=6))
    defaults = ["结构化", "可调参", "本地渲染"]
    out: list[str] = []
    for item in [*keywords, *defaults]:
        label = _clean_label(item, limit)
        if label and label not in out:
            out.append(label)
        if len(out) >= 3:
            break
    return out


def build_vibe_motion_spec(shot: Shot, state: PipiState, raw_prompt: str | None = None) -> MotionSpec:
    """Create a Remotion-ready MotionSpec from director text or JSON."""
    raw = raw_prompt if raw_prompt is not None else shot.visual_prompt or ""
    existing = parse_motion_spec(raw)
    if existing:
        return existing.model_copy(update={"style_package": "vibe_motion_explainer"})

    cfg = _config(state)
    text_limit = int(cfg.get("max_screen_text_chars") or 8)
    segment_text = _segment_text(shot, state)
    headline = _headline(raw, segment_text, text_limit)
    steps = _steps(raw, segment_text, text_limit)
    keywords = _keywords(raw, segment_text, text_limit)

    layers: list[MotionAssetLayer] = [
        MotionAssetLayer(id="headline", type="headline", text=headline, x=0.5, y=0.24, z=5),
        *[
            MotionAssetLayer(id=f"kw_{index + 1}", type="keyword", text=label, x=0.18 + index * 0.27, y=0.36, z=6)
            for index, label in enumerate(keywords)
        ],
        *[
            MotionAssetLayer(id=f"node_{index + 1}", type="node", text=label, x=0.18 + index * 0.15, y=0.49, z=4)
            for index, label in enumerate(steps)
        ],
        MotionAssetLayer(id="formula", type="formula", text="Prompt -> Code -> Scene -> Video", x=0.5, y=0.82, z=6),
    ]
    duration = max(shot.duration or 4.0, 3.0)
    beats = [
        MotionBeat(at=0.0, duration=0.5, action="reveal", target="headline", text=headline),
        *[
            MotionBeat(at=0.9 + index * 0.28, duration=0.36, action="reveal", target=f"node_{index + 1}", text=label)
            for index, label in enumerate(steps)
        ],
        MotionBeat(at=max(1.8, duration - 1.3), duration=0.8, action="accent", target="timeline", text="local render"),
    ]
    return MotionSpec(
        component="tech_hud",
        preset="process_steps",
        source_asset={"kind": "none", "title": headline},
        focus_rect={"x": 0.08, "y": 0.18, "w": 0.84, "h": 0.68},
        beats=beats,
        accent=str(cfg.get("accent") or "#E83B46"),
        duration=duration,
        fit_mode="contain",
        look="news_clean",
        camera_motion="none",
        style_package="vibe_motion_explainer",
        asset_layers=layers,
    )


def render(shot: Shot, out_path: str, state: PipiState) -> str:
    cfg = _config(state)
    if not cfg.get("enabled", True):
        blank.render(shot, out_path, state)
        shot.asset_status = "ready_animation_disabled_blank"
        return out_path

    spec = build_vibe_motion_spec(shot, state)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    original_provider = (((state.config or {}).get("output", {}) or {}).get("motion_renderer", {}) or {}).get("provider")
    if cfg.get("provider"):
        state.config.setdefault("output", {}).setdefault("motion_renderer", {})["provider"] = str(cfg.get("provider"))
    try:
        if motion_spec._render_with_node(spec, shot, out_path, state):
            shot.asset_status = "ready_vibe_motion"
            shot.caption_overlay = ""
            state.add_decision(
                agent="visual.vibe_motion",
                decision_type="explainer_rendered",
                chosen={
                    "shot_id": shot.shot_id,
                    "out_path": out_path,
                    "style_package": spec.style_package,
                    "component": spec.component,
                    "preset": spec.preset,
                },
                rationale="用本地 Remotion 程序化渲染科普动画，避免视频模型生成乱码文字。",
                confidence=0.86,
            )
            return out_path
    finally:
        if original_provider is not None:
            state.config.setdefault("output", {}).setdefault("motion_renderer", {})["provider"] = original_provider

    if cfg.get("fallback_to_blank", True):
        blank.render(shot, out_path, state)
        shot.asset_status = "ready_no_material_blank"
        return out_path
    raise RuntimeError("vibe_motion renderer unavailable")
