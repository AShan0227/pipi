"""Material-backed writing contract.

The script should not invent visual beats and hope the director can find
matching material later. This module turns the material pack into evidence units
that the planner/screenwriter can write from, then binds factual script segments
back to those units.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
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
from core.state import ClaimLineage, MaterialAsset, PipiState, Script, Segment
from core.visual_spec import sanitize_public_text


_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_.+-]{1,}|[\u4e00-\u9fff]{2,}|\d+(?:\.\d+)?")
_STOP = {
    "the", "and", "for", "with", "from", "this", "that",
    "今天", "这个", "一个", "我们", "他们", "视频", "素材", "画面", "新闻",
}
_FACT_PURPOSES = {"hook", "setup", "reveal", "evidence", "main_info", "data", "counter"}
_COMMENTARY_PURPOSES = {"opinion", "takeaway", "utility", "cta", "outro", "punchline"}
_SOURCE_KINDS = {"web_screenshot", "open_image"}
_AMBIENT_VIDEO_KINDS = {"semantic_clip", "video_clip", "open_video", "stock_video"}


def _clean(text: object, limit: int = 160) -> str:
    return re.sub(r"\s+", " ", sanitize_public_text(text)).strip(" ：:，,。.")[:limit]


def _drop_generic_material_note(text: object) -> str:
    cleaned = _clean(text, 180)
    lowered = cleaned.lower()
    if any(
        marker in lowered
        for marker in (
            "video_query",
            "source video",
            "页面不做正文抓取",
            "交给 video",
            "二次补抓",
            "导演重排",
            "转场补位",
            "正文太短",
            "保留为截图候选",
        )
    ):
        return ""
    if cleaned in {
        "来源页面可截图展示",
        "来源核验",
        "背景补充",
        "视频来源页可作为画面线索，优先下载或截图后使用",
    }:
        return ""
    return cleaned


def _tokens(text: str) -> list[str]:
    return [token for token in (m.group(0).lower() for m in _TOKEN_RE.finditer(text or "")) if token not in _STOP]


def _score(a: str, b: str) -> float:
    q = Counter(_tokens(a))
    c = Counter(_tokens(b))
    if not q or not c:
        return 0.0
    matched = set(q) & set(c)
    return sum(min(q[t], c[t]) for t in matched) / max(1.0, (sum(q.values()) * sum(c.values())) ** 0.5)


def _entity_overlap_bonus(a: str, b: str) -> float:
    """Boost exact named-entity matches so OncoAgent does not bind to generic AI."""
    q = {token.lower() for token in re.findall(r"[A-Za-z][A-Za-z0-9_.+-]{2,}", a or "")}
    c = {token.lower() for token in re.findall(r"[A-Za-z][A-Za-z0-9_.+-]{2,}", b or "")}
    q = {token for token in q if token not in {"the", "and", "for", "with", "this", "that"}}
    c = {token for token in c if token not in {"the", "and", "for", "with", "this", "that"}}
    if not q or not c:
        return 0.0
    return min(0.36, 0.18 * len(q & c))


def _asset_exists(asset: MaterialAsset) -> bool:
    return bool(asset.local_path and Path(asset.local_path).expanduser().exists())


def _video_query_has_candidate(asset: MaterialAsset) -> bool:
    candidates = (asset.metadata or {}).get("candidates")
    if not isinstance(candidates, list):
        return False
    return any(isinstance(row, dict) and str(row.get("url") or "").strip() for row in candidates)


def _url_key(url: str | None) -> str:
    raw = str(url or "").strip().lower()
    return raw.split("#", 1)[0].rstrip("/")


def _host_for_url(url: str | None) -> str:
    raw = re.sub(r"^https?://", "", str(url or "").strip().lower()).split("/", 1)[0]
    return raw.removeprefix("www.")


def _is_generic_source_title(title: str | None, url: str | None) -> bool:
    cleaned = _clean(title, 120).lower()
    if not cleaned:
        return True
    host = _host_for_url(url)
    generic = {
        "youtube.com",
        "www.youtube.com",
        "youtu.be",
        "x.com",
        "twitter.com",
        "github.com",
        "news.ycombinator.com",
        "upload.wikimedia.org",
    }
    return cleaned in generic or bool(host and cleaned in {host, f"www.{host}"})


def _article_lookup(state: PipiState) -> dict[str, MaterialAsset]:
    lookup: dict[str, MaterialAsset] = {}
    if not state.material_pack:
        return lookup
    for asset in state.material_pack.assets:
        if asset.kind != "article" or not asset.source_url:
            continue
        lookup[_url_key(asset.source_url)] = asset
    return lookup


def _article_for_asset(asset: MaterialAsset, articles_by_url: dict[str, MaterialAsset]) -> MaterialAsset | None:
    return articles_by_url.get(_url_key(asset.source_url))


def _unit_from_asset(asset: MaterialAsset, *, articles_by_url: dict[str, MaterialAsset] | None = None) -> dict[str, Any] | None:
    visual_style = ""
    ready = False
    evidence_level = "source"
    meta = asset.metadata or {}
    if asset.kind in {"semantic_clip", "video_clip"} and not (meta.get("start_seconds") is not None and meta.get("end_seconds") is not None):
        return None
    if asset.kind in {"semantic_clip", "video_clip", "open_video", "stock_video"} and asset.status == "ready" and _asset_exists(asset):
        visual_style = "broll"
        ready = True
        evidence_level = "ambient"
    elif asset.kind == "web_screenshot" and asset.status == "ready" and _asset_exists(asset):
        visual_style = "screenshot"
        ready = True
    elif asset.kind == "open_image" and asset.status in {"ready", "candidate"} and asset.source_url:
        visual_style = "screenshot"
        ready = True
        evidence_level = "source"
    elif asset.kind == "video_query" and asset.status in {"ready", "candidate"} and _video_query_has_candidate(asset):
        # A video_query is only a search lead. It is useful for director/backfill,
        # but it is not a ready visual asset and must not satisfy the writing
        # contract for factual claims.
        return None
    if not visual_style or not ready:
        return None

    linked_article = _article_for_asset(asset, articles_by_url or {})
    linked_title = linked_article.title if linked_article else ""
    if linked_title and _is_generic_source_title(linked_title, asset.source_url):
        linked_title = ""
    linked_summary = _drop_generic_material_note(linked_article.description or linked_article.purpose) if linked_article else ""
    asset_description = _drop_generic_material_note(asset.description)
    candidate_titles = " ".join(
        str(row.get("title") or "")
        for row in (meta.get("candidates") if isinstance(meta.get("candidates"), list) else [])
        if isinstance(row, dict)
    )
    material_role = normalize_material_role(
        meta.get("material_role"),
        default=role_for_asset_kind(asset.kind, purpose=meta.get("segment_purpose") or asset.purpose),
    )
    source_audio_policy = normalize_source_audio_policy(
        meta.get("source_audio_policy") or meta.get("audio_policy"),
        default=source_audio_policy_for_role(material_role),
    )
    action_units = action_units_from_metadata(meta)
    preferred_unit = preferred_action_unit(meta)
    asset_title = "" if _is_generic_source_title(asset.title, asset.source_url) else asset.title
    preferred_title = linked_title or asset_title or asset.purpose or asset_description or meta.get("query") or asset.source_url
    text = _clean(" ".join([
        linked_title,
        linked_summary,
        asset_title,
        asset_description,
        asset.purpose,
        asset.source_url,
        str(meta.get("query") or ""),
        str(meta.get("media_query") or ""),
        candidate_titles,
    ]), 420)
    title = _clean(preferred_title, 80)
    summary = _clean(linked_summary or asset_description or asset.purpose or title, 140)
    return {
        "material_id": asset.asset_id,
        "kind": asset.kind,
        "status": asset.status,
        "visual_style": visual_style,
        "title": title,
        "summary": summary,
        "source_url": asset.source_url,
        "local_path": asset.local_path or "",
        "query": _clean(meta.get("query") or meta.get("media_query") or title, 100),
        "support_text": text,
        "ready_visual": True,
        "evidence_level": evidence_level,
        "material_role": material_role,
        "source_audio_policy": source_audio_policy,
        "action_units": action_units,
        "action_unit_id": str((preferred_unit or {}).get("unit_id") or ""),
        "clip_key": str(meta.get("clip_key") or ""),
        "parent_key": str(meta.get("parent_asset_id") or asset.source_url or asset.local_path or asset.asset_id),
        "start_seconds": meta.get("start_seconds"),
        "end_seconds": meta.get("end_seconds"),
        "source_scene_key": str(meta.get("source_scene_key") or ""),
        "source_scene_index": meta.get("source_scene_index"),
        "scene_detector": str(meta.get("scene_detector") or ""),
    }


def material_evidence_units(state: PipiState, *, limit: int = 14) -> list[dict[str, Any]]:
    """Return deduped, visual-usable units that the script is allowed to cite."""
    units: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    articles_by_url = _article_lookup(state)
    if state.material_pack:
        for asset in state.material_pack.assets:
            unit = _unit_from_asset(asset, articles_by_url=articles_by_url)
            if not unit:
                continue
            key = (
                str(unit.get("kind") or ""),
                str(unit.get("source_url") or "").lower(),
                str(unit.get("title") or "").lower(),
                str(unit.get("clip_key") or unit.get("source_scene_key") or ""),
            )
            if key in seen:
                continue
            seen.add(key)
            units.append(unit)

    writing_cfg = ((state.config or {}).get("writing", {}) or {})
    visual_generation_cfg = ((state.config or {}).get("visual_generation", {}) or {})
    local_animation_cfg = (visual_generation_cfg.get("local_animation", {}) or {})
    allow_animation_units = bool(
        writing_cfg.get("allow_animation_data_units", False)
        or local_animation_cfg.get("enabled", False)
    )
    if allow_animation_units and state.research_pack:
        for idx, row in enumerate(state.research_pack.animation_data[:4], start=1):
            if not isinstance(row, dict):
                continue
            title = _clean(row.get("title") or row.get("chart") or "数据动画", 80)
            units.append(
                {
                    "material_id": f"research_pack.animation_data.{idx}",
                    "kind": "animation_data",
                    "status": "ready",
                    "visual_style": "animation",
                    "title": title,
                    "summary": _clean(row.get("summary") or title, 140),
                    "source_url": "",
                    "local_path": "",
                    "query": title,
                    "support_text": _clean(" ".join([title, str(row.get("data") or ""), str(row.get("unit") or "")]), 360),
                    "ready_visual": True,
                    "evidence_level": "source",
                }
            )

    priority = {
        "web_screenshot": 0,
        "semantic_clip": 1,
        "video_clip": 2,
        "open_video": 3,
        "open_image": 4,
        "animation_data": 9,
    }
    units.sort(key=lambda unit: (priority.get(str(unit.get("kind")), 9), str(unit.get("title") or "")))
    try:
        max_per_parent = int(writing_cfg.get("material_max_units_per_parent", 4))
    except Exception:
        max_per_parent = 4
    max_per_parent = max(1, max_per_parent)
    parent_counts: defaultdict[str, int] = defaultdict(int)
    filtered: list[dict[str, Any]] = []
    for unit in units:
        parent = str(unit.get("parent_key") or unit.get("source_url") or unit.get("material_id") or "")
        kind = str(unit.get("kind") or "")
        if kind in _AMBIENT_VIDEO_KINDS and parent and parent_counts[parent] >= max_per_parent:
            continue
        if parent:
            parent_counts[parent] += 1
        filtered.append(unit)
        if len(filtered) >= limit:
            break
    return filtered


def material_contract(state: PipiState, *, limit: int = 14) -> dict[str, Any]:
    units = material_evidence_units(state, limit=limit)
    by_kind: dict[str, int] = {}
    for unit in units:
        kind = str(unit.get("kind") or "")
        by_kind[kind] = by_kind.get(kind, 0) + 1
    return {
        "mode": "material_backed_script",
        "rule": "事实段只能围绕这些素材单元写；没有素材就补抓或改稿，不要先写无法配画面的字幕。",
        "units": units,
        "by_kind": by_kind,
        "unit_count": len(units),
    }


def _needs_material(segment: Segment) -> bool:
    purpose = (segment.purpose or "").lower()
    style = (segment.visual_style or "").lower()
    return purpose in _FACT_PURPOSES or style in {"screenshot", "broll", "clip_search", "animation"}


def _looks_specific(text: str) -> bool:
    """Specific claims need source evidence, not generic motion b-roll."""
    if re.search(r"\d", text or ""):
        return True
    if re.search(r"[A-Z][A-Za-z]+(?:[A-Z][A-Za-z]+|[\s-][A-Z][A-Za-z]+)", text or ""):
        return True
    keywords = (
        "gowers", "meta", "anthropic", "latent", "openai", "deepseek",
        "google", "gemini", "claude", "oncoagent", "venturebeat",
        "论文", "报道", "博客", "数据", "增长", "裁员", "评论", "分",
        "模型", "评测", "公司", "来源",
    )
    lower = (text or "").lower()
    return any(k in lower for k in keywords)


def _is_source_unit(unit: dict[str, Any]) -> bool:
    return str(unit.get("kind") or "") in _SOURCE_KINDS or str(unit.get("evidence_level") or "") == "source"


def _is_ambient_unit(unit: dict[str, Any]) -> bool:
    return str(unit.get("kind") or "") in _AMBIENT_VIDEO_KINDS or str(unit.get("evidence_level") or "") == "ambient"


def _unit_prompt(unit: dict[str, Any]) -> str:
    parts = [
        f"material_id={unit.get('material_id')}",
        f"kind={unit.get('kind')}",
        f"title={unit.get('title')}",
        f"source_url={unit.get('source_url')}",
        f"local_path={unit.get('local_path')}",
        f"query={unit.get('query')}",
        f"clip_key={unit.get('clip_key')}",
        f"parent_key={unit.get('parent_key')}",
        f"start_seconds={unit.get('start_seconds')}",
        f"end_seconds={unit.get('end_seconds')}",
        f"source_scene_key={unit.get('source_scene_key')}",
        f"source_scene_index={unit.get('source_scene_index')}",
        f"scene_detector={unit.get('scene_detector')}",
        f"material_role={unit.get('material_role')}",
        f"source_audio_policy={unit.get('source_audio_policy')}",
        f"action_unit_id={unit.get('action_unit_id')}",
    ]
    return "; ".join(
        part for part in parts
        if part
        and not part.endswith("=")
        and not part.endswith("=None")
    )


def _lineage_for_segment(
    segment: Segment,
    unit: dict[str, Any] | None,
    *,
    score: float = 0.0,
    support_level: str | None = None,
    notes: str = "",
) -> ClaimLineage:
    material_id = str((unit or {}).get("material_id") or "")
    source_url = str((unit or {}).get("source_url") or "")
    source_title = str((unit or {}).get("title") or "")
    level = support_level or str((unit or {}).get("evidence_level") or "")
    if level not in {"source", "ambient", "commentary", "unsupported"}:
        level = "source" if source_url else "unsupported"
    return ClaimLineage(
        segment_id=segment.seg_id,
        order=segment.order,
        purpose=segment.purpose,
        text=segment.text,
        evidence_ids=[material_id] if material_id else [],
        material_ids=[material_id] if material_id else [],
        source_urls=[source_url] if source_url else [],
        source_titles=[source_title] if source_title else [],
        support_level=level,  # type: ignore[arg-type]
        coverage_score=round(max(0.0, min(1.0, score)), 4),
        notes=notes,
    )


def _attach_lineage(segment: Segment, lineage: ClaimLineage) -> None:
    segment.claim_lineage = lineage
    segment.evidence_ids = list(dict.fromkeys(lineage.evidence_ids))
    segment.material_ids = list(dict.fromkeys(lineage.material_ids))
    segment.source_urls = list(dict.fromkeys(lineage.source_urls))


def _rewrite_segment_text(segment: Segment, unit: dict[str, Any]) -> str:
    title = _clean(unit.get("title") or unit.get("summary") or "这条来源", 42)
    summary = _clean(unit.get("summary") or unit.get("support_text") or title, 72)
    purpose = (segment.purpose or "").lower()
    if purpose == "hook":
        return _clean(segment.text, 24) if segment.text else f"今天先看{title}"
    if purpose == "data":
        return f"这里有个关键数字：{summary}"
    if purpose in {"setup", "reveal", "evidence", "main_info"}:
        return f"先看这条真实来源：{summary}"
    if purpose == "counter":
        return f"但这条来源也提醒我们：{summary}"
    return segment.text


def bind_script_to_material(script: Script, state: PipiState) -> tuple[Script, dict[str, Any]]:
    """Bind factual segments to evidence units and rewrite unsupported beats."""
    contract = material_contract(state)
    units = list(contract["units"])
    if not units:
        for seg in script.segments:
            if _needs_material(seg):
                _attach_lineage(
                    seg,
                    _lineage_for_segment(
                        seg,
                        None,
                        support_level="unsupported",
                        notes="No material evidence units were available.",
                    ),
                )
        return script, {
            "mode": "material_backed_script",
            "unit_count": 0,
            "bound_segments": 0,
            "rewritten_segments": 0,
            "unbound_segments": [seg.seg_id for seg in script.segments if _needs_material(seg)],
        }

    max_reuse = int((((state.config or {}).get("writing", {}) or {}).get("material_max_reuse_per_unit", 2)))
    rewrite_unbacked = bool((((state.config or {}).get("writing", {}) or {}).get("rewrite_unbacked_segments", True)))
    used: defaultdict[str, int] = defaultdict(int)
    bound = 0
    rewritten = 0
    unbound: list[str] = []

    for segment in script.segments:
        if not _needs_material(segment):
            continue
        query = " ".join([segment.text, segment.visual_hint, segment.purpose])
        purpose = (segment.purpose or "").lower()
        needs_source = purpose in _FACT_PURPOSES and _looks_specific(query)
        eligible = [
            unit for unit in units
            if used[str(unit.get("material_id"))] < max_reuse
        ]
        if needs_source:
            source_units = [unit for unit in eligible if _is_source_unit(unit)]
            non_animation_sources = [
                unit for unit in source_units
                if str(unit.get("kind") or "") != "animation_data"
            ]
            if purpose != "data" and non_animation_sources:
                source_units = non_animation_sources
            if source_units:
                eligible = source_units
        scored = []
        for unit in eligible:
            support_text = str(unit.get("support_text") or "")
            score = _score(query, support_text) + _entity_overlap_bonus(query, support_text)
            if needs_source and _is_ambient_unit(unit) and score < 0.24:
                continue
            scored.append((score, unit))
        scored.sort(key=lambda row: row[0], reverse=True)
        chosen = scored[0][1] if scored else None
        best_score = scored[0][0] if scored else 0.0
        if not chosen:
            unbound.append(segment.seg_id)
            _attach_lineage(
                segment,
                _lineage_for_segment(
                    segment,
                    None,
                    support_level="unsupported",
                    notes="No eligible material met the support threshold.",
                ),
            )
            continue
        material_id = str(chosen.get("material_id") or "")
        min_score = 0.10 if needs_source else 0.06
        if rewrite_unbacked and best_score < min_score and (segment.purpose or "").lower() not in _COMMENTARY_PURPOSES:
            before = segment.text
            segment.text = _rewrite_segment_text(segment, chosen)
            if segment.text != before:
                rewritten += 1
        segment.visual_style = str(chosen.get("visual_style") or segment.visual_style)
        segment.visual_hint = _unit_prompt(chosen)
        _attach_lineage(
            segment,
            _lineage_for_segment(
                segment,
                chosen,
                score=best_score,
                notes="Bound by material_contract.bind_script_to_material.",
            ),
        )
        used[material_id] += 1
        bound += 1

    return script, {
        "mode": "material_backed_script",
        "unit_count": len(units),
        "bound_segments": bound,
        "rewritten_segments": rewritten,
        "unbound_segments": unbound,
        "unit_reuse": dict(used),
    }
