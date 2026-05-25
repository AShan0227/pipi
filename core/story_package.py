"""Build the story package that closes research, script, material, and director.

The package is a deterministic manifest:
- each script segment declares the visual material it needs;
- existing material assets are matched against those needs;
- missing needs become backfill requests for a later material scout pass;
- AI video fallback slots are reserved but disabled by default.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from core.footage_policy import (
    action_units_from_metadata,
    normalize_material_role,
    normalize_source_audio_policy,
    preferred_action_unit,
    role_for_asset_kind,
    source_audio_policy_for_role,
)
from core.state import MaterialAsset, PipiState, Segment


_TOKEN_RE = re.compile(r"[a-zA-Z][a-zA-Z0-9_+-]{1,}|[\u4e00-\u9fff]{2,}|\d+(?:\.\d+)?")
_STOP = {
    "the", "and", "for", "with", "from", "this", "that", "into",
    "今天", "新闻", "这个", "一个", "我们", "素材", "视频", "画面",
}

_ENTITY_QUERY_PATTERNS: list[tuple[tuple[str, ...], str]] = [
    (("anthropic", "claude"), "Anthropic Claude AI growth revenue enterprise"),
    (("meta", "llama", "facebook"), "Meta AI Llama employee morale"),
    (("deepseek",), "DeepSeek V4 open model benchmark"),
    (("oncoagent", "oncology", "肿瘤"), "OncoAgent oncology clinical decision paper"),
    (("hackernews", "hacker news", "news.ycombinator", "hn热帖"), "Hacker News AI discussion"),
    (("carousel", "轮播图", "chatbot", "聊天机器人"), "AI chatbot carousel website"),
    (("flicker", "闪烁", "ai video"), "AI video flicker bug research demo"),
    (("openai", "gpt"), "OpenAI GPT AI product announcement"),
    (("actcam",), "ActCam camera control video generation paper"),
    (("unipool", "moe"), "UniPool MoE routing paper"),
]

_QUERY_NOISE_RE = re.compile(
    r"显示|高亮|快速切换|大字|镜头|画面|转场|字幕|卡片|解释|展示|"
    r"先说|另一边|还有|注意|我的判断|反方会说|对从业者|下条|评论区"
)


def _tokens(text: str) -> list[str]:
    return [t for t in (m.group(0).lower() for m in _TOKEN_RE.finditer(text or "")) if t not in _STOP]


def _compact(text: object, limit: int = 120) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()[:limit]


def _clean_search_query(text: object, limit: int = 90) -> str:
    cleaned = re.sub(r"https?://\S+", " ", str(text or ""))
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = _QUERY_NOISE_RE.sub(" ", cleaned)
    cleaned = re.sub(r"[，。！？、：；；,.!?;:]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -|")
    return cleaned[:limit]


def _entity_queries(text: object) -> list[str]:
    lowered = str(text or "").lower()
    out: list[str] = []
    for needles, query in _ENTITY_QUERY_PATTERNS:
        if any(needle in lowered for needle in needles):
            out.append(query)
    return out


def _key_terms(text: object, *, limit: int = 8) -> list[str]:
    raw = str(text or "")
    terms: list[str] = []
    terms.extend(re.findall(r"\b[A-Z][A-Za-z0-9.+-]{2,}(?:\s+[A-Z][A-Za-z0-9.+-]{2,}){0,2}\b", raw))
    terms.extend(re.findall(r"\d+(?:\.\d+)?\s*(?:%|％|倍|亿|万|M|B|K)?", raw))
    terms.extend(t for t in re.findall(r"[\u4e00-\u9fff]{3,}", raw) if t not in _STOP)
    out: list[str] = []
    seen: set[str] = set()
    for term in terms:
        cleaned = _clean_search_query(term, 36)
        if not cleaned or cleaned.lower() in seen:
            continue
        seen.add(cleaned.lower())
        out.append(cleaned)
        if len(out) >= limit:
            break
    return out


def _overlap_score(query: str, text: str) -> float:
    q = Counter(_tokens(query))
    c = Counter(_tokens(text))
    if not q or not c:
        return 0.0
    matched = set(q) & set(c)
    overlap = sum(min(q[t], c[t]) for t in matched)
    return overlap / max(1.0, (sum(q.values()) * sum(c.values())) ** 0.5)


def _asset_text(asset: MaterialAsset) -> str:
    meta = asset.metadata or {}
    return " ".join(
        str(v or "")
        for v in [
            asset.title,
            asset.description,
            asset.purpose,
            asset.source_url,
            meta.get("index_text"),
            " ".join(str(x) for x in meta.get("matched_terms") or []),
            " ".join(str(x) for x in meta.get("visual_terms") or []),
        ]
    )


def _asset_ready(asset: MaterialAsset) -> bool:
    if asset.status not in {"ready", "candidate"}:
        return False
    if asset.kind in {"semantic_clip", "video_clip", "open_video", "web_screenshot"}:
        return bool(asset.local_path and Path(asset.local_path).expanduser().exists())
    return True


def _norm_url(url: str | None) -> str:
    return (url or "").strip().lower().rstrip("/")


def _source_asset_score(state: PipiState, need: dict[str, Any], asset: MaterialAsset) -> float:
    url = _norm_url(asset.source_url)
    if not url:
        return 0.0
    best = 0.0
    for row in _source_candidates_for_need(state, need):
        if _norm_url(row.get("url")) == url:
            best = max(best, float(row.get("score") or 0.0))
    return best


def _segment_query(segment: Segment, topic_keywords: list[str]) -> str:
    # Keep retrieval segment-local. Topic keywords are useful for choosing a
    # story, but appending them to every segment makes unrelated global topics
    # look relevant to each shot.
    return " ".join(
        [
            segment.purpose,
            segment.text,
            segment.visual_hint,
            segment.visual_style,
            " ".join(segment.expected_comments or []),
        ]
    )


def _preferred_asset_kinds(segment: Segment) -> list[str]:
    purpose = (segment.purpose or "").lower()
    style = (segment.visual_style or "").lower()
    kinds: list[str] = []
    if purpose in {"hook", "punchline", "cta", "outro"}:
        kinds.extend(["semantic_clip", "video_clip", "web_screenshot", "open_image"])
    elif purpose in {"data", "number", "metric"}:
        kinds.extend(["web_screenshot", "article", "semantic_clip", "video_clip"])
    elif purpose in {"setup", "evidence", "reveal", "main_info", "counter"}:
        kinds.extend(["semantic_clip", "video_clip", "open_video", "web_screenshot", "open_image", "article"])
    else:
        kinds.extend(["semantic_clip", "video_clip", "web_screenshot", "open_image"])

    if style in {"screenshot", "screen_capture"}:
        kinds.insert(0, "web_screenshot")
    if style in {"broll", "clip_search"}:
        kinds.insert(0, "semantic_clip")
        kinds.insert(1, "open_video")
    if style == "animation":
        kinds.insert(0, "web_screenshot")
    return list(dict.fromkeys(kinds))


def _scene_role(segment: Segment) -> str:
    purpose = (segment.purpose or "").lower()
    style = (segment.visual_style or "").lower()
    if purpose in {"hook", "punchline", "cta", "outro"}:
        return "attention_hook"
    if purpose in {"data", "number", "metric"} or style == "animation":
        return "data_explainer"
    if purpose in {"setup", "evidence", "reveal", "main_info", "counter"}:
        return "evidence_beat"
    if purpose in {"opinion", "takeaway", "utility"}:
        return "commentary_beat"
    return "context_beat"


def _primary_asset_kind(preferred: list[str]) -> str:
    known = {"semantic_clip", "video_clip", "open_video", "web_screenshot", "animation_data", "open_image"}
    for kind in preferred:
        if kind in known:
            return kind
    return preferred[0] if preferred else "html_anim"


def _fallback_animation_for_need(need: dict[str, Any]) -> dict[str, Any]:
    purpose = (need.get("purpose") or "").lower()
    if purpose in {"data", "number", "metric"}:
        return {
            "engine": "transparent_overlay",
            "component": "source_bound_metric_callout",
            "kicker": "",
            "title_seed": _compact(need.get("visual_hint") or need.get("text") or "关键数字", 48),
            "body_policy": "no_public_text",
            "forbidden": [
                "不要生成 data_card / fact_grid / 纯文字数字卡",
                "不要把整段口播正文做成画面文字",
                "没有真实素材时宁可黑场，不要假装有来源",
            ],
        }
    return {
        "engine": "image_motion",
        "component": "no_text_bridge",
        "kicker": "",
        "title_seed": _compact(need.get("visual_hint") or need.get("text") or "这一段的重点", 48),
        "body_policy": "no_public_text",
        "forbidden": [
            "不要把整段口播正文做成画面文字",
            "不要展示内部流程词",
            "不要生成 process_card / transition_card / material_gap_card",
        ],
    }


def _scene_search_terms(state: PipiState, need: dict[str, Any]) -> list[str]:
    text = " ".join(
        str(part or "")
        for part in [need.get("visual_hint"), need.get("text"), need.get("query")]
    )
    out: list[str] = []

    def add(query: object) -> None:
        q = _clean_search_query(query, 92)
        if not q:
            return
        if q.lower() in {item.lower() for item in out}:
            return
        out.append(q)

    for query in _entity_queries(text):
        add(query)
    if need.get("visual_hint"):
        add(need.get("visual_hint"))
    key_terms = _key_terms(text)
    if key_terms:
        add(" ".join(key_terms[:6]))
    for row in _source_candidates_for_need(state, need)[:3]:
        add(" ".join(str(row.get(k) or "") for k in ("title", "purpose")))
    add(need.get("query"))
    return out[:6]


def _scene_material_plan(state: PipiState, need: dict[str, Any]) -> dict[str, Any]:
    preferred = list(need.get("preferred_asset_kinds") or [])
    source_targets = _source_candidates_for_need(state, need)
    return {
        "scene_id": f"scene_{int(need.get('order') or 0):02d}_{need.get('segment_id')}",
        "segment_id": need.get("segment_id"),
        "order": need.get("order"),
        "role": _scene_role(Segment(
            seg_id=str(need.get("segment_id") or ""),
            order=int(need.get("order") or 0),
            purpose=str(need.get("purpose") or ""),
            text=str(need.get("text") or ""),
            visual_style=str(need.get("visual_style") or ""),
            visual_hint=str(need.get("visual_hint") or ""),
        )),
        "narration_text": need.get("text", ""),
        "semantic_query": need.get("query", ""),
        "search_terms": _scene_search_terms(state, need),
        "source_targets": source_targets[:4],
        "primary_asset_kind": _primary_asset_kind(preferred),
        "preferred_asset_kinds": preferred,
        "real_material_required": bool(need.get("real_material_required")),
        "coverage_status": need.get("coverage_status", "open"),
        "matched_assets": list(need.get("matched_assets") or [])[:3],
        "fallback_animation": _fallback_animation_for_need(need),
        "duration_policy": {
            "align_to": "voice_segment",
            "trim_extra_visual": True,
            "loop_short_visual": True,
            "max_single_shot_seconds": 3.2 if need.get("real_material_required") else 2.4,
        },
        "caption_policy": {
            "caption_source": "voice_subtitle",
            "visual_text_policy": "no_full_narration",
            "bottom_title_role": "episode_summary_or_hook",
        },
    }


def _real_material_required(segment: Segment) -> bool:
    purpose = (segment.purpose or "").lower()
    style = (segment.visual_style or "").lower()
    return purpose in {"setup", "evidence", "reveal", "main_info", "counter", "data"} or style in {
        "screenshot",
        "broll",
        "clip_search",
        "animation",
    }


def _need_from_segment(segment: Segment, topic_keywords: list[str]) -> dict[str, Any]:
    query = _segment_query(segment, topic_keywords)
    return {
        "need_id": f"need_{segment.seg_id}",
        "segment_id": segment.seg_id,
        "order": segment.order,
        "purpose": segment.purpose,
        "text": segment.text,
        "visual_hint": segment.visual_hint,
        "visual_style": segment.visual_style,
        "query": query,
        "preferred_asset_kinds": _preferred_asset_kinds(segment),
        "real_material_required": _real_material_required(segment),
        "coverage_status": "open",
        "matched_assets": [],
        "fallback_strategy": "use_graphic_or_motion" if not _real_material_required(segment) else "backfill_material",
    }


def _animation_available_for_need(state: PipiState, need: dict[str, Any]) -> dict[str, Any] | None:
    if "animation_data" not in need["preferred_asset_kinds"]:
        return None
    visual_generation_cfg = ((state.config or {}).get("visual_generation", {}) or {})
    local_animation_cfg = (visual_generation_cfg.get("local_animation", {}) or {})
    writing_cfg = ((state.config or {}).get("writing", {}) or {})
    if not bool(local_animation_cfg.get("enabled", False) or writing_cfg.get("allow_animation_data_units", False)):
        return None
    pack = state.research_pack
    if not pack or not pack.animation_data:
        return None
    return {
        "asset_id": "research_pack.animation_data",
        "kind": "animation_data",
        "status": "ready",
        "score": 0.75,
        "title": str(pack.animation_data[0].get("title") or pack.animation_data[0].get("chart") or "数据动画"),
        "local_path": "",
        "source_url": "",
        "material_role": "data_source",
        "source_audio_policy": "mute",
        "action_unit_id": "",
        "action_units": [],
    }


def _match_assets_for_need(state: PipiState, need: dict[str, Any]) -> list[dict[str, Any]]:
    matches: list[dict[str, Any]] = []
    animation = _animation_available_for_need(state, need)
    if animation:
        matches.append(animation)

    pack = state.material_pack
    if not pack:
        return matches

    preferred = set(need["preferred_asset_kinds"])
    for asset in pack.assets:
        if not _asset_ready(asset):
            continue
        meta = asset.metadata or {}
        score = 0.0
        if asset.kind == "semantic_clip":
            if meta.get("segment_id") == need["segment_id"]:
                score = 1.0
            elif meta.get("segment_id"):
                continue
        elif asset.kind in preferred:
            relevance = max(
                _overlap_score(need["query"], _asset_text(asset)),
                _source_asset_score(state, need, asset),
            )
            if relevance <= 0.01:
                continue
            score = 0.28 + min(0.42, relevance)
        elif asset.kind in {"article", "web_screenshot", "open_image"} and need["real_material_required"]:
            relevance = max(
                _overlap_score(need["query"], _asset_text(asset)),
                _source_asset_score(state, need, asset),
            )
            if relevance <= 0.01:
                continue
            score = 0.16 + min(0.3, relevance)
        else:
            score = _overlap_score(need["query"], _asset_text(asset)) * 0.3
        if score <= 0.08:
            continue
        material_role = normalize_material_role(
            meta.get("material_role"),
            default=role_for_asset_kind(asset.kind, purpose=need.get("purpose")),
        )
        audio_policy = normalize_source_audio_policy(
            meta.get("source_audio_policy") or meta.get("audio_policy"),
            default=source_audio_policy_for_role(material_role),
        )
        action_unit = preferred_action_unit(meta)
        matches.append(
            {
                "asset_id": asset.asset_id,
                "kind": asset.kind,
                "status": asset.status,
                "score": round(score, 4),
                "title": asset.title,
                "local_path": asset.local_path or "",
                "source_url": asset.source_url,
                "material_role": material_role,
                "source_audio_policy": audio_policy,
                "action_unit_id": str((action_unit or {}).get("unit_id") or ""),
                "action_units": action_units_from_metadata(meta)[:3],
            }
        )

    matches.sort(key=lambda row: row["score"], reverse=True)
    return matches[:5]


def _coverage_status(need: dict[str, Any], matches: list[dict[str, Any]]) -> str:
    if not need["real_material_required"]:
        return "covered_by_graphic"
    if not matches:
        return "missing"
    strong = matches[0]
    if strong["kind"] in {"semantic_clip", "video_clip", "open_video", "web_screenshot", "open_image"}:
        return "covered"
    return "partial"


def _needs_claim_lineage(need: dict[str, Any]) -> bool:
    return bool(need.get("real_material_required")) and str(need.get("purpose") or "").lower() in {
        "hook",
        "setup",
        "reveal",
        "evidence",
        "main_info",
        "data",
        "counter",
    }


def _claim_lineage_status(segment: Segment | None) -> dict[str, Any]:
    if segment is None:
        return {"required": False, "supported": True, "support_level": "", "material_ids": [], "source_urls": []}
    lineage = segment.claim_lineage
    material_ids = list(segment.material_ids or [])
    source_urls = list(segment.source_urls or [])
    evidence_ids = list(segment.evidence_ids or [])
    support_level = str(getattr(lineage, "support_level", "") or "")
    supported = bool(material_ids or source_urls or evidence_ids) and support_level != "unsupported"
    return {
        "required": True,
        "supported": supported,
        "support_level": support_level or "unsupported",
        "material_ids": material_ids,
        "source_urls": source_urls,
    }


def _source_candidates_for_need(state: PipiState, need: dict[str, Any]) -> list[dict[str, str]]:
    rows: list[tuple[float, dict[str, str]]] = []
    seen: set[str] = set()

    def add(url: str, title: str, purpose: str, text: str) -> None:
        url = (url or "").strip()
        if not url or url.lower() in seen:
            return
        score = _overlap_score(need["query"], " ".join([title, purpose, text]))
        if score <= 0.01:
            return
        seen.add(url.lower())
        rows.append(
            (
                score,
                {
                    "url": url,
                    "title": title[:140],
                    "purpose": purpose[:120],
                    "score": round(score, 4),
                },
            )
        )

    for row in (state.script_plan or {}).get("source_map") or []:
        if not isinstance(row, dict):
            continue
        add(
            str(row.get("url") or ""),
            str(row.get("fact_id") or row.get("title") or "研究来源"),
            str(row.get("text") or "与缺素材段落相关的研究来源"),
            str(row.get("text") or ""),
        )

    topic = state.selected_topic
    if topic:
        for item in topic.source_items:
            add(item.url, item.title, item.summary or item.title, f"{item.title} {item.summary or ''}")

    pack = state.research_pack
    if pack:
        for row in pack.screenshot_targets:
            if not isinstance(row, dict):
                continue
            add(
                str(row.get("url") or ""),
                str(row.get("title") or row.get("purpose") or "截图来源"),
                str(row.get("purpose") or "补抓截图"),
                str(row.get("purpose") or row.get("text") or row),
            )

    rows.sort(key=lambda item: item[0], reverse=True)
    return [row for _, row in rows[:5]]


def _backfill_request(state: PipiState, need: dict[str, Any], plan: dict[str, Any] | None = None) -> dict[str, Any]:
    topic = state.selected_topic
    title = topic.title if topic else (state.user_brief or "AI 今日大事")
    keywords = topic.keywords if topic else []
    preferred = need["preferred_asset_kinds"]
    search_queries = [
        *(plan or {}).get("search_terms", []),
        need["visual_hint"],
        need["text"],
        f"{title} {need['purpose']}",
        " ".join([title, *keywords[:4]]),
    ]
    search_queries = [_clean_search_query(q, 96) for q in search_queries if q and str(q).strip()]
    search_queries = [q for q in search_queries if q]
    source_urls = list((plan or {}).get("source_targets") or _source_candidates_for_need(state, need))
    priority = 0.9 if need["purpose"] in {"setup", "evidence", "reveal"} else 0.75
    if need["purpose"] in {"data", "number", "metric"}:
        priority = 0.85
    title_seed = _compact((plan or {}).get("fallback_animation", {}).get("title_seed") or need["text"], 46)
    return {
        "request_id": f"backfill_{need['segment_id']}",
        "segment_id": need["segment_id"],
        "scene_id": (plan or {}).get("scene_id", f"scene_{need['order']:02d}_{need['segment_id']}"),
        "order": need["order"],
        "priority": priority,
        "reason": f"补真实素材：{title_seed}",
        "preferred_asset_kinds": preferred,
        "search_queries": list(dict.fromkeys(search_queries))[:5],
        "source_urls": source_urls,
        "suggested_sources": [
            kind for kind in ["web_screenshot", "open_video", "open_image", "article", "animation_data"] if kind in preferred
        ],
        "status": "queued",
    }


def _ai_video_placeholder(need: dict[str, Any]) -> dict[str, Any] | None:
    if need["purpose"] in {"data", "hook", "cta", "outro"}:
        return None
    return {
        "segment_id": need["segment_id"],
        "enabled": False,
        "reason": "预留：真实素材补抓仍缺口时，未来可用 AI 视频生成补画面；当前阶段不启用。",
        "prompt_seed": need["visual_hint"] or need["text"],
        "preferred_duration": 3.0,
    }


def build_story_package(state: PipiState) -> dict[str, Any]:
    topic = state.selected_topic
    script = state.final_script
    topic_keywords = topic.keywords if topic else []
    needs = [_need_from_segment(seg, topic_keywords) for seg in (script.segments if script else [])]
    segments_by_id = {seg.seg_id: seg for seg in (script.segments if script else [])}
    backfill_requests: list[dict[str, Any]] = []
    ai_video_placeholders: list[dict[str, Any]] = []
    scene_material_plan: list[dict[str, Any]] = []

    for need in needs:
        matches = _match_assets_for_need(state, need)
        need["matched_assets"] = matches
        coverage_status = _coverage_status(need, matches)
        lineage_status = _claim_lineage_status(segments_by_id.get(str(need.get("segment_id") or "")))
        lineage_status["required"] = _needs_claim_lineage(need)
        if lineage_status["required"] and not lineage_status["supported"]:
            # A segment can have a visually plausible clip but still be unsafe
            # as a factual claim if the script was never rebound to that
            # material. Keep this as a backfill/rebind gap instead of letting
            # the director assume the sentence is fully supported.
            coverage_status = "partial" if matches else "missing"
        need["claim_lineage"] = lineage_status
        need["coverage_status"] = coverage_status
        plan = _scene_material_plan(state, need)
        scene_material_plan.append(plan)
        need["scene_id"] = plan["scene_id"]
        need["scene_material_plan_id"] = plan["scene_id"]
        if need["coverage_status"] in {"missing", "partial"}:
            if need["real_material_required"]:
                backfill_requests.append(_backfill_request(state, need, plan))
        if need["coverage_status"] == "missing":
            placeholder = _ai_video_placeholder(need)
            if placeholder:
                ai_video_placeholders.append(placeholder)

    covered = sum(1 for need in needs if need["coverage_status"] in {"covered", "covered_by_graphic"})
    partial = sum(1 for need in needs if need["coverage_status"] == "partial")
    missing = sum(1 for need in needs if need["coverage_status"] == "missing")
    package = {
        "package_id": f"pkg_{state.run_id}",
        "topic_id": topic.topic_id if topic else "",
        "title": script.title if script else (topic.title if topic else state.user_brief or "AI 今日大事"),
        "core_conflict": (state.script_plan or {}).get("core_conflict", ""),
        "viewer_promise": (state.script_plan or {}).get("viewer_promise", ""),
        "storyline": (state.script_plan or {}).get("storyline", []),
        "source_map": (state.script_plan or {}).get("source_map", []),
        "scene_material_plan": scene_material_plan,
        "visual_needs": needs,
        "material_coverage": {
            "total_needs": len(needs),
            "covered": covered,
            "partial": partial,
            "missing": missing,
            "coverage_ratio": round((covered + partial * 0.5) / max(1, len(needs)), 3),
        },
        "material_backfill_requests": backfill_requests,
        "ai_video_placeholders": ai_video_placeholders,
        "ai_video_policy": {
            "reserved": True,
            "enabled": False,
            "note": "先保留接口，不在当前阶段生成 AI 视频。",
        },
    }
    return package


def save_story_package(state: PipiState) -> Path:
    if state.story_package is None:
        state.story_package = build_story_package(state)
    run_dir = state.to_run_dir(Path(state.config.get("data_dir", "./data")))
    path = run_dir / "story_package.json"
    path.write_text(json.dumps(state.story_package, ensure_ascii=False, indent=2), encoding="utf-8")
    return path
