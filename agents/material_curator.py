"""Material Curator - match indexed clips to script segments.

SentrySearch-style retrieval happens here: each script segment becomes a query,
indexed local video clips become candidates, and the output is a small set of
``semantic_clip`` assets for the director to use deterministically.
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path

from core.footage_policy import (
    action_units_from_metadata,
    preferred_action_unit,
    role_for_asset_kind,
    source_audio_policy_for_role,
)
from core.material_contract import bind_script_to_material
from core.material_memory import search as search_material_memory
from core.material_source_router import is_director_eligible
from core.segment_alignment import action_units_by_segment, refresh_script_action_units
from core.segment_contract import refresh_segment_contracts
from core.story_package import build_story_package, save_story_package
from core.state import MaterialAsset, PipiState, ScriptActionUnit, Segment
from core.visual_semantics import cosine, open_clip_text_embedding


_TOKEN_RE = re.compile(r"[a-zA-Z][a-zA-Z0-9_+-]{1,}|[\u4e00-\u9fff]{2,}|\d+(?:\.\d+)?")
_STOP = {
    "the", "and", "for", "with", "from", "this", "that", "into", "video",
    "素材", "开放", "许可", "这个", "今天", "新闻", "一个", "因为", "所以",
    "hook", "setup", "explain", "evidence", "data", "counter", "takeaway",
    "cta", "outro", "reveal", "purpose", "segment",
    "第一条", "第二条", "第三条", "事实", "注意", "补一刀", "判断",
    "http", "https", "www", "com", "org", "net", "cn", "io",
    "utm_source", "utm_campaign", "utm_content", "imageinfo", "original",
    "source_url", "local_path", "material_id", "kind", "title", "query",
    "cache", "screenshots", "png", "jpg", "jpeg", "webm", "mp4", "item", "id",
    # Visual engine/style names can be present on every segment, so they should
    # never become entity requirements for retrieval.
    "image_motion", "code_video", "html_anim", "broll", "screenshot",
    "data_card", "animation", "visual", "style",
    # These words are too broad for AI-news retrieval. Keeping them as match
    # terms makes generic "AI assistant" footage look relevant to almost every
    # segment.
    "ai", "llm", "llms", "model", "models", "assistant", "workflow",
}

_BROAD_MATCH_TERMS = {
    "agent", "agents", "assistant", "workflow", "automation", "demo", "tool", "tools",
    "coding", "code", "software", "developer", "interface", "screen", "video", "vs",
    "image_motion", "code_video", "html_anim", "broll", "screenshot", "data_card", "animation",
}

_NON_ENTITY_TERMS = _STOP | _BROAD_MATCH_TERMS | {
    "news", "hacker", "ycombinator", "upload", "wikimedia", "wikipedia",
    "creative", "commons", "attribution", "license", "provider",
    "material", "asset", "local", "path", "source", "url", "ready",
}


def _tokens(text: str) -> list[str]:
    return [t for t in (m.group(0).lower() for m in _TOKEN_RE.finditer(text or "")) if t not in _STOP]


def _meaningful_terms(terms: list[str]) -> list[str]:
    out: list[str] = []
    for term in terms:
        raw = term.removeprefix("visual:").lower()
        if raw in _STOP or raw.isdigit():
            continue
        if len(raw) < 2:
            continue
        out.append(term)
    return out


def _specific_terms(text: str) -> set[str]:
    terms = set(_tokens(text))
    def keep(term: str) -> bool:
        raw = term.lower()
        if raw in _NON_ENTITY_TERMS:
            return False
        if raw.startswith(("mat_", "seg_", "run_")):
            return False
        if re.fullmatch(r"[a-f0-9]{8,}", raw):
            return False
        if re.fullmatch(r"\d+(?:\.\d+)?", raw):
            return False
        return True

    proper = {
        match.group(0).lower()
        for match in re.finditer(r"\b[A-Z][A-Za-z0-9.+-]{2,}\b", text or "")
        if keep(match.group(0))
    }
    long_terms = {
        term
        for term in terms
        if len(term) >= 5 and keep(term) and re.search(r"[a-z0-9]", term)
    }
    return proper | long_terms


def _segment_query(segment: Segment) -> str:
    return " ".join(
        [
            segment.purpose,
            segment.text,
            segment.visual_hint,
            segment.visual_style,
            " ".join(segment.expected_comments or []),
        ]
    )


def _action_unit_query(segment: Segment, unit: ScriptActionUnit | None) -> str:
    if unit is None:
        return _segment_query(segment)
    return " ".join(
        [
            segment.purpose,
            unit.purpose,
            unit.text,
            " ".join(unit.keywords),
            segment.visual_hint,
            " ".join(segment.expected_comments or []),
        ]
    )


def _clip_text(asset: MaterialAsset) -> str:
    meta = asset.metadata or {}
    return " ".join(
        str(v or "")
        for v in [
            asset.title,
            asset.description,
            asset.purpose,
            meta.get("index_text"),
            asset.source_url,
        ]
    )


def _visual_preferences(query: str) -> set[str]:
    q = (query or "").lower()
    prefs: set[str] = set()
    if any(k in q for k in ("code", "coding", "vscode", "openrouter", "cline", "github", "agent", "workflow")):
        prefs.update({"screen_like", "interface", "dark_ui", "high_contrast"})
    if any(k in q for k in ("paper", "research", "论文", "研究", "页面", "source", "来源", "blog", "新闻")):
        prefs.update({"document_like", "screen_like", "diagram_like"})
    if any(k in q for k in ("security", "cyber", "漏洞", "防御", "黑客")):
        prefs.update({"dark_ui", "high_contrast", "technical"})
    if any(k in q for k in ("money", "funding", "亿美元", "收入", "交易", "增长", "percent", "%")):
        prefs.update({"document_like", "diagram_like", "light_ui"})
    if any(k in q for k in ("演示", "demo", "发布会", "操作", "教程")):
        prefs.update({"interface", "screen_like"})
    return prefs


def _visual_score(query: str, clip: MaterialAsset) -> tuple[float, list[str]]:
    metadata = clip.metadata or {}
    terms = set(str(t) for t in (metadata.get("visual_terms") or []))
    prefs = _visual_preferences(query)
    matched = sorted(terms & prefs)
    score = 0.0
    if prefs:
        score += min(0.18, 0.045 * len(matched))
    profile = metadata.get("visual_profile") or {}
    try:
        edge_density = float(profile.get("edge_density") or 0)
        contrast = float(profile.get("contrast") or 0)
        saturation = float(profile.get("saturation") or 0)
    except Exception:
        edge_density = contrast = saturation = 0.0
    q = (query or "").lower()
    if any(k in q for k in ("code", "coding", "agent", "workflow", "demo", "演示")):
        score += min(0.08, edge_density * 0.35)
        score += min(0.04, contrast * 0.18)
    if any(k in q for k in ("paper", "research", "论文", "页面", "source", "来源")) and saturation < 0.32:
        score += 0.04
    return min(0.24, score), matched


def _clip_embedding_score(query: str, clip: MaterialAsset, cfg: dict | None = None) -> float:
    metadata = clip.metadata or {}
    image_embedding = metadata.get("clip_embedding") or []
    if not image_embedding:
        return 0.0
    cfg = cfg or {}
    if cfg.get("clip_embedding_match", True) is False:
        return 0.0
    text_embedding = open_clip_text_embedding(
        query,
        model_name=str(cfg.get("clip_model_name") or metadata.get("clip_embedding_model") or "ViT-B-32"),
        pretrained=str(cfg.get("clip_pretrained") or metadata.get("clip_embedding_pretrained") or "laion2b_s34b_b79k"),
        device=str(cfg.get("clip_device") or metadata.get("clip_embedding_device") or "cpu"),
        backend=str(cfg.get("clip_embedding_backend") or metadata.get("clip_embedding_backend") or "subprocess"),
        timeout_seconds=int(cfg.get("clip_embedding_timeout_seconds") or 120),
    )
    similarity = cosine([float(v) for v in image_embedding], text_embedding)
    if similarity <= 0:
        return 0.0
    return min(0.28, similarity * 0.32)


def _score(query: str, clip: MaterialAsset, cfg: dict | None = None) -> tuple[float, list[str]]:
    q = Counter(_tokens(query))
    c = Counter(_tokens(_clip_text(clip)))
    if not q or not c:
        visual, visual_terms = _visual_score(query, clip)
        vector = _clip_embedding_score(query, clip, cfg)
        quality = _clip_quality_bonus(clip, cfg)
        scene = _scene_cut_bonus(clip, cfg)
        action = _action_unit_bonus(clip, cfg)
        matched = [f"visual:{term}" for term in visual_terms[:5]]
        if vector:
            matched.append("visual:clip_embedding")
        if scene and matched:
            matched.append("visual:scene_cut")
        if action and matched:
            matched.append("visual:complete_action")
        return visual + vector + quality + scene + action, matched
    matched = sorted(set(q) & set(c))
    overlap = sum(min(q[t], c[t]) for t in matched)
    lexical = overlap / math.sqrt(max(1, sum(q.values())) * max(1, sum(c.values())))
    specific = _specific_terms(query)
    specific_matched = sorted(specific & set(c))

    q_text = query.lower()
    c_text = _clip_text(clip).lower()
    boosts = 0.0
    for group in [
        ("code", "coding", "vscode", "openrouter", "cline", "github", "repo"),
        ("agent", "assistant", "workflow", "automation"),
        ("model", "llm", "gpt", "claude", "gemini", "qwen"),
        ("security", "cyber", "漏洞", "防御"),
        ("research", "paper", "研究", "论文"),
    ]:
        if any(t in q_text for t in group) and any(t in c_text for t in group):
            boosts += 0.08

    visual, visual_terms = _visual_score(query, clip)
    vector = _clip_embedding_score(query, clip, cfg)
    quality = _clip_quality_bonus(clip, cfg)
    scene = _scene_cut_bonus(clip, cfg)
    action = _action_unit_bonus(clip, cfg)
    combined = min(1.0, lexical + boosts + visual + vector + quality + scene + action)
    if specific and not specific_matched:
        # Named products/papers/models are hard constraints. A generic UI clip
        # may be visually adjacent, but using it as evidence for ActCam/UniPool
        # type beats is what made the previous cuts feel repetitive and fake.
        return 0.0, []
    elif specific_matched:
        combined += min(0.18, 0.06 * len(specific_matched))
        matched = sorted(set(matched) | set(specific_matched))
    extra_visual_terms = [f"visual:{term}" for term in visual_terms[:5]]
    if vector:
        extra_visual_terms.append("visual:clip_embedding")
    if scene and (matched or extra_visual_terms):
        extra_visual_terms.append("visual:scene_cut")
    if action and (matched or extra_visual_terms):
        extra_visual_terms.append("visual:complete_action")
    return combined, (matched[:10] + extra_visual_terms)


def _clip_quality_bonus(clip: MaterialAsset, cfg: dict | None = None) -> float:
    cfg = cfg or {}
    if cfg.get("clip_quality_weight", True) is False:
        return 0.0
    try:
        quality = float((clip.metadata or {}).get("clip_quality_score") or 0.0)
    except Exception:
        quality = 0.0
    return min(0.12, max(0.0, quality) * 0.12)


def _scene_cut_bonus(clip: MaterialAsset, cfg: dict | None = None) -> float:
    cfg = cfg or {}
    if cfg.get("scene_cut_bonus", True) is False:
        return 0.0
    metadata = clip.metadata or {}
    if metadata.get("scene_detector") != "pyscenedetect_content":
        return 0.0
    bonus = 0.035
    try:
        duration = float(metadata.get("duration_seconds") or 0.0)
    except Exception:
        duration = 0.0
    if 1.2 <= duration <= 7.5:
        bonus += 0.025
    try:
        motion = float(metadata.get("scene_motion_score") or 0.0)
    except Exception:
        motion = 0.0
    bonus += min(0.025, max(0.0, motion) * 0.12)
    return min(0.085, bonus)


def _action_unit_bonus(clip: MaterialAsset, cfg: dict | None = None) -> float:
    cfg = cfg or {}
    if cfg.get("action_unit_bonus", True) is False:
        return 0.0
    metadata = clip.metadata or {}
    unit = preferred_action_unit(metadata)
    if not unit:
        return 0.0
    if not unit.get("complete_action"):
        return 0.0
    bonus = 0.045
    if unit.get("keep_whole_action"):
        bonus += 0.02
    try:
        duration = float(unit.get("duration_seconds") or metadata.get("duration_seconds") or 0.0)
    except Exception:
        duration = 0.0
    if 1.2 <= duration <= 8.0:
        bonus += 0.02
    try:
        motion = float(unit.get("motion_score") or metadata.get("scene_motion_score") or 0.0)
    except Exception:
        motion = 0.0
    bonus += min(0.02, max(0.0, motion) * 0.10)
    return min(0.105, bonus)


def _visual_diversity_key(clip: MaterialAsset) -> str:
    metadata = clip.metadata or {}
    scene_key = str(metadata.get("source_scene_key") or "").strip()
    if scene_key:
        return f"scene:{scene_key}"
    key = str(metadata.get("visual_diversity_key") or "").strip()
    if key:
        return key
    terms = ",".join(str(term) for term in (metadata.get("visual_terms") or [])[:4])
    frame_hash = str((metadata.get("frame_hashes") or [metadata.get("frame_hash") or ""])[0] or "")[:8]
    return f"{terms}|{frame_hash}".strip("|") or _parent_key(clip)


def _candidate_clips(assets: list[MaterialAsset]) -> list[MaterialAsset]:
    return [
        asset
        for asset in assets
        if asset.kind == "video_clip"
        and asset.status == "ready"
        and asset.local_path
        and is_director_eligible(asset, default=True)
        and Path(asset.local_path).expanduser().exists()
    ]


def _memory_clip_asset(record, *, score: float, segment: Segment) -> MaterialAsset | None:
    if record.kind not in {"video_clip", "semantic_clip", "open_video", "stock_video"}:
        return None
    if not record.local_path or not Path(record.local_path).expanduser().exists():
        return None
    metadata = dict(record.metadata or {})
    material_role = role_for_asset_kind(record.kind, purpose=segment.purpose)
    action_unit = preferred_action_unit(metadata)
    return MaterialAsset(
        kind="video_clip",
        provider=f"{record.provider or 'material_memory'}:memory",
        source_url=record.source_url,
        title=record.title,
        description=record.description,
        purpose=f"memory recall for {segment.purpose}: {segment.text[:80]}",
        local_path=record.local_path,
        status="ready",
        license=record.license,
        metadata={
            **metadata,
            "memory_hash": record.hash,
            "memory_asset_id": record.asset_id,
            "memory_recall_score": round(score, 4),
            "segment_id": segment.seg_id,
            "segment_order": segment.order,
            "segment_purpose": segment.purpose,
            "material_role": material_role,
            "source_audio_policy": source_audio_policy_for_role(material_role),
            "action_units": action_units_from_metadata(metadata),
            "action_unit_id": str((action_unit or {}).get("unit_id") or ""),
            "curation_method": "material_memory_recall",
        },
    )


def _recall_memory_clips(state: PipiState, cfg: dict) -> list[MaterialAsset]:
    if not state.final_script or cfg.get("material_memory_recall", True) is False:
        return []
    limit = int(cfg.get("material_memory_recall_per_segment", 2))
    if limit <= 0:
        return []
    recalled: list[MaterialAsset] = []
    seen = {
        _clip_key(asset)
        for asset in (state.material_pack.assets if state.material_pack else [])
        if asset.local_path
    }
    for segment in state.final_script.segments:
        if (segment.purpose or "").lower() in {"hook", "punchline", "cta", "outro", "data"}:
            continue
        query = _segment_query(segment)
        try:
            results = search_material_memory(query, limit=limit, config=state.config)
        except Exception:
            continue
        for result in results:
            asset = _memory_clip_asset(result.record, score=result.score, segment=segment)
            if not asset:
                continue
            key = _clip_key(asset)
            if key in seen:
                continue
            seen.add(key)
            recalled.append(asset)
    return recalled


def _clip_key(asset: MaterialAsset) -> str:
    metadata = asset.metadata or {}
    return str(
        metadata.get("clip_key")
        or f"{asset.source_url or asset.local_path}:{metadata.get('start_seconds')}:{metadata.get('end_seconds')}"
        or asset.asset_id
    )


def _parent_key(asset: MaterialAsset) -> str:
    metadata = asset.metadata or {}
    return str(metadata.get("parent_asset_id") or asset.source_url or asset.local_path or asset.asset_id)


def _source_scene_key(asset: MaterialAsset) -> str:
    return str((asset.metadata or {}).get("source_scene_key") or "")


def _build_semantic_clip(
    segment: Segment,
    clip: MaterialAsset,
    *,
    score: float,
    matched_terms: list[str],
    query_text: str | None = None,
    script_action_unit: ScriptActionUnit | None = None,
) -> MaterialAsset:
    meta = dict(clip.metadata or {})
    query = query_text or _segment_query(segment)
    material_role = role_for_asset_kind(clip.kind, purpose=segment.purpose)
    source_audio_policy = source_audio_policy_for_role(material_role)
    action_units = action_units_from_metadata(meta)
    action_unit = preferred_action_unit(meta)
    script_unit_payload = script_action_unit.model_dump() if script_action_unit else None
    return MaterialAsset(
        kind="semantic_clip",
        provider=f"{clip.provider}:semantic",
        source_url=clip.source_url,
        title=clip.title,
        description=clip.description,
        purpose=f"{segment.purpose}: {segment.text[:80]}",
        local_path=clip.local_path,
        status="ready",
        license=clip.license,
        attribution=clip.attribution,
        mime_type=clip.mime_type,
        metadata={
            **meta,
            "segment_id": segment.seg_id,
            "segment_order": segment.order,
            "segment_purpose": segment.purpose,
            "material_role": material_role,
            "source_audio_policy": source_audio_policy,
            "action_units": action_units,
            "action_unit_id": str((action_unit or {}).get("unit_id") or ""),
            "script_action_unit_id": script_action_unit.unit_id if script_action_unit else "",
            "script_action_unit_purpose": script_action_unit.purpose if script_action_unit else "",
            "script_action_unit_text": script_action_unit.text if script_action_unit else "",
            "script_action_unit": script_unit_payload,
            "query_text": query,
            "match_score": round(score, 4),
            "matched_terms": matched_terms,
            "visual_terms_used": [t.removeprefix("visual:") for t in matched_terms if t.startswith("visual:")],
            "curation_method": "sentrysearch_lightweight_retrieval",
        },
    )


def run(state: PipiState) -> PipiState:
    if not state.material_pack or not state.final_script:
        return state
    cfg = state.config.get("material_curator", {})
    if cfg.get("enabled", True) is False:
        return state
    if not state.action_units:
        refresh_script_action_units(state, stage="material_curator_prevoice", add_decision=False)
    units_by_segment = action_units_by_segment(state.action_units)

    recalled_memory_clips = _recall_memory_clips(state, cfg)
    if recalled_memory_clips:
        state.material_pack.assets.extend(recalled_memory_clips)

    clips = _candidate_clips(state.material_pack.assets)
    if not clips:
        state.story_package = build_story_package(state)
        refresh_script_action_units(state, stage="material_curator", add_decision=False)
        refresh_segment_contracts(state, stage="material_curator")
        story_package_path = save_story_package(state)
        coverage = state.story_package.get("material_coverage", {}) if state.story_package else {}
        backfill = state.story_package.get("material_backfill_requests", []) if state.story_package else []
        state.add_decision(
            agent="material_curator",
            decision_type="semantic_clip_match",
            chosen={
                "clips_available": 0,
                "semantic_clips": 0,
                "memory_recalled_clips": len(recalled_memory_clips),
                "story_package": str(story_package_path),
                "coverage": coverage,
                "backfill_requests": len(backfill),
            },
            rationale="没有可检索本地视频片段，仍生成故事项目包和补抓请求。",
            confidence=0.2,
        )
        return state

    max_assignments = int(cfg.get("max_assignments", 10))
    max_per_segment = int(cfg.get("max_per_segment", 1))
    min_score = float(cfg.get("min_score", 0.08))
    max_reuse_per_video = int(cfg.get("max_reuse_per_video", 1))
    max_reuse_per_clip = int(cfg.get("max_reuse_per_clip", 1))
    max_reuse_per_visual_signature = int(cfg.get("max_reuse_per_visual_signature", 2))
    max_reuse_per_source_scene = int(cfg.get("max_reuse_per_source_scene", 1))

    existing = {
        (
            str(asset.metadata.get("segment_id")),
            _clip_key(asset),
        )
        for asset in state.material_pack.assets
        if asset.kind == "semantic_clip"
    }
    video_reuse: Counter[str] = Counter(
        _parent_key(asset)
        for asset in state.material_pack.assets
        if asset.kind == "semantic_clip"
    )
    clip_reuse: Counter[str] = Counter(
        _clip_key(asset)
        for asset in state.material_pack.assets
        if asset.kind == "semantic_clip"
    )
    visual_reuse: Counter[str] = Counter(
        _visual_diversity_key(asset)
        for asset in state.material_pack.assets
        if asset.kind == "semantic_clip"
    )
    scene_reuse: Counter[str] = Counter(
        _source_scene_key(asset)
        for asset in state.material_pack.assets
        if asset.kind == "semantic_clip" and _source_scene_key(asset)
    )
    semantic_clips: list[MaterialAsset] = []

    for segment in state.final_script.segments:
        purpose = (segment.purpose or "").lower()
        if purpose in {"hook", "punchline", "cta", "outro", "data"}:
            continue
        picked = 0
        segment_units = units_by_segment.get(segment.seg_id) or []
        query_units: list[ScriptActionUnit | None] = segment_units or [None]
        for script_unit in query_units:
            if picked >= max_per_segment or len(semantic_clips) >= max_assignments:
                break
            query = _action_unit_query(segment, script_unit)
            ranked: list[tuple[float, list[str], MaterialAsset]] = []
            for clip in clips:
                parent = _parent_key(clip)
                clip_key = _clip_key(clip)
                visual_key = _visual_diversity_key(clip)
                scene_key = _source_scene_key(clip)
                if clip_reuse[clip_key] >= max_reuse_per_clip:
                    continue
                if video_reuse[parent] >= max_reuse_per_video:
                    continue
                if visual_reuse[visual_key] >= max_reuse_per_visual_signature:
                    continue
                if scene_key and scene_reuse[scene_key] >= max_reuse_per_source_scene:
                    continue
                score, matched = _score(query, clip, cfg)
                # Prefer real video for source-heavy narrative beats.
                if purpose in {"setup", "evidence", "reveal", "info_point"}:
                    score += 0.03
                if script_unit and script_unit.purpose in {"evidence", "data", "hook"}:
                    score += 0.02
                if video_reuse[parent]:
                    score -= min(0.18, 0.06 * video_reuse[parent])
                if not _meaningful_terms(matched):
                    continue
                if score >= min_score:
                    ranked.append((score, matched, clip))
            ranked.sort(key=lambda row: row[0], reverse=True)
            for score, matched, clip in ranked:
                clip_key = _clip_key(clip)
                if clip_reuse[clip_key] >= max_reuse_per_clip:
                    continue
                key = (segment.seg_id, clip_key)
                if key in existing:
                    continue
                semantic_clips.append(
                    _build_semantic_clip(
                        segment,
                        clip,
                        score=score,
                        matched_terms=matched,
                        query_text=query,
                        script_action_unit=script_unit,
                    )
                )
                existing.add(key)
                parent = _parent_key(clip)
                visual_key = _visual_diversity_key(clip)
                scene_key = _source_scene_key(clip)
                video_reuse[parent] += 1
                clip_reuse[clip_key] += 1
                visual_reuse[visual_key] += 1
                if scene_key:
                    scene_reuse[scene_key] += 1
                picked += 1
                if picked >= max_per_segment or len(semantic_clips) >= max_assignments:
                    break
        if len(semantic_clips) >= max_assignments:
            break

    if semantic_clips:
        state.material_pack.assets.extend(semantic_clips)

    material_rebind_report: dict | None = None
    if semantic_clips or recalled_memory_clips:
        # The screenwriter binds before final semantic video clips exist. Once
        # SentrySearch-style curation has selected per-segment clips, close the
        # loop by refreshing claim_lineage. Do this without rewriting narration:
        # after hook/editor stages, text changes would desync voice/subtitle
        # intent and can reintroduce repetitive "先看真实来源" phrasing.
        writing_cfg = state.config.setdefault("writing", {})
        old_rewrite = writing_cfg.get("rewrite_unbacked_segments")
        writing_cfg["rewrite_unbacked_segments"] = False
        try:
            state.final_script, material_rebind_report = bind_script_to_material(state.final_script, state)
        finally:
            if old_rewrite is None:
                writing_cfg.pop("rewrite_unbacked_segments", None)
            else:
                writing_cfg["rewrite_unbacked_segments"] = old_rewrite

    state.story_package = build_story_package(state)
    refresh_script_action_units(state, stage="material_curator", add_decision=False)
    refresh_segment_contracts(state, stage="material_curator")
    story_package_path = save_story_package(state)
    coverage = state.story_package.get("material_coverage", {}) if state.story_package else {}
    backfill = state.story_package.get("material_backfill_requests", []) if state.story_package else []

    run_dir = state.to_run_dir(Path(state.config.get("data_dir", "./data")))
    materials_dir = run_dir / "materials"
    materials_dir.mkdir(parents=True, exist_ok=True)
    (materials_dir / "curated_clips.json").write_text(
        json.dumps([clip.model_dump() for clip in semantic_clips], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (materials_dir / "material_pack.json").write_text(
        state.material_pack.model_dump_json(indent=2),
        encoding="utf-8",
    )

    state.add_decision(
        agent="material_curator",
        decision_type="semantic_clip_match",
        chosen={
            "clips_available": len(clips),
            "semantic_clips": len(semantic_clips),
            "memory_recalled_clips": len(recalled_memory_clips),
            "segments_considered": len(state.final_script.segments),
            "max_assignments": max_assignments,
            "unique_clip_keys": len({_clip_key(clip) for clip in semantic_clips}),
            "unique_source_scenes": len({_source_scene_key(clip) for clip in semantic_clips if _source_scene_key(clip)}),
            "story_package": str(story_package_path),
            "coverage": coverage,
            "backfill_requests": len(backfill),
            "material_rebind": material_rebind_report,
        },
        rationale="按脚本文案检索本地视频片段，并生成 story_package，把研究、稿子、素材、导演需求闭环。",
        confidence=0.8 if semantic_clips else 0.35,
    )
    return state
