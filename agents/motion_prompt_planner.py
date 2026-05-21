"""Motion prompt planner - expand narration/material context into motion JSON.

This agent is the missing layer between script/director and renderer. It does
not render anything and does not invent evidence. It writes a constrained,
template-backed ``pipi.motion_prompt.v1`` plan for each eligible shot, so later
renderers can produce more intentional motion without relying on vague text
prompts.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from core.state import PipiState, Segment, Shot
from core.visual_spec import compact_text, sanitize_public_text


REAL_MATERIAL_ENGINES = {"broll", "clip_search", "screenshot", "screen_capture"}
GENERATED_MOTION_ENGINES = {"code_video", "image_motion", "freeze_frame", "reaction"}
ELIGIBLE_ENGINES = REAL_MATERIAL_ENGINES | GENERATED_MOTION_ENGINES
SCHEMA = "pipi.motion_prompt.v1"
_URL_RE = re.compile(r"https?://[^\s)]+")
_PUNCT_RE = re.compile(r"[，。！？!?；;、：:\s]+")
_NUMBER_RE = re.compile(r"\d[\d,.]*(?:%|％|万|亿|美元|元|家|个|次|倍|K|M|B)?", re.I)
_BRAND_CANDIDATES = [
    "OpenAI", "ChatGPT", "Anthropic", "Claude", "Claude Code", "Google", "Gemini",
    "DeepSeek", "Cursor", "GitHub", "Microsoft", "Copilot", "Meta", "Llama",
    "Perplexity", "Mistral", "Qwen", "Kimi", "Moonshot", "ByteDance", "豆包",
    "阿里", "腾讯", "百度", "字节", "DeepSeek-TUI", "NVIDIA", "Cosmos",
    "Hugging Face", "Diffusers", "LoRA", "DoRA", "Sora", "Runway", "Veo",
]


TEMPLATE_CATALOG: dict[str, dict[str, Any]] = {
    "brand_cover_collision": {
        "intent": "icon_led_cold_open",
        "component": "brand_asset_scene",
        "preset": "brand_cover_collision",
        "motion": {
            "enter": "logo_stage_flash",
            "camera": "snap_zoom_depth",
            "emphasis": "hero_icon_collision",
            "exit": "whip_cut",
            "easing": "easeOutBack",
        },
        "beats": [
            {"at": 0.0, "duration_ratio": 0.08, "action": "cut", "target": "flash"},
            {"at_ratio": 0.08, "duration_ratio": 0.22, "action": "reveal", "target": "hero_icon"},
            {"at_ratio": 0.28, "duration_ratio": 0.18, "action": "accent", "target": "side_icons"},
            {"at_ratio": 0.58, "duration_ratio": 0.24, "action": "pulse", "target": "headline"},
        ],
    },
    "source_stage_highlight": {
        "intent": "evidence_stage_highlight",
        "component": "source_stage",
        "preset": "source_stage_highlight",
        "motion": {
            "enter": "browser_stage_in",
            "camera": "scan_then_punch_in",
            "emphasis": "source_highlight_box",
            "exit": "cut",
            "easing": "easeOutCubic",
        },
        "beats": [
            {"at": 0.0, "duration_ratio": 0.16, "action": "hold", "target": "source"},
            {"at_ratio": 0.22, "duration_ratio": 0.42, "action": "zoom", "target": "evidence"},
            {"at_ratio": 0.58, "duration_ratio": 0.24, "action": "callout", "target": "source_label"},
        ],
    },
    "brand_compare_board": {
        "intent": "icon_led_product_compare",
        "component": "brand_compare",
        "preset": "brand_compare_board",
        "motion": {
            "enter": "split_whip",
            "camera": "locked",
            "emphasis": "vs_icon_board",
            "exit": "cut",
            "easing": "easeOutCubic",
        },
        "beats": [
            {"at": 0.0, "duration_ratio": 0.18, "action": "reveal", "target": "left_icon"},
            {"at_ratio": 0.30, "duration_ratio": 0.18, "action": "reveal", "target": "right_icon"},
            {"at_ratio": 0.52, "duration_ratio": 0.26, "action": "accent", "target": "contrast_badge"},
        ],
    },
    "metric_icon_hit": {
        "intent": "metric_impact_with_icon",
        "component": "metric_pop",
        "preset": "metric_icon_hit",
        "motion": {
            "enter": "impact_pop",
            "camera": "locked",
            "emphasis": "number_badge_over_icon",
            "exit": "cut",
            "easing": "easeOutBack",
        },
        "beats": [
            {"at": 0.0, "duration_ratio": 0.12, "action": "reveal", "target": "number"},
            {"at_ratio": 0.18, "duration_ratio": 0.22, "action": "pulse", "target": "number"},
            {"at_ratio": 0.52, "duration_ratio": 0.24, "action": "accent", "target": "unit_label"},
        ],
    },
    "glitch_turn_cut": {
        "intent": "opinion_reversal_with_glitch",
        "component": "transition_bridge",
        "preset": "glitch_turn_cut",
        "motion": {
            "enter": "glitch_whip",
            "camera": "handheld_snap",
            "emphasis": "judgement_badge",
            "exit": "whip_cut",
            "easing": "easeOutCubic",
        },
        "beats": [
            {"at": 0.0, "duration_ratio": 0.12, "action": "cut", "target": "glitch"},
            {"at_ratio": 0.16, "duration_ratio": 0.24, "action": "reveal", "target": "bubble"},
            {"at_ratio": 0.45, "duration_ratio": 0.20, "action": "pulse", "target": "judgement"},
        ],
    },
    "takeaway_asset_stack": {
        "intent": "icon_led_takeaway",
        "component": "takeaway_pulse",
        "preset": "takeaway_asset_stack",
        "motion": {
            "enter": "stack_rise",
            "camera": "locked",
            "emphasis": "final_badge_stack",
            "exit": "fade",
            "easing": "easeOutCubic",
        },
        "beats": [
            {"at": 0.0, "duration_ratio": 0.18, "action": "reveal", "target": "asset_stack"},
            {"at_ratio": 0.42, "duration_ratio": 0.24, "action": "pulse", "target": "takeaway"},
        ],
    },
    "mascot_bubble_commentary": {
        "intent": "product_character_commentary",
        "component": "brand_asset_scene",
        "preset": "mascot_bubble_commentary",
        "motion": {
            "enter": "icon_bounce",
            "camera": "locked",
            "emphasis": "speech_bubble_pop",
            "exit": "cut",
            "easing": "easeOutBack",
        },
        "beats": [
            {"at": 0.0, "duration_ratio": 0.18, "action": "reveal", "target": "hero_icon"},
            {"at_ratio": 0.28, "duration_ratio": 0.18, "action": "callout", "target": "bubble_1"},
            {"at_ratio": 0.52, "duration_ratio": 0.18, "action": "callout", "target": "bubble_2"},
        ],
    },
    "cold_open_flash": {
        "intent": "cold_open_attention_grab",
        "component": "transition_bridge",
        "preset": "cold_open_flash",
        "motion": {
            "enter": "hard_flash",
            "camera": "snap_zoom",
            "emphasis": "large_keyword_impact",
            "exit": "whip_cut",
            "easing": "easeOutBack",
        },
        "beats": [
            {"at": 0.0, "duration_ratio": 0.10, "action": "cut", "target": "black"},
            {"at_ratio": 0.06, "duration_ratio": 0.22, "action": "reveal", "target": "keyword"},
            {"at_ratio": 0.22, "duration_ratio": 0.28, "action": "pulse", "target": "keyword"},
            {"at_ratio": 0.66, "duration_ratio": 0.18, "action": "cut", "target": "next"},
        ],
    },
    "source_zoom_scan": {
        "intent": "evidence_source_focus",
        "component": "source_zoom",
        "preset": "scan_reveal",
        "motion": {
            "enter": "soft_fade",
            "camera": "scan_then_punch_in",
            "emphasis": "underline_evidence",
            "exit": "cut",
            "easing": "easeOutCubic",
        },
        "beats": [
            {"at": 0.0, "duration_ratio": 0.14, "action": "hold", "target": "source"},
            {"at_ratio": 0.22, "duration_ratio": 0.44, "action": "zoom", "target": "evidence"},
            {"at_ratio": 0.58, "duration_ratio": 0.22, "action": "callout", "target": "evidence"},
        ],
    },
    "number_hit": {
        "intent": "metric_impact",
        "component": "metric_pop",
        "preset": "number_hit",
        "motion": {
            "enter": "impact_pop",
            "camera": "locked",
            "emphasis": "large_number_shock",
            "exit": "cut",
            "easing": "easeOutBack",
        },
        "beats": [
            {"at": 0.0, "duration_ratio": 0.12, "action": "reveal", "target": "number"},
            {"at_ratio": 0.18, "duration_ratio": 0.24, "action": "pulse", "target": "number"},
            {"at_ratio": 0.54, "duration_ratio": 0.22, "action": "accent", "target": "context"},
        ],
    },
    "opinion_whip": {
        "intent": "opinion_turn",
        "component": "transition_bridge",
        "preset": "opinion_whip",
        "motion": {
            "enter": "whip",
            "camera": "handheld_snap",
            "emphasis": "judgement_cut",
            "exit": "whip_cut",
            "easing": "easeOutCubic",
        },
        "beats": [
            {"at": 0.0, "duration_ratio": 0.14, "action": "cut", "target": "turn"},
            {"at_ratio": 0.16, "duration_ratio": 0.24, "action": "reveal", "target": "keyword"},
            {"at_ratio": 0.48, "duration_ratio": 0.20, "action": "pulse", "target": "judgement"},
        ],
    },
    "material_slow_push": {
        "intent": "real_material_context",
        "component": "asset_focus",
        "preset": "slow_push",
        "motion": {
            "enter": "match_cut",
            "camera": "slow_push_or_pan",
            "emphasis": "source_presence",
            "exit": "soft_fade",
            "easing": "easeInOutSine",
        },
        "beats": [
            {"at": 0.0, "duration_ratio": 0.16, "action": "hold", "target": "asset"},
            {"at_ratio": 0.25, "duration_ratio": 0.55, "action": "pan", "target": "asset"},
        ],
    },
    "metric_pulse": {
        "intent": "emphasize_metric",
        "component": "metric_pop",
        "preset": "takeaway_hit",
        "motion": {
            "enter": "slide_up",
            "camera": "locked",
            "emphasis": "counter_pop",
            "exit": "cut",
            "easing": "easeOutBack",
        },
        "beats": [
            {"at": 0.0, "duration_ratio": 0.18, "action": "reveal", "target": "metric"},
            {"at_ratio": 0.38, "duration_ratio": 0.28, "action": "accent", "target": "number"},
        ],
    },
    "split_compare": {
        "intent": "compare_two_sides",
        "component": "compare_slide",
        "preset": "split_compare",
        "motion": {
            "enter": "wipe",
            "camera": "locked",
            "emphasis": "split_line",
            "exit": "cut",
            "easing": "easeOutCubic",
        },
        "beats": [
            {"at": 0.0, "duration_ratio": 0.18, "action": "reveal", "target": "left"},
            {"at_ratio": 0.32, "duration_ratio": 0.18, "action": "reveal", "target": "right"},
            {"at_ratio": 0.56, "duration_ratio": 0.24, "action": "accent", "target": "contrast"},
        ],
    },
    "timeline_snap": {
        "intent": "sequence_or_process",
        "component": "timeline_beat",
        "preset": "timeline_snap",
        "motion": {
            "enter": "slide",
            "camera": "locked",
            "emphasis": "step_snap",
            "exit": "cut",
            "easing": "easeOutCubic",
        },
        "beats": [
            {"at": 0.0, "duration_ratio": 0.18, "action": "reveal", "target": "step_1"},
            {"at_ratio": 0.34, "duration_ratio": 0.18, "action": "reveal", "target": "step_2"},
            {"at_ratio": 0.62, "duration_ratio": 0.18, "action": "reveal", "target": "step_3"},
        ],
    },
    "takeaway_hit": {
        "intent": "takeaway_emphasis",
        "component": "takeaway_pulse",
        "preset": "takeaway_hit",
        "motion": {
            "enter": "hard_cut",
            "camera": "locked",
            "emphasis": "single_phrase_pulse",
            "exit": "fade",
            "easing": "easeOutCubic",
        },
        "beats": [
            {"at": 0.0, "duration_ratio": 0.18, "action": "reveal", "target": "takeaway"},
            {"at_ratio": 0.45, "duration_ratio": 0.22, "action": "pulse", "target": "keyword"},
        ],
    },
}


def _config(state: PipiState) -> dict[str, Any]:
    cfg = dict(((state.config or {}).get("motion_prompt_planner", {}) or {}))
    cfg.setdefault("enabled", True)
    cfg.setdefault("apply_to_engines", sorted(ELIGIBLE_ENGINES))
    cfg.setdefault("max_screen_text_chars", 8)
    cfg.setdefault("max_callouts", 2)
    cfg.setdefault("llm_enrich", False)
    cfg.setdefault("write_report", True)
    cfg.setdefault("safe_area", "mobile_portrait")
    return cfg


def _segment_by_id(state: PipiState) -> dict[str, Segment]:
    if not state.final_script:
        return {}
    return {segment.seg_id: segment for segment in state.final_script.segments}


def _json_prompt(prompt: str | None) -> dict[str, Any]:
    raw = (prompt or "").strip()
    if not raw.startswith("{"):
        return {}
    try:
        payload = json.loads(raw)
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _source_asset(shot: Shot) -> dict[str, Any]:
    payload = _json_prompt(shot.visual_prompt)
    source = {
        "kind": str(payload.get("kind") or ""),
        "asset_id": str(payload.get("asset_id") or payload.get("material_id") or ""),
        "path": str(payload.get("local_path") or payload.get("path") or payload.get("video_path") or ""),
        "url": str(payload.get("source_url") or payload.get("url") or ""),
        "title": sanitize_public_text(payload.get("title") or payload.get("source_title") or payload.get("description") or ""),
        "attribution": sanitize_public_text(payload.get("attribution") or ""),
    }
    if not source["url"]:
        match = _URL_RE.search(shot.visual_prompt or "")
        source["url"] = match.group(0).rstrip("),.;，。") if match else ""
    if not source["kind"]:
        if shot.visual_engine == "screenshot":
            source["kind"] = "web_screenshot"
        elif shot.visual_engine in {"broll", "clip_search"}:
            source["kind"] = "open_video" if source["url"] or source["path"] else "local_video"
        elif shot.visual_engine == "screen_capture":
            source["kind"] = "screen_capture"
        else:
            source["kind"] = "none"
    return source


def _weighted_len(text: str) -> float:
    total = 0.0
    for ch in str(text or ""):
        if "\u4e00" <= ch <= "\u9fff":
            total += 1.0
        elif ch.isdigit():
            total += 0.56
        elif ch.isspace() or ch in ",.，。":
            total += 0.25
        else:
            total += 0.62
    return total


def _keywords(text: str, *, max_chars: int, forbidden: str = "") -> list[str]:
    clean = sanitize_public_text(text)
    clean = _URL_RE.sub("", clean)
    forbidden_clean = sanitize_public_text(forbidden)
    candidates: list[str] = []

    for match in _NUMBER_RE.finditer(clean):
        if match.start() > 0 and clean[match.start() - 1].lower() == "v":
            continue
        candidates.append(match.group(0))

    for token in _PUNCT_RE.split(clean):
        token = token.strip(" “”，。！？!?:：;；、")
        if not token or token == forbidden_clean:
            continue
        if len(token) < 2:
            continue
        if _weighted_len(token) <= max_chars:
            candidates.append(token)
        else:
            for piece in re.split(r"[\s/｜|_-]+", token):
                piece = piece.strip()
                if 2 <= len(piece) and _weighted_len(piece) <= max_chars:
                    candidates.append(piece)

    out: list[str] = []
    seen = set()
    for item in candidates:
        item = compact_text(item, max_chars)
        if not item or item in seen:
            continue
        seen.add(item)
        out.append(item)
    return out[:6]


def _has_number(text: str) -> bool:
    return bool(_NUMBER_RE.search(text or ""))


def _brand_entities(text: str) -> list[str]:
    raw = str(text or "")
    found: list[tuple[int, int, str]] = []
    for brand in _BRAND_CANDIDATES:
        for match in re.finditer(rf"(?<![A-Za-z0-9]){re.escape(brand)}(?![A-Za-z0-9])", raw, re.I):
            found.append((match.start(), match.end(), brand))
    found.sort(key=lambda item: (item[0], -(item[1] - item[0]), item[2].lower()))
    out: list[str] = []
    spans: list[tuple[int, int]] = []
    seen = set()
    for start, end, item in found:
        if any(start < prev_end and end > prev_start for prev_start, prev_end in spans):
            continue
        key = item.lower()
        if key in seen:
            continue
        seen.add(key)
        spans.append((start, end))
        out.append(item)
    return out[:4]


def _is_compare(text: str) -> bool:
    return bool(re.search(r"(对比|相比| versus | vs\\.? |一边|另一边|超过|不如|差距|竞争|低很多|更强|更弱|谁更|不是.+而是|从.+到|更像)", text or "", re.I))


def _is_sequence(text: str) -> bool:
    return bool(re.search(r"(第一|第二|第三|先|然后|接着|最后|时间线|流程|步骤|路径|从.+到)", text or "", re.I))


def _is_takeaway(segment: Segment | None, text: str) -> bool:
    purpose = str(segment.purpose if segment else "").lower()
    return purpose in {"outro", "takeaway", "punchline", "opinion"} or bool(re.search(r"(所以|真正|关键|结论|信号|重点|记住)", text or ""))


def _template_for(shot: Shot, segment: Segment | None) -> str:
    text = " ".join([segment.text if segment else "", segment.visual_hint if segment else "", shot.visual_prompt or ""])
    purpose = str(segment.purpose if segment else "").lower()
    brands = _brand_entities(text)
    if purpose == "hook":
        return "brand_cover_collision"
    if _is_compare(text):
        return "brand_compare_board" if len(brands) >= 1 else "split_compare"
    if (purpose in {"data", "metric", "number"} or shot.visual_engine == "code_video") and _has_number(text):
        return "metric_icon_hit"
    if shot.visual_engine == "screenshot":
        return "source_stage_highlight"
    if _is_sequence(text):
        return "timeline_snap"
    if purpose in {"data", "metric", "number"} or (shot.visual_engine == "code_video" and _has_number(text)):
        return "metric_icon_hit"
    if purpose in {"counter", "reveal", "turn", "opinion_turn"} and not _is_compare(text):
        return "mascot_bubble_commentary" if brands else "glitch_turn_cut"
    if _is_takeaway(segment, text):
        return "takeaway_asset_stack"
    if shot.visual_engine in {"broll", "clip_search", "screen_capture"}:
        return "material_slow_push"
    if _has_number(text):
        return "metric_icon_hit"
    return "material_slow_push"


def _frontier_template_override(template_name: str, *, index: int, text: str, segment: Segment | None, brands: list[str]) -> str:
    """Guarantee a varied editorial motion package across source-heavy videos."""
    purpose = str(segment.purpose if segment else "").lower()
    if template_name == "source_stage_highlight":
        return template_name
    if (
        purpose in {"reveal", "counter", "turn", "opinion_turn"}
        and template_name not in {"brand_cover_collision", "metric_icon_hit", "number_hit"}
        and (template_name != "brand_compare_board" or not brands)
    ):
        return "glitch_turn_cut"
    if template_name in {"cold_open_flash", "brand_cover_collision", "split_compare", "brand_compare_board", "metric_icon_hit", "number_hit"}:
        return template_name
    if template_name == "material_slow_push" and index in {2, 3}:
        return "brand_compare_board"
    if template_name == "material_slow_push" and brands:
        return "mascot_bubble_commentary"
    if template_name not in {"glitch_turn_cut", "mascot_bubble_commentary"} and (
        purpose in {"reveal", "counter", "turn", "opinion", "punchline"}
        or re.search(r"(但|问题|风险|争议|别只|其实|真正|不是)", text or "")
    ):
        return "glitch_turn_cut"
    return template_name


def _pace_for(index: int, shot: Shot, segment: Segment | None) -> str:
    if index == 0 or str(segment.purpose if segment else "").lower() == "hook":
        return "hook_fast"
    duration = float(shot.duration or 0.0)
    if duration >= 4.5:
        return "steady_explain"
    if duration <= 1.8:
        return "quick_cut"
    return "evidence_steady"


def _beat_seconds(state: PipiState, shot: Shot, *, index: int) -> list[float]:
    duration = max(float(shot.duration or 0.5), 0.5)
    beat_map = list(state.storyboard.bgm_beat_map if state.storyboard else [])
    if beat_map:
        offset = sum(max(float(prev.duration or 0.0), 0.0) for prev in state.storyboard.shots[:index])
        local = [round(float(beat) - offset, 3) for beat in beat_map if offset <= float(beat) <= offset + duration]
        if local:
            return local[:5]
    return [0.0, round(duration * 0.38, 3), round(duration * 0.72, 3)]


def _beats_from_template(template: dict[str, Any], duration: float, screen_text: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for beat in template.get("beats") or []:
        at = float(beat.get("at", beat.get("at_ratio", 0.0) * duration))
        dur = float(beat.get("duration", beat.get("duration_ratio", 0.2) * duration))
        item = {
            "at": round(max(0.0, min(at, duration)), 3),
            "duration": round(max(0.08, min(dur, duration)), 3),
            "action": beat.get("action") or "hold",
            "target": beat.get("target") or "",
        }
        if screen_text and item["action"] in {"callout", "accent", "pulse"}:
            item["text"] = screen_text
        out.append(item)
    return out


def _motion_spec_draft(
    *,
    template: dict[str, Any],
    shot: Shot,
    screen_text: str,
    callouts: list[dict[str, Any]],
    asset_layers: list[dict[str, Any]],
    transition_in: str,
    transition_out: str,
    fit_mode: str,
    look: str,
    camera_motion: str,
) -> dict[str, Any]:
    duration = max(float(shot.duration or 0.5), 0.5)
    return {
        "visual_spec": "pipi.motion.v1",
        "component": template["component"],
        "preset": template["preset"],
        "focus_rect": {"x": 0.04, "y": 0.05, "w": 0.92, "h": 0.78},
        "callouts": callouts,
        "transition_in": transition_in,
        "transition_out": transition_out,
        "beats": _beats_from_template(template, duration, screen_text),
        "duration": duration,
        "fit_mode": fit_mode,
        "look": look,
        "camera_motion": camera_motion,
        "style_package": "frontier_editorial",
        "asset_layers": asset_layers,
    }


def _asset_layers_for(template_name: str, brands: list[str], labels: list[str], source: dict[str, Any]) -> list[dict[str, Any]]:
    primary = brands[0] if brands else (labels[0] if labels else source.get("title") or "PIPI")
    secondary = brands[1] if len(brands) > 1 else (labels[1] if len(labels) > 1 else "证据")
    label_1 = labels[0] if labels else "重点"
    label_2 = labels[1] if len(labels) > 1 else "对比"
    layers: list[dict[str, Any]] = []

    def layer(id_: str, type_: str, text: str, x: float, y: float, scale: float = 1.0, z: int = 0, enter: str = "pop") -> dict[str, Any]:
        return {
            "id": id_,
            "type": type_,
            "text": compact_text(text, 12),
            "x": x,
            "y": y,
            "scale": scale,
            "z": z,
            "enter": enter,
            "license_status": "generated_owned" if type_ != "brand_icon" else "reference_label_only",
            "usage_scope": ["preview"],
        }

    if template_name == "brand_cover_collision":
        layers.extend([
            layer("hero", "brand_icon", primary, 0.50, 0.42, 1.22, 3, "pop_blur"),
            layer("left", "brand_icon", secondary, 0.25, 0.54, 0.72, 2, "slide_left"),
            layer("headline", "headline", label_1, 0.50, 0.70, 1.0, 4, "scale_punch"),
        ])
        if len(brands) > 2:
            layers.append(layer("right", "brand_icon", brands[2], 0.75, 0.50, 0.76, 2, "slide_right"))
    elif template_name == "brand_compare_board":
        layers.extend([
            layer("left_brand", "brand_icon", primary, 0.30, 0.42, 0.96, 2, "slide_left"),
            layer("right_brand", "brand_icon", secondary, 0.70, 0.42, 0.96, 2, "slide_right"),
            layer("vs", "metric_bar", "VS", 0.50, 0.43, 1.0, 3, "scale_punch"),
            layer("bubble", "speech_bubble", label_1, 0.50, 0.66, 1.0, 4, "pop"),
        ])
    elif template_name == "source_stage_highlight":
        layers.extend([
            layer("source_brand", "brand_icon", primary, 0.50, 0.34, 0.70, 3, "pop"),
            layer("source_label", "speech_bubble", label_1 or "看来源", 0.50, 0.18, 1.0, 4, "slide_down"),
            layer("hud", "hud", source.get("title") or "SOURCE", 0.50, 0.50, 1.0, 1, "scan"),
        ])
    elif template_name == "metric_icon_hit":
        layers.extend([
            layer("metric", "metric_bar", label_1, 0.50, 0.38, 1.2, 4, "scale_punch"),
            layer("context", "speech_bubble", label_2, 0.50, 0.62, 1.0, 3, "pop"),
        ])
    elif template_name in {"glitch_turn_cut", "mascot_bubble_commentary"}:
        layers.extend([
            layer("hero", "brand_icon", primary, 0.50, 0.46, 1.05, 2, "pop"),
            layer("bubble_1", "speech_bubble", label_1, 0.34, 0.25, 0.92, 3, "slide_left"),
            layer("bubble_2", "speech_bubble", label_2, 0.66, 0.30, 0.92, 3, "slide_right"),
        ])
    elif template_name == "takeaway_asset_stack":
        layers.extend([
            layer("takeaway", "headline", label_1 or primary, 0.50, 0.44, 1.08, 4, "scale_punch"),
            layer("badge", "speech_bubble", "结论", 0.50, 0.62, 0.95, 3, "pop"),
        ])
    return layers


def _transitions(index: int, shot: Shot, previous: Shot | None, template_name: str) -> tuple[str, str]:
    if index == 0:
        return "cut", "cut"
    if template_name in {"cold_open_flash", "opinion_whip", "number_hit", "brand_cover_collision", "metric_icon_hit", "glitch_turn_cut", "mascot_bubble_commentary"}:
        return "zoom", "cut"
    if template_name in {"source_zoom_scan", "source_stage_highlight"}:
        return "fade", "cut"
    if template_name in {"split_compare", "brand_compare_board"}:
        return "wipe", "cut"
    if previous and previous.visual_engine == shot.visual_engine and shot.visual_engine in REAL_MATERIAL_ENGINES:
        return "match_cut", "fade"
    return "cut", "fade"


def _style_controls(template_name: str, shot: Shot) -> dict[str, str]:
    if template_name in {"cold_open_flash", "brand_cover_collision"}:
        return {
            "fit_mode": "cinematic_contain",
            "look": "news_clean",
            "camera_motion": "handheld_soft",
        }
    if template_name in {"source_zoom_scan", "source_stage_highlight"}:
        return {
            "fit_mode": "contain_blur",
            "look": "source_contrast",
            "camera_motion": "slow_push",
        }
    if template_name in {"number_hit", "metric_icon_hit", "brand_compare_board"}:
        return {
            "fit_mode": "cover",
            "look": "news_clean",
            "camera_motion": "none",
        }
    if template_name in {"opinion_whip", "glitch_turn_cut", "mascot_bubble_commentary"}:
        return {
            "fit_mode": "cinematic_contain",
            "look": "cinematic_soft",
            "camera_motion": "handheld_soft",
        }
    if template_name in {"takeaway_hit", "takeaway_asset_stack"}:
        return {
            "fit_mode": "cover",
            "look": "news_clean",
            "camera_motion": "none",
        }
    if shot.visual_engine in {"broll", "clip_search", "screen_capture"}:
        return {
            "fit_mode": "contain_blur",
            "look": "news_clean",
            "camera_motion": "slow_push",
        }
    return {
        "fit_mode": "cover",
        "look": "news_clean",
        "camera_motion": "none",
    }


def _build_plan(
    state: PipiState,
    shot: Shot,
    segment: Segment | None,
    *,
    index: int,
    previous: Shot | None,
    cfg: dict[str, Any],
) -> dict[str, Any]:
    max_chars = max(0, int(cfg.get("max_screen_text_chars", 8)))
    max_callouts = max(0, int(cfg.get("max_callouts", 2)))
    text_source = " ".join([
        shot.caption_overlay or "",
        segment.visual_hint if segment else "",
        segment.text if segment else "",
        shot.visual_prompt or "",
    ])
    labels = _keywords(text_source, max_chars=max_chars, forbidden=segment.text if segment else "")
    brands = _brand_entities(text_source)
    template_name = _frontier_template_override(
        _template_for(shot, segment),
        index=index,
        text=text_source,
        segment=segment,
        brands=brands,
    )
    template = TEMPLATE_CATALOG[template_name]
    screen_text = labels[0] if labels else ""
    transition_in, transition_out = _transitions(index, shot, previous, template_name)
    style = _style_controls(template_name, shot)
    source_asset = _source_asset(shot)
    asset_layers = _asset_layers_for(template_name, brands, labels, source_asset)
    callouts = [
        {"label": label, "style": "underline" if shot.visual_engine == "screenshot" else "corner", "at": 0.55, "duration": 0.7}
        for label in labels[:max_callouts]
    ]
    motion_spec_draft = _motion_spec_draft(
        template=template,
        shot=shot,
        screen_text=screen_text,
        callouts=callouts,
        asset_layers=asset_layers,
        transition_in=transition_in,
        transition_out=transition_out,
        **style,
    )
    motion = dict(template.get("motion") or {})
    return {
        "schema": SCHEMA,
        "shot_id": shot.shot_id,
        "segment_id": shot.segment_id,
        "intent": template["intent"],
        "template": template_name,
        "visual_engine": shot.visual_engine,
        "visual_role": "real_material" if shot.visual_engine in REAL_MATERIAL_ENGINES else "structured_visual",
        "pace": _pace_for(index, shot, segment),
        "beat_points": _beat_seconds(state, shot, index=index),
        "narration_keywords": _keywords(segment.text if segment else "", max_chars=max_chars)[:4],
        "brand_entities": brands,
        "source_asset": source_asset,
        "screen_text_policy": "keywords_and_metrics_only",
        "screen_text": screen_text,
        "screen_text_candidates": labels,
        "asset_layers": asset_layers,
        "motion": motion,
        "constraints": {
            "duration_seconds": max(float(shot.duration or 0.5), 0.5),
            "max_screen_text_chars": max_chars,
            "max_callouts": max_callouts,
            "no_full_narration": True,
            "preserve_source_asset": shot.visual_engine in REAL_MATERIAL_ENGINES,
            "safe_area": str(cfg.get("safe_area") or "mobile_portrait"),
            "fit_mode": style["fit_mode"],
            "look": style["look"],
            "camera_motion": style["camera_motion"],
        },
        "callouts": callouts,
        "motion_spec_draft": motion_spec_draft,
        "render_hint": {
            "preferred_backend": "motion_spec",
            "fallback_template": template_name,
            "allowed_backends": ["native", "remotion", "revideo", "motion_canvas"],
        },
    }


def _write_report(state: PipiState, plans: list[dict[str, Any]]) -> None:
    data_dir = Path(state.config.get("data_dir", "./data") if isinstance(state.config, dict) else "./data")
    run_dir = state.to_run_dir(data_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "motion_prompt_plans.json").write_text(
        json.dumps(plans, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def run(state: PipiState) -> PipiState:
    if not state.storyboard:
        return state
    cfg = _config(state)
    if not cfg.get("enabled", True):
        state.add_decision(
            agent="motion_prompt_planner",
            decision_type="motion_prompt_planning_skipped",
            chosen={"reason": "disabled"},
            confidence=0.8,
        )
        return state

    eligible = {str(item) for item in cfg.get("apply_to_engines") or []}
    segments = _segment_by_id(state)
    plans: list[dict[str, Any]] = []
    previous: Shot | None = None
    planned = 0
    for index, shot in enumerate(sorted(state.storyboard.shots, key=lambda item: item.order)):
        if shot.visual_engine not in eligible:
            previous = shot
            continue
        segment = segments.get(shot.segment_id)
        try:
            plan = _build_plan(state, shot, segment, index=index, previous=previous, cfg=cfg)
        except Exception as exc:
            state.add_error(
                agent="motion_prompt_planner",
                severity="warning",
                message=f"shot {shot.shot_id} motion prompt plan failed: {exc}",
            )
            previous = shot
            continue
        shot.motion_prompt_plan = plan
        plans.append(plan)
        planned += 1
        previous = shot

    if bool(cfg.get("write_report", True)):
        try:
            _write_report(state, plans)
        except Exception as exc:
            state.add_error(agent="motion_prompt_planner", severity="warning", message=f"motion prompt report failed: {exc}")

    state.add_decision(
        agent="motion_prompt_planner",
        decision_type="motion_prompt_plans",
        chosen={
            "planned": planned,
            "total_shots": len(state.storyboard.shots),
            "eligible_engines": sorted(eligible),
            "llm_enrich": bool(cfg.get("llm_enrich", False)),
            "report": "motion_prompt_plans.json" if cfg.get("write_report", True) else "",
        },
        rationale="把口播、素材、画面类型和节奏点扩写成受模板约束的高级动效 JSON，供 motion_designer 生成可执行 MotionSpec。",
        confidence=0.82,
    )
    return state
