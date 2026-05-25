"""Seedance prompt expansion for production ai_gen shots.

The module keeps the director's intent as the source of truth, then turns it
into the stable prompt shape used by modern video models: concrete subject,
scene, action, camera, motion, lighting, duration, and explicit constraints.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Iterable

from core.state import PipiState, Script, Segment, Shot


DEFAULT_NEGATIVE_CONSTRAINTS = (
    "no readable text",
    "no subtitles",
    "no captions",
    "no logos",
    "no watermark",
    "no fake news screenshot",
    "no fake UI",
    "no talking mouth",
    "no extra foreground people",
    "no distorted hands",
    "no impossible physics",
)

TEXT_FORBID_CONSTRAINTS = (
    "no readable text",
    "no subtitles",
    "no captions",
)

PROMPT_VERSION = "seedance_prompt.stable_v2"

DEFAULT_POSITIVE_CONTROLS = (
    "single continuous shot",
    "stable subject identity",
    "physically plausible motion",
    "no scene cuts",
    "leave clean lower-third space for later subtitles",
)

JSON_TEXT_KEYS = {
    "title",
    "summary",
    "caption",
    "prompt",
    "visual_prompt",
    "visual_hint",
    "query",
    "purpose",
    "description",
}

CAMERA_TERMS = (
    "camera",
    "lens",
    "dolly",
    "push-in",
    "pull-back",
    "orbit",
    "pan",
    "tilt",
    "zoom",
    "handheld",
    "镜头",
    "推镜",
    "拉远",
    "环绕",
    "摇镜",
    "俯拍",
)

SCENE_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "workflow",
        (
            "workflow",
            "search",
            "agent",
            "coding",
            "automation",
            "pipeline",
            "team",
            "role",
            "流程",
            "搜索",
            "智能体",
            "代码",
            "协作",
            "团队",
            "分工",
            "研究员",
            "产品经理",
        ),
    ),
    (
        "data",
        (
            "benchmark",
            "metric",
            "ranking",
            "score",
            "price",
            "cost",
            "chart",
            "data",
            "数字",
            "数据",
            "榜单",
            "成本",
            "价格",
            "参数",
            "对比",
        ),
    ),
    (
        "product",
        (
            "product",
            "app",
            "tool",
            "platform",
            "console",
            "device",
            "laptop",
            "interface",
            "产品",
            "工具",
            "平台",
            "应用",
            "电脑",
            "界面",
        ),
    ),
    (
        "market",
        (
            "company",
            "startup",
            "competition",
            "market",
            "launch",
            "release",
            "openai",
            "google",
            "deepseek",
            "anthropic",
            "公司",
            "市场",
            "竞争",
            "发布",
            "开源",
        ),
    ),
)

PURPOSE_PROFILES: dict[str, dict[str, str]] = {
    "hook": {
        "action": "A strong editorial hook introduces the central tension of an AI story",
        "camera": "use a slow push-in from a medium-wide establishing shot",
        "motion": "subtle parallax, shifting reflections, and one clean reveal of the main visual metaphor",
        "lighting": "high-contrast studio lighting with controlled teal and warm accent highlights",
        "composition": "leave generous negative space for later subtitles and avoid clutter",
    },
    "opinion": {
        "action": "An abstract editorial scene turns a strategic judgment into a concrete visual moment",
        "camera": "use a controlled dolly-in with a slight orbit around the main object",
        "motion": "workflow layers rearrange smoothly to suggest changing responsibilities",
        "lighting": "soft cinematic studio lighting with a premium documentary mood",
        "composition": "center the visual metaphor and keep background details secondary",
    },
    "utility": {
        "action": "A clean practical scene shows an AI workflow becoming easier to compare and operate",
        "camera": "move steadily from an overhead angle into a front-facing product-demo view",
        "motion": "modular objects slide into an orderly sequence without labels",
        "lighting": "bright neutral lighting with crisp edges and calm product-demo clarity",
        "composition": "make the workflow readable through shape and motion, not text",
    },
    "outro": {
        "action": "A quiet closing shot turns the AI story into a memorable visual takeaway",
        "camera": "use a slow pull-back from a focused object into a wider studio scene",
        "motion": "ambient light sweeps across objects and ends on a stable composition",
        "lighting": "warm cinematic rim light with a polished podcast-studio atmosphere",
        "composition": "settle on a calm final frame with room for the last subtitle",
    },
}

DEFAULT_PROFILE = {
    "action": "A cinematic AI podcast visual bridge expresses the narration as a concrete scene",
    "camera": "use a stable medium shot with a slow push-in",
    "motion": "subtle object motion, soft screen glow, and gentle parallax",
    "lighting": "premium editorial lighting with natural contrast",
    "composition": "keep a clean vertical composition with a clear subject",
}

SCENE_ENVIRONMENTS = {
    "workflow": (
        "a modern podcast studio desk blended with abstract workflow layers, translucent cards, "
        "physical notes, and generic device silhouettes"
    ),
    "data": (
        "a documentary studio setup with physical blocks, light bars, and abstract metric shapes "
        "that imply comparison without readable numbers"
    ),
    "product": (
        "a clean product-lab desk with generic devices, soft reflections, and interface-like shapes "
        "kept deliberately unreadable"
    ),
    "market": (
        "an editorial studio table with neutral objects representing companies, product lanes, "
        "and market pressure without any brand marks"
    ),
    "closing": "a warm modern AI podcast studio with a single symbolic object and calm depth of field",
    "concept": "a modern AI podcast studio with abstract technology surfaces and cinematic depth of field",
}

TEMPORAL_ARCS = {
    "workflow": (
        "the main workflow objects start separated and slightly tense",
        "then the layers slide, rotate, and reconnect into a clearer operating path",
        "finally the composition settles into one clean visual takeaway",
    ),
    "data": (
        "abstract metric objects begin as scattered comparison pieces",
        "then two or three elements move into clear relative positions",
        "finally the scene holds on a balanced comparison without readable numbers",
    ),
    "product": (
        "generic product objects begin in a quiet studio arrangement",
        "then interface-like shapes and reflections move subtly around the device",
        "finally the object remains stable and readable as a non-branded product metaphor",
    ),
    "market": (
        "neutral objects begin in separate lanes",
        "then the lanes press toward each other to suggest competition",
        "finally the shot resolves into a calm editorial composition",
    ),
    "closing": (
        "the symbolic object begins in close focus",
        "then the surrounding studio context slowly becomes visible",
        "finally the frame settles into a quiet ending beat",
    ),
    "concept": (
        "the abstract subject begins as a clear central metaphor",
        "then supporting shapes move gently around it",
        "finally the image resolves into a simple cinematic bridge",
    ),
}

RISK_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "brand_or_ip",
        (
            "openai",
            "google",
            "deepseek",
            "anthropic",
            "microsoft",
            "apple",
            "tesla",
            "disney",
            "netflix",
            "marvel",
            "dc",
            "品牌",
            "logo",
            "商标",
            "公司",
        ),
    ),
    (
        "text_rendering",
        (
            "text",
            "title",
            "subtitle",
            "caption",
            "screen",
            "ui",
            "interface",
            "文字",
            "字幕",
            "标题",
            "界面",
            "屏幕",
        ),
    ),
    (
        "human_anatomy",
        (
            "person",
            "people",
            "human",
            "face",
            "hand",
            "mouth",
            "team",
            "manager",
            "researcher",
            "engineer",
            "人",
            "团队",
            "脸",
            "手",
            "嘴",
            "工程师",
            "研究员",
            "产品经理",
        ),
    ),
    (
        "data_literalness",
        (
            "number",
            "metric",
            "chart",
            "benchmark",
            "ranking",
            "数据",
            "数字",
            "榜单",
            "图表",
            "参数",
        ),
    ),
)

ESSENTIAL_CONTROL_TERMS = (
    "represent information through shapes",
    "generic non-branded objects",
    "single continuous shot",
    "no readable text",
    "no fake UI",
    "no fake news screenshot",
    "no subtitles",
    "no captions",
    "no watermark",
    "no logos",
    "stable subject identity",
    "physically plausible motion",
    "no scene cuts",
)


@dataclass(frozen=True)
class SeedancePromptPlan:
    prompt: str
    raw_prompt: str
    source_brief: str
    scene_type: str
    purpose: str
    duration_seconds: int
    style: str
    prompt_version: str
    positive_controls: tuple[str, ...]
    constraints: tuple[str, ...]
    risk_flags: tuple[str, ...]
    word_count: int
    changed: bool

    def decision_payload(self) -> dict[str, Any]:
        return {
            "prompt_version": self.prompt_version,
            "scene_type": self.scene_type,
            "purpose": self.purpose,
            "duration_seconds": self.duration_seconds,
            "style": self.style,
            "positive_controls": list(self.positive_controls),
            "constraints": list(self.constraints),
            "risk_flags": list(self.risk_flags),
            "word_count": self.word_count,
            "prompt_chars": len(self.prompt),
            "source_brief": self.source_brief,
            "prompt": self.prompt,
        }


def _seedance_cfg(state: PipiState) -> dict[str, Any]:
    return (((state.config or {}).get("visual_generation", {}) or {}).get("seedance_prompt", {}) or {})


def _segment_for_shot(state: PipiState, shot: Shot) -> Segment | None:
    script: Script | None = state.final_script
    if not script:
        return None
    return next((segment for segment in script.segments if segment.seg_id == shot.segment_id), None)


def _clean_text(value: object, limit: int = 420) -> str:
    text = _extract_json_text(value)
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"[\r\n\t]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" ，。！？!?:：;；、")
    return text[:limit].strip(" ，。！？!?:：;；、")


def _extract_json_text(value: object) -> str:
    if not isinstance(value, str):
        return str(value or "")
    raw = value.strip()
    if not raw.startswith(("{", "[")):
        return raw
    try:
        data = json.loads(raw)
    except Exception:
        return raw
    return " ".join(_json_text_values(data))


def _json_text_values(data: Any) -> Iterable[str]:
    if isinstance(data, dict):
        for key, value in data.items():
            if key in JSON_TEXT_KEYS and isinstance(value, (str, int, float)):
                text = str(value).strip()
                if text and not text.startswith(("http://", "https://")):
                    yield text
            elif isinstance(value, (dict, list)):
                yield from _json_text_values(value)
    elif isinstance(data, list):
        for item in data:
            yield from _json_text_values(item)


def _unique_strings(parts: Iterable[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for part in parts:
        text = str(part or "").strip()
        key = text.lower()
        if not text or key in seen:
            continue
        out.append(text)
        seen.add(key)
    return out


def _join_unique(parts: Iterable[str], sep: str = ", ") -> str:
    return sep.join(_unique_strings(parts))


def _cfg_bool(cfg: dict[str, Any], name: str, default: bool) -> bool:
    value = cfg.get(name)
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def _cfg_int(cfg: dict[str, Any], name: str, default: int, min_value: int, max_value: int) -> int:
    try:
        value = int(cfg.get(name, default))
    except Exception:
        value = default
    return max(min_value, min(value, max_value))


def _negative_constraints(cfg: dict[str, Any]) -> tuple[str, ...]:
    value = cfg.get("negative_constraints")
    if isinstance(value, str):
        items = [item.strip() for item in value.split(",")]
    elif isinstance(value, list):
        items = [str(item).strip() for item in value]
    else:
        items = list(DEFAULT_NEGATIVE_CONSTRAINTS)

    rendered_text = str(cfg.get("rendered_text", "forbid")).strip().lower()
    if rendered_text in {"forbid", "off", "none", "false", "0"}:
        items.extend(TEXT_FORBID_CONSTRAINTS)
    if not _cfg_bool(cfg, "allow_brand_logos", False):
        items.append("no identifiable brand logos")
    return tuple(_unique_strings(items))


def _positive_controls(cfg: dict[str, Any]) -> tuple[str, ...]:
    value = cfg.get("positive_controls")
    if isinstance(value, str):
        items = [item.strip() for item in value.split(",")]
    elif isinstance(value, list):
        items = [str(item).strip() for item in value]
    else:
        items = list(DEFAULT_POSITIVE_CONTROLS)
    return tuple(_unique_strings(items))


def _duration_seconds(shot: Shot, cfg: dict[str, Any]) -> int:
    default_duration = _cfg_int(cfg, "default_duration_seconds", 5, 5, 12)
    try:
        value = int(round(float(shot.duration or default_duration)))
    except Exception:
        value = default_duration
    return max(5, min(value, 12))


def _profile_for(segment: Segment | None) -> tuple[str, dict[str, str]]:
    purpose = (getattr(segment, "purpose", "") or "").strip().lower()
    return purpose or "default", PURPOSE_PROFILES.get(purpose, DEFAULT_PROFILE)


def _contains_any(text: str, terms: Iterable[str]) -> bool:
    lower = text.lower()
    return any(term.lower() in lower for term in terms)


def _infer_scene_type(brief: str, purpose: str) -> str:
    if purpose == "outro":
        return "closing"
    for scene_type, keywords in SCENE_KEYWORDS:
        if _contains_any(brief, keywords):
            return scene_type
    if purpose in {"hook", "opinion", "utility"}:
        return "concept"
    return "concept"


def _risk_flags(brief: str, raw_prompt: str) -> tuple[str, ...]:
    text = f"{brief} {raw_prompt}".lower()
    flags = [name for name, keywords in RISK_KEYWORDS if any(keyword.lower() in text for keyword in keywords)]
    return tuple(_unique_strings(flags))


def _risk_controls(flags: tuple[str, ...]) -> tuple[str, ...]:
    controls: list[str] = []
    if "brand_or_ip" in flags:
        controls.append("use generic non-branded objects, no official logos or protected characters")
    if "text_rendering" in flags:
        controls.append("represent information through shapes, light, and motion instead of generated text")
    if "human_anatomy" in flags:
        controls.append("prefer abstract role symbols over detailed faces, lips, or hands")
    if "data_literalness" in flags:
        controls.append("avoid exact charts or numbers; use abstract comparison objects")
    return tuple(controls)


def _control_items(
    positive_controls: tuple[str, ...],
    constraints: tuple[str, ...],
    risk_flags: tuple[str, ...],
) -> list[str]:
    return _unique_strings([*_risk_controls(risk_flags), *positive_controls, *constraints])


def _compact_control_text(items: list[str], max_chars: int) -> str:
    ordered: list[str] = []
    for term in ESSENTIAL_CONTROL_TERMS:
        ordered.extend(item for item in items if term in item)
    ordered.extend(items)

    out: list[str] = []
    for item in _unique_strings(ordered):
        candidate = _join_unique([*out, item])
        if len(candidate) <= max_chars or not out:
            out.append(item)
    text = _join_unique(out)
    if len(text) <= max_chars:
        return text
    return text[:max_chars].rstrip(" ,.;")


def _source_brief(shot: Shot, segment: Segment | None, cfg: dict[str, Any]) -> str:
    include_narration = str(cfg.get("include_narration", "fallback")).strip().lower()
    visual_parts = [
        _clean_text(getattr(segment, "visual_hint", "") if segment else "", 180),
        _clean_text(shot.visual_prompt, 220),
        _clean_text(shot.caption_overlay, 100),
    ]
    parts = [part for part in visual_parts if part]

    narration = _clean_text(getattr(segment, "text", "") if segment else "", 160)
    if narration and (include_narration == "always" or (include_narration != "never" and not parts)):
        parts.append(f"narration idea: {narration}")

    brief = _join_unique(parts, sep=", ")
    return brief or "an AI podcast idea becoming visually clear"


def _style_text(state: PipiState, cfg: dict[str, Any]) -> str:
    style = str(cfg.get("style") or "").strip()
    if style:
        return style
    brand_style = ""
    if isinstance(state.brand, dict):
        brand_style = str(state.brand.get("visual_style") or state.brand.get("tone") or "").strip()
    if brand_style:
        return f"{brand_style}, cinematic editorial documentary, vertical short video"
    return "realistic premium editorial documentary, modern AI podcast studio, vertical short video"


def _camera_clause(raw_prompt: str, profile: dict[str, str]) -> str:
    if _contains_any(raw_prompt, CAMERA_TERMS):
        camera_hint = _clean_text(raw_prompt, 180)
        return f'follow the source camera instruction exactly when present in "{camera_hint}", keeping it smooth'
    return profile["camera"]


def _temporal_arc(scene_type: str) -> tuple[str, str, str]:
    return TEMPORAL_ARCS.get(scene_type, TEMPORAL_ARCS["concept"])


def _word_count(text: str) -> int:
    ascii_words = re.findall(r"[A-Za-z0-9]+(?:[-'][A-Za-z0-9]+)?", text)
    cjk_chars = re.findall(r"[\u4e00-\u9fff]", text)
    return len(ascii_words) + max(0, len(cjk_chars) // 2)


def _has_motion_language(text: str) -> bool:
    return _contains_any(
        text,
        (
            "move",
            "moving",
            "motion",
            "dolly",
            "push",
            "pull",
            "pan",
            "tilt",
            "orbit",
            "tracking",
            "slowly",
            "smoothly",
            "移动",
            "推进",
            "拉远",
            "平移",
            "环绕",
            "运动",
            "缓慢",
        ),
    )


def _has_lighting_language(text: str) -> bool:
    return _contains_any(text, ("light", "lighting", "shadow", "contrast", "color", "cinematic", "光", "阴影", "色彩", "电影"))


def _is_detailed_prompt(raw_prompt: str, cfg: dict[str, Any]) -> bool:
    threshold = _cfg_int(cfg, "detailed_prompt_word_threshold", 60, 40, 220)
    return (
        _cfg_bool(cfg, "preserve_detailed_prompt", True)
        and _word_count(raw_prompt) >= threshold
        and _contains_any(raw_prompt, CAMERA_TERMS)
        and _has_motion_language(raw_prompt)
        and _has_lighting_language(raw_prompt)
    )


def _append_controls_to_detailed_prompt(
    raw_prompt: str,
    *,
    positive_controls: tuple[str, ...],
    constraints: tuple[str, ...],
    risk_flags: tuple[str, ...],
    max_chars: int,
) -> str:
    controls = _compact_control_text(_control_items(positive_controls, constraints, risk_flags), max(120, max_chars // 3))
    suffix = f" Constraints: {controls}."
    if len(raw_prompt) + len(suffix) <= max_chars:
        return f"{raw_prompt.rstrip(' .;')}.{suffix}"
    head_budget = max(160, max_chars - len(suffix) - 1)
    return f"{raw_prompt[:head_budget].rstrip(' ,.;')}.{suffix}"


def _compose_prompt(
    *,
    brief: str,
    scene_type: str,
    profile: dict[str, str],
    raw_prompt: str,
    duration_seconds: int,
    style: str,
    controls_text: str,
) -> str:
    environment = SCENE_ENVIRONMENTS.get(scene_type, SCENE_ENVIRONMENTS["concept"])
    camera = _camera_clause(raw_prompt, profile)
    begin, middle, end = _temporal_arc(scene_type)
    return (
        f"{profile['action']} around this source idea: {brief}. "
        f"The scene is {environment}. "
        f"During an approximately {duration_seconds}-second continuous shot, {begin}; {middle}; {end}. "
        f"Motion: {profile['motion']}. "
        f"The camera should {camera}. "
        f"Lighting and color: {profile['lighting']}. "
        f"Composition: {profile['composition']}. "
        f"Visual style: {style}. "
        f"Keep the shot literal, coherent, cinematic, and usable as silent B-roll under Chinese podcast narration. "
        f"Constraints: {controls_text}."
    )


def _compose_compact_prompt(
    *,
    brief: str,
    scene_type: str,
    profile: dict[str, str],
    raw_prompt: str,
    duration_seconds: int,
    style: str,
    controls_text: str,
) -> str:
    camera = _camera_clause(raw_prompt, profile)
    _, middle, _ = _temporal_arc(scene_type)
    return (
        f"AI podcast B-roll around this source idea: {brief}. "
        f"The scene is a {scene_type} visual metaphor. "
        f"During an approximately {duration_seconds}-second continuous shot, {middle}. "
        f"The camera should {camera}. "
        f"Motion: {profile['motion']}. "
        f"Lighting and color: {profile['lighting']}. "
        f"Style: {style}. "
        f"Constraints: {controls_text}."
    )


def _fit_prompt(
    *,
    brief: str,
    scene_type: str,
    profile: dict[str, str],
    raw_prompt: str,
    duration_seconds: int,
    style: str,
    positive_controls: tuple[str, ...],
    constraints: tuple[str, ...],
    risk_flags: tuple[str, ...],
    max_chars: int,
) -> tuple[str, str]:
    items = _control_items(positive_controls, constraints, risk_flags)
    for limit in (360, 280, 220, 160, 110, 80):
        fitted_brief = _clean_text(brief, limit)
        for control_budget in (420, 340, 280, 220, 180, 140):
            controls_text = _compact_control_text(items, control_budget)
            prompt = _compose_prompt(
                brief=fitted_brief,
                scene_type=scene_type,
                profile=profile,
                raw_prompt=raw_prompt,
                duration_seconds=duration_seconds,
                style=style,
                controls_text=controls_text,
            )
            if len(prompt) <= max_chars:
                return prompt, fitted_brief

    fitted_brief = _clean_text(brief, 70)
    for control_budget in (180, 140, 110, 90):
        controls_text = _compact_control_text(items, control_budget)
        prompt = _compose_compact_prompt(
            brief=fitted_brief,
            scene_type=scene_type,
            profile=profile,
            raw_prompt=raw_prompt,
            duration_seconds=duration_seconds,
            style=style,
            controls_text=controls_text,
        )
        if len(prompt) <= max_chars:
            return prompt, fitted_brief

    controls_text = _compact_control_text(items, 90)
    prompt = (
        f"AI podcast B-roll around: {_clean_text(brief, 60)}. "
        f"During an approximately {duration_seconds}-second continuous shot, keep one coherent {scene_type} visual metaphor. "
        f"The camera should {profile['camera']}. "
        f"Constraints: {controls_text}."
    )
    if len(prompt) > max_chars:
        head_budget = max(120, max_chars - len(f" Constraints: {controls_text}.") - 1)
        prompt = f"{prompt.split(' Constraints:', 1)[0][:head_budget].rstrip(' ,.;')}. Constraints: {controls_text}."
    return prompt, _clean_text(brief, 60)


def build_seedance_prompt_plan(shot: Shot, state: PipiState, prompt: str | None = None) -> SeedancePromptPlan:
    """Build a complete, traceable Seedance prompt plan for one ai_gen shot."""
    raw_prompt = _clean_text(prompt or shot.visual_prompt or "AI podcast visual bridge", 700)
    cfg = _seedance_cfg(state)
    segment = _segment_for_shot(state, shot)
    purpose, profile = _profile_for(segment)
    constraints = _negative_constraints(cfg)
    positive_controls = _positive_controls(cfg)
    style = _style_text(state, cfg)
    duration = _duration_seconds(shot, cfg)
    max_chars = _cfg_int(cfg, "max_chars", 950, 420, 1600)

    if not _cfg_bool(cfg, "enabled", True):
        disabled_flags = _risk_flags(raw_prompt, raw_prompt)
        return SeedancePromptPlan(
            prompt=raw_prompt,
            raw_prompt=raw_prompt,
            source_brief=raw_prompt,
            scene_type="disabled",
            purpose=purpose,
            duration_seconds=duration,
            style=style,
            prompt_version=PROMPT_VERSION,
            positive_controls=positive_controls,
            constraints=constraints,
            risk_flags=disabled_flags,
            word_count=_word_count(raw_prompt),
            changed=False,
        )

    brief = _source_brief(shot, segment, cfg)
    scene_type = _infer_scene_type(brief, purpose)
    risks = _risk_flags(brief, raw_prompt)

    if _is_detailed_prompt(raw_prompt, cfg):
        preserved = _append_controls_to_detailed_prompt(
            raw_prompt,
            positive_controls=positive_controls,
            constraints=constraints,
            risk_flags=risks,
            max_chars=max_chars,
        )
        return SeedancePromptPlan(
            prompt=preserved,
            raw_prompt=raw_prompt,
            source_brief=_clean_text(raw_prompt, 360),
            scene_type=scene_type,
            purpose=purpose,
            duration_seconds=duration,
            style=style,
            prompt_version=PROMPT_VERSION,
            positive_controls=positive_controls,
            constraints=constraints,
            risk_flags=risks,
            word_count=_word_count(preserved),
            changed=preserved != raw_prompt,
        )

    expanded, fitted_brief = _fit_prompt(
        brief=brief,
        scene_type=scene_type,
        profile=profile,
        raw_prompt=raw_prompt,
        duration_seconds=duration,
        style=style,
        positive_controls=positive_controls,
        constraints=constraints,
        risk_flags=risks,
        max_chars=max_chars,
    )
    return SeedancePromptPlan(
        prompt=expanded,
        raw_prompt=raw_prompt,
        source_brief=fitted_brief,
        scene_type=scene_type,
        purpose=purpose,
        duration_seconds=duration,
        style=style,
        prompt_version=PROMPT_VERSION,
        positive_controls=positive_controls,
        constraints=constraints,
        risk_flags=risks,
        word_count=_word_count(expanded),
        changed=expanded != raw_prompt,
    )


def expand_seedance_prompt(shot: Shot, state: PipiState, prompt: str | None = None) -> str:
    """Expand one ai_gen prompt into a Seedance-ready cinematic paragraph."""
    return build_seedance_prompt_plan(shot, state, prompt).prompt


__all__ = ["SeedancePromptPlan", "build_seedance_prompt_plan", "expand_seedance_prompt"]
