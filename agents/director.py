"""Director - 把脚本变分镜"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

from agents._helpers import call_llm_json, load_prompt, render_brand_block
from core.footage_policy import (
    action_units_from_metadata,
    preferred_action_unit,
    role_for_asset_kind,
    source_audio_policy_for_role,
)
from core.material_readiness import evaluate_material_gate
from core.quality_guards import enforce_storyboard_guards
from core.state import MaterialAsset, MaterialPack, PipiState, Script, Shot, Storyboard
from core.visual_spec import compact_text, dump_visual_spec, parse_visual_spec, sanitize_public_text


_URL_RE = re.compile(r"https?://[^\s'\"<>]+")

_VALID_ENGINES = {
    "code_video", "ai_gen", "comfy_image", "broll", "clip_search",
    "screen_capture", "reaction", "freeze_frame", "image_motion", "html_anim",
    "screenshot", "animation", "vibe_motion", "blank",
}


def _trim(text: object, limit: int = 120) -> str:
    out = re.sub(r"\s+", " ", str(text or "")).strip()
    return out[:limit]


_INTERNAL_PUBLIC_MARKERS = (
    "material_id",
    "material_contract",
    "local_path",
    "source_url",
    "kind=",
    "补真实素材",
    "公开视频候选",
    "主题语义开放素材",
    "主来源相关开放素材",
    "资料缺口",
    "素材缺口",
    "二次补抓",
    "导演重排",
    "转场补位",
    "正文太短",
    "保留为截图候选",
    "fallback",
    "placeholder",
)

_INTERNAL_PREFIX_RE = re.compile(
    r"^\s*(?:hook|setup|evidence|main_info|counter|opinion|utility|outro|data|reveal|"
    r"补真实素材|公开视频候选|主题语义开放素材|主来源相关开放素材)\s*[:：]\s*",
    flags=re.I,
)


def _compact_json(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def _as_list(value: object) -> list:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, tuple | set):
        return list(value)
    if isinstance(value, dict):
        return [{"key": k, "value": v} for k, v in value.items()]
    return [value]


def _asset_file_exists(asset: MaterialAsset) -> bool:
    if not asset.local_path:
        return False
    return Path(asset.local_path).expanduser().exists()


def _asset_url(asset: MaterialAsset) -> str:
    return (asset.source_url or "").strip()


_DIRECTOR_CONCEPTS: dict[str, tuple[str, ...]] = {
    "leaderboard": ("leaderboard", "leaderboards", "ranking", "rankings", "排行", "排行榜", "榜单", "89000", "89k", "116种语言", "52个模型"),
    "paper": ("paper", "arxiv", "research", "论文", "研究", "abs/"),
    "actcam": ("actcam", "camera control", "motion control", "相机控制", "运动控制"),
    "unipool": ("unipool", "mixture-of-experts", "moe", "expert routing", "专家池", "专家路由"),
    "terminalbench": ("terminal-bench", "terminalbench", "terminal bench", "terminal", "终端", "65.2", "47.8"),
    "openai": ("openai", "gpt-5", "gpt5", "gpt-5.5", "gpt5.5"),
    "anthropic": ("anthropic", "claude"),
    "meta": ("meta", "llama", "facebook", "员工", "士气", "离职", "痛苦"),
    "deepseek": ("deepseek", "deepseekv4", "deepseek v4"),
    "oncoagent": ("oncoagent", "oncology", "肿瘤", "医疗", "联邦学习", "clinical decision"),
    "carousel": ("carousel", "chatbot", "轮播图", "聊天机器人"),
    "ai_video_bug": ("ai video", "video for years", "闪烁", "flicker", "bug", "haunted ai video"),
    "ai_art": ("ai art", "hate ai art", "ai 艺术", "艺术"),
    "hackernews": ("hacker news", "hackernews", "news.ycombinator", "hn ", "hn热帖", "热帖"),
    "spacex": ("spacex", "colossus", "xai", "x.ai"),
    "reddit": ("reddit", "subreddit"),
    "south_africa": ("south africa", "home affairs", "南非", "内政部"),
    "security": ("security", "cyber", "vulnerability", "漏洞", "网络安全"),
    "startup": ("startup", "funding", "融资", "增长", "arr"),
}

_HARD_DIRECTOR_CONCEPTS = {
    "leaderboard",
    "actcam",
    "unipool",
    "terminalbench",
    "openai",
    "anthropic",
    "meta",
    "deepseek",
    "oncoagent",
    "carousel",
    "ai_video_bug",
    "ai_art",
    "hackernews",
    "spacex",
    "reddit",
    "south_africa",
    "security",
}

_SEGMENT_BOUND_VISUAL_ENGINES = {"screenshot", "broll", "clip_search", "screen_capture"}
_VIDEO_QUERY_REPLACEABLE_HTML_COMPONENTS = {
    "transition_card",
    "process_card",
    "takeaway_card",
    "material_gap_card",
}


def _asset_search_text(asset: MaterialAsset) -> str:
    meta = asset.metadata or {}
    candidates = meta.get("candidates") if isinstance(meta.get("candidates"), list) else []
    candidate_text = " ".join(
        " ".join(str(candidate.get(key) or "") for key in ("title", "url", "channel"))
        for candidate in candidates
        if isinstance(candidate, dict)
    )
    return " ".join(
        str(value or "")
        for value in [
            asset.kind,
            asset.title,
            asset.description,
            asset.purpose,
            asset.source_url,
            meta.get("query"),
            meta.get("media_query"),
            meta.get("index_text"),
            " ".join(str(x) for x in meta.get("matched_terms") or []),
            " ".join(str(x) for x in meta.get("visual_terms") or []),
            candidate_text,
        ]
    )


def _director_concepts(text: str | None) -> set[str]:
    lowered = (text or "").lower()
    out = {
        concept
        for concept, needles in _DIRECTOR_CONCEPTS.items()
        if any(needle in lowered for needle in needles)
    }
    if ("89000" in lowered or "89,000" in lowered) and ("116" in lowered or "52" in lowered):
        out.add("leaderboard")
    return out


def _hard_query_concepts(query_text: str | None) -> set[str]:
    return _director_concepts(query_text) & _HARD_DIRECTOR_CONCEPTS


def _material_asset_relevance_score(asset: MaterialAsset, query_text: str | None) -> float:
    if not query_text:
        return 0.01

    haystack = _asset_search_text(asset)
    haystack_lower = haystack.lower()
    query_concepts = _director_concepts(query_text)
    asset_concepts = _director_concepts(haystack)
    hard_concepts = query_concepts & _HARD_DIRECTOR_CONCEPTS
    if hard_concepts and not (hard_concepts & asset_concepts):
        return 0.0

    try:
        from agents.material_curator import _score

        base_score, _matched = _score(query_text, asset)
    except Exception:
        base_score = 0.0

    q = Counter(token.lower() for token in re.findall(r"[a-zA-Z0-9_.+-]{2,}|[\u4e00-\u9fff]{2,}", query_text or ""))
    c = Counter(token.lower() for token in re.findall(r"[a-zA-Z0-9_.+-]{2,}|[\u4e00-\u9fff]{2,}", haystack_lower))
    matched_tokens = set(q) & set(c)
    lexical = 0.0
    if q and c:
        lexical = sum(min(q[token], c[token]) for token in matched_tokens) / max(
            1.0,
            (sum(q.values()) * sum(c.values())) ** 0.5,
        )

    concept_bonus = min(0.36, 0.12 * len(query_concepts & asset_concepts))
    number_bonus = 0.0
    for number in re.findall(r"\d+(?:\.\d+)?", query_text or ""):
        if len(number) >= 2 and number in haystack_lower:
            number_bonus += 0.04

    return min(1.0, max(base_score, lexical) + concept_bonus + min(0.12, number_bonus))


def _ready_screenshot_assets(material_pack: MaterialPack | None) -> list[MaterialAsset]:
    if not material_pack:
        return []
    out: list[MaterialAsset] = []
    for asset in material_pack.assets:
        if asset.kind == "web_screenshot" and asset.status == "ready" and _asset_file_exists(asset):
            out.append(asset)
        elif asset.kind == "open_image" and asset.status == "ready" and _asset_file_exists(asset):
            out.append(asset)
    return out


def _enrich_screenshot_assets(
    screenshots: list[MaterialAsset],
    material_pack: MaterialPack | None,
) -> list[MaterialAsset]:
    if not material_pack:
        return screenshots
    article_by_url = {
        _asset_url(asset).lower().rstrip("/"): asset
        for asset in material_pack.assets
        if asset.kind == "article" and _asset_url(asset)
    }
    enriched: list[MaterialAsset] = []
    for asset in screenshots:
        article = article_by_url.get(_asset_url(asset).lower().rstrip("/"))
        if not article:
            enriched.append(asset)
            continue
        enriched.append(
            asset.model_copy(
                update={
                    "title": asset.title if asset.title and asset.title != _host_for_url(asset.source_url) else article.title,
                    "description": " ".join(part for part in [asset.description, article.description] if part),
                    "purpose": " ".join(part for part in [asset.purpose, article.title, article.purpose] if part),
                }
            )
        )
    return enriched


def _ready_open_video_assets(material_pack: MaterialPack | None) -> list[MaterialAsset]:
    if not material_pack:
        return []
    priority = {"semantic_clip": 0, "video_clip": 1, "open_video": 2}
    cut_clips = [
        asset
        for asset in material_pack.assets
        if asset.kind in {"semantic_clip", "video_clip"}
        and asset.status == "ready"
        and _asset_file_exists(asset)
        and asset.metadata.get("start_seconds") is not None
        and asset.metadata.get("end_seconds") is not None
    ]
    raw_open_videos = [
        asset
        for asset in material_pack.assets
        if asset.kind == "open_video"
        and asset.status == "ready"
        and _asset_file_exists(asset)
    ]
    # If PySceneDetect/OpenCLIP already produced real sub-clips, keep the
    # director on those cut points. Raw whole-video fallback is only useful when
    # the indexer did not manage to create usable slices at all.
    out = cut_clips or raw_open_videos
    out.sort(
        key=lambda asset: (
            priority.get(asset.kind, 9),
            -float(asset.metadata.get("match_score") or 0.0),
            -_video_quality_rank_bonus(asset),
            float(asset.metadata.get("start_seconds") or 0.0),
        )
    )
    return out


def _ready_video_query_assets(material_pack: MaterialPack | None) -> list[MaterialAsset]:
    if not material_pack:
        return []
    def has_candidate(asset: MaterialAsset) -> bool:
        meta = asset.metadata or {}
        candidates = meta.get("candidates") if isinstance(meta.get("candidates"), list) else []
        return any(
            isinstance(candidate, dict) and str(candidate.get("url") or "").strip()
            for candidate in candidates
        )
    out = [
        asset
        for asset in material_pack.assets
        if asset.kind == "video_query"
        and asset.status in {"candidate", "ready"}
        and ((asset.metadata or {}).get("query") or asset.title)
        and has_candidate(asset)
    ]
    out.sort(key=lambda asset: str((asset.metadata or {}).get("query") or asset.title or ""))
    return out


def _failed_material_urls(material_pack: MaterialPack | None) -> set[str]:
    if not material_pack:
        return set()
    failed_statuses = {"failed", "skipped"}
    return {
        _asset_url(asset).lower()
        for asset in material_pack.assets
        if asset.status in failed_statuses and _asset_url(asset)
    }


def _host_for_url(url: str | None) -> str:
    if not url:
        return ""
    try:
        return urlparse(url).netloc.lower().removeprefix("www.")
    except Exception:
        return ""


def _failed_material_hosts(material_pack: MaterialPack | None) -> set[str]:
    if not material_pack:
        return set()
    out: set[str] = set()
    for asset in material_pack.assets:
        if asset.status not in {"failed", "skipped"}:
            continue
        host = _host_for_url(asset.source_url)
        if host:
            out.add(host)
    return out


def _ready_material_urls(material_pack: MaterialPack | None) -> set[str]:
    if not material_pack:
        return set()
    return {
        _asset_url(asset).lower()
        for asset in material_pack.assets
        if asset.status in {"ready", "candidate"} and _asset_url(asset)
    }


def _prompt_urls(text: str | None) -> list[str]:
    return [match.group(0).rstrip("，。,.);]}>") for match in _URL_RE.finditer(text or "")]


def _is_video_query_prompt(text: str | None) -> bool:
    raw = (text or "").strip()
    if not raw.startswith("{"):
        return False
    try:
        data = json.loads(raw)
    except Exception:
        return False
    return isinstance(data, dict) and data.get("kind") == "video_query"


def _video_query_key_from_prompt(text: str | None) -> str:
    raw = (text or "").strip()
    if not raw.startswith("{"):
        return ""
    try:
        data = json.loads(raw)
    except Exception:
        return ""
    if not isinstance(data, dict) or data.get("kind") != "video_query":
        return ""
    return str(data.get("query") or data.get("title") or data.get("candidate_url") or "").strip()


def _video_query_prompt_text(text: str | None) -> str:
    raw = (text or "").strip()
    if not raw.startswith("{"):
        return raw
    try:
        data = json.loads(raw)
    except Exception:
        return raw
    if not isinstance(data, dict) or data.get("kind") != "video_query":
        return raw
    return " ".join(
        str(data.get(key) or "")
        for key in (
            "query",
            "title",
            "purpose",
            "candidate_title",
            "candidate_channel",
            "candidate_url",
        )
    )


def _contains_failed_material_reference(
    text: str | None,
    *,
    failed_urls: set[str],
    failed_hosts: set[str],
    ready_urls: set[str],
) -> bool:
    if not text or not (failed_urls or failed_hosts):
        return False
    if _is_video_query_prompt(text):
        return False
    for url in _prompt_urls(text):
        key = url.lower()
        if key in ready_urls:
            continue
        host = _host_for_url(url)
        if key in failed_urls or host in failed_hosts:
            return True
    return False


def _safe_material_screenshot_targets(
    pack_urls: list[dict],
    material_pack: MaterialPack | None,
) -> list[dict]:
    """Only give the director URLs that have a reasonable chance of rendering."""
    failed_urls = _failed_material_urls(material_pack)
    failed_hosts = _failed_material_hosts(material_pack)
    ready_by_url = {_asset_url(asset).lower(): asset for asset in _ready_screenshot_assets(material_pack)}
    out: list[dict] = []
    seen: set[str] = set()

    for asset in _ready_screenshot_assets(material_pack):
        url = _asset_url(asset)
        if not url or url.lower() in seen:
            continue
        out.append(
            {
                "url": url,
                "purpose": asset.purpose or asset.title or "原始来源",
                "title": asset.title,
                "provider": asset.provider,
                "status": asset.status,
                "local_path": asset.local_path,
                "license": asset.license,
            }
        )
        seen.add(url.lower())

    for row in pack_urls:
        if not isinstance(row, dict):
            continue
        url = str(row.get("url") or "").strip()
        if not url:
            continue
        key = url.lower()
        host = _host_for_url(url)
        if key in seen or key in failed_urls:
            continue
        if host in failed_hosts and key not in ready_by_url:
            continue
        # If material_scout explicitly touched the URL, keep only ready/candidate rows.
        material_asset = ready_by_url.get(key)
        if row.get("status") in {"failed", "skipped"} and not material_asset:
            continue
        out.append(row)
        seen.add(key)

    return out


def _screenshot_prompt_from_asset(asset: MaterialAsset) -> str:
    if asset.kind == "web_screenshot" and asset.local_path:
        return json.dumps(
            {
                "kind": "web_screenshot",
                "url": asset.source_url,
                "local_path": asset.local_path,
                "purpose": asset.purpose or asset.title or "原始来源",
                "title": asset.title,
                "provider": asset.provider,
            },
            ensure_ascii=False,
        )
    if asset.kind == "open_image" and asset.local_path:
        return json.dumps(
            {
                "kind": "open_image",
                "url": asset.source_url,
                "local_path": asset.local_path,
                "purpose": asset.purpose or asset.title or "开放图片素材",
                "title": asset.title,
                "provider": asset.provider,
            },
            ensure_ascii=False,
        )
    return f"{asset.source_url} {asset.purpose or asset.title or '原始来源'}".strip()


def _open_video_prompt_from_asset(asset: MaterialAsset, *, start_seconds: float = 2.0) -> str:
    metadata = asset.metadata or {}
    start = metadata.get("start_seconds", start_seconds)
    end = metadata.get("end_seconds")
    kind = "semantic_clip" if asset.kind in {"semantic_clip", "video_clip"} else "open_video"
    action_units = action_units_from_metadata(metadata)
    action_unit = preferred_action_unit(metadata)
    material_role = metadata.get("material_role") or role_for_asset_kind(asset.kind, purpose=asset.purpose)
    source_audio_policy = metadata.get("source_audio_policy") or source_audio_policy_for_role(material_role)
    return json.dumps(
        {
            "kind": kind,
            "local_path": asset.local_path,
            "source_url": asset.source_url,
            "title": asset.title,
            "purpose": asset.purpose,
            "provider": asset.provider,
            "license": asset.license,
            "attribution": asset.attribution,
            "start_seconds": start,
            "end_seconds": end,
            "clip_key": _video_prompt_clip_key(asset),
            "parent_key": _video_parent_key(asset),
            "source_scene_key": metadata.get("source_scene_key"),
            "source_scene_index": metadata.get("source_scene_index"),
            "scene_detector": metadata.get("scene_detector"),
            "index_method": metadata.get("index_method"),
            "segment_id": metadata.get("segment_id"),
            "match_score": metadata.get("match_score"),
            "matched_terms": metadata.get("matched_terms"),
            "material_role": material_role,
            "source_audio_policy": source_audio_policy,
            "audio_policy": source_audio_policy,
            "action_unit_id": metadata.get("action_unit_id") or ((action_unit or {}).get("unit_id")),
            "action_unit": action_unit,
            "action_units": action_units[:2],
            "script_action_unit_id": metadata.get("script_action_unit_id"),
            "script_action_unit_purpose": metadata.get("script_action_unit_purpose"),
            "script_action_unit_text": metadata.get("script_action_unit_text"),
            "complete_action": metadata.get("complete_action", (action_unit or {}).get("complete_action")),
            "keep_whole_action": metadata.get("keep_whole_action", (action_unit or {}).get("keep_whole_action")),
            "action_unit_boundary_source": metadata.get("action_unit_boundary_source") or (action_unit or {}).get("boundary_source"),
            "clip_quality_score": metadata.get("clip_quality_score"),
            "scene_motion_score": metadata.get("scene_motion_score"),
        },
        ensure_ascii=False,
    )


def _compact_video_prompt_from_asset(asset: MaterialAsset) -> str:
    metadata = asset.metadata or {}
    return _compact_json(
        {
            "kind": "semantic_clip" if asset.kind in {"semantic_clip", "video_clip"} else "open_video",
            "local_path": asset.local_path,
            "title": _trim(asset.title, 60),
            "segment_id": metadata.get("segment_id"),
            "start_seconds": metadata.get("start_seconds"),
            "end_seconds": metadata.get("end_seconds"),
            "clip_key": _video_prompt_clip_key(asset),
            "parent_key": _video_parent_key(asset),
            "source_scene_key": metadata.get("source_scene_key"),
            "source_scene_index": metadata.get("source_scene_index"),
            "scene_detector": metadata.get("scene_detector"),
            "match_score": metadata.get("match_score"),
            "action_unit_id": metadata.get("action_unit_id") or ((preferred_action_unit(metadata) or {}).get("unit_id")),
            "script_action_unit_id": metadata.get("script_action_unit_id"),
            "script_action_unit_purpose": metadata.get("script_action_unit_purpose"),
            "complete_action": metadata.get("complete_action"),
            "action_unit_boundary_source": metadata.get("action_unit_boundary_source"),
        }
    )


def _compact_video_query_prompt_from_asset(asset: MaterialAsset) -> str:
    metadata = asset.metadata or {}
    candidates = metadata.get("candidates") if isinstance(metadata.get("candidates"), list) else []
    first = candidates[0] if candidates and isinstance(candidates[0], dict) else {}
    candidate_urls = [
        str(candidate.get("url") or "").strip()
        for candidate in candidates
        if isinstance(candidate, dict) and str(candidate.get("url") or "").strip()
    ][:3]
    return _compact_json(
        {
            "kind": "video_query",
            "query": metadata.get("query") or asset.title,
            "title": _trim(asset.title, 80),
            "purpose": _trim(asset.purpose, 80),
            "candidate_url": first.get("url") or "",
            "candidate_urls": candidate_urls,
            "candidate_title": _trim(first.get("title"), 80),
            "candidate_channel": _trim(first.get("channel"), 60),
        }
    )


def _video_clip_key(asset: MaterialAsset) -> str:
    metadata = asset.metadata or {}
    source = asset.source_url or asset.local_path
    start = metadata.get("start_seconds")
    end = metadata.get("end_seconds")
    if source and start not in (None, "") and end not in (None, ""):
        try:
            return f"{source}:{float(start):.2f}:{float(end):.2f}"
        except Exception:
            return f"{source}:{start}:{end}"
    return str(metadata.get("clip_key") or asset.asset_id)


def _video_prompt_clip_key(asset: MaterialAsset) -> str:
    metadata = asset.metadata or {}
    return str(metadata.get("clip_key") or _video_clip_key(asset))


def _video_parent_key(asset: MaterialAsset) -> str:
    metadata = asset.metadata or {}
    return str(asset.source_url or asset.local_path or metadata.get("parent_key") or metadata.get("parent_asset_id") or asset.asset_id)


def _video_scene_key(asset: MaterialAsset) -> str:
    metadata = asset.metadata or {}
    source = asset.source_url or asset.local_path
    scene_index = metadata.get("source_scene_index")
    if source and scene_index not in (None, ""):
        return f"{source}:scene:{scene_index}"
    return str(metadata.get("source_scene_key") or _video_clip_key(asset) or "")


def _segment_by_id(script: Script) -> dict[str, object]:
    return {segment.seg_id: segment for segment in script.segments}


def _eligible_video_shots(
    storyboard: Storyboard,
    script: Script,
    *,
    failed_urls: set[str],
    failed_hosts: set[str],
    ready_urls: set[str],
) -> list[Shot]:
    segment_by_id = _segment_by_id(script)
    candidates: list[Shot] = []
    for shot in storyboard.shots:
        segment = segment_by_id.get(shot.segment_id)
        purpose = (getattr(segment, "purpose", "") or "").lower()
        if purpose in {"hook", "punchline", "data"}:
            continue
        if shot.visual_engine in {"animation", "freeze_frame", "reaction"}:
            continue
        if shot.visual_engine == "broll":
            if _broll_prompt_data(shot):
                continue
            candidates.append(shot)
            continue
        if _contains_failed_material_reference(
            shot.visual_prompt,
            failed_urls=failed_urls,
            failed_hosts=failed_hosts,
            ready_urls=ready_urls,
        ):
            candidates.insert(0, shot)
        elif shot.visual_engine in {"code_video", "image_motion", "clip_search"}:
            candidates.append(shot)
        elif shot.visual_engine == "html_anim" and _is_video_query_replaceable_html_anim(shot):
            candidates.append(shot)
        elif shot.visual_engine == "screenshot" and "local_path" not in (shot.visual_prompt or ""):
            candidates.append(shot)
    return candidates


def _is_video_query_replaceable_html_anim(shot: Shot) -> bool:
    spec = parse_visual_spec(shot.visual_prompt)
    return spec is None or spec.component in _VIDEO_QUERY_REPLACEABLE_HTML_COMPONENTS


def _spread_targets(candidates: list[Shot], target_count: int) -> list[Shot]:
    """Sample candidate shots across the whole timeline instead of front-loading b-roll."""
    if target_count <= 0 or len(candidates) <= target_count:
        return candidates
    if target_count == 1:
        return candidates
    indexes = {
        round(i * (len(candidates) - 1) / (target_count - 1))
        for i in range(target_count)
    }
    chosen = [candidates[idx] for idx in sorted(indexes)]
    chosen_ids = {shot.shot_id for shot in chosen}
    # Keep the rest as fallbacks if one sampled point cannot use a video asset.
    chosen.extend(shot for shot in candidates if shot.shot_id not in chosen_ids)
    return chosen


def _pick_video_asset_for_shot(
    videos: list[MaterialAsset],
    segment_id: str,
    used_asset_ids: set[str],
    used_clip_keys: set[str],
    used_parent_keys: set[str] | Counter[str] | None = None,
    *,
    query_text: str | None = None,
    allow_reuse: bool = False,
    allow_cross_segment: bool = False,
    fallback_index: int = 0,
    max_parent_reuse: int = 1,
) -> MaterialAsset | None:
    used_parent_keys = used_parent_keys if used_parent_keys is not None else set()
    used_scene_keys = {
        _video_scene_key(asset)
        for asset in videos
        if _video_scene_key(asset) and _video_clip_key(asset) in used_clip_keys
    }

    def parent_available(asset: MaterialAsset) -> bool:
        parent = _video_parent_key(asset)
        if isinstance(used_parent_keys, Counter):
            return used_parent_keys[parent] < max_parent_reuse
        return parent not in used_parent_keys

    def available(asset: MaterialAsset) -> bool:
        if _video_clip_key(asset) in used_clip_keys:
            return False
        scene_key = _video_scene_key(asset)
        if scene_key and scene_key in used_scene_keys:
            return False
        if not parent_available(asset):
            return False
        if not allow_reuse and asset.asset_id in used_asset_ids:
            return False
        return True

    def relevant_pool(candidates: list[MaterialAsset]) -> list[MaterialAsset]:
        if not query_text:
            return sorted(candidates, key=lambda asset: (-_video_quality_rank_bonus(asset), asset.asset_id))
        scored = [
            (score + _video_quality_rank_bonus(asset), _video_quality_rank_bonus(asset), asset)
            for asset in candidates
            if (score := _video_asset_relevance_score(asset, query_text)) >= 0.05
        ]
        scored.sort(key=lambda row: (row[0], row[1]), reverse=True)
        return [asset for _, _, asset in scored]

    pools = [
        [
            asset
            for asset in videos
            if asset.kind == "semantic_clip"
            and asset.metadata.get("segment_id") == segment_id
            and available(asset)
        ],
    ]
    if allow_cross_segment:
        pools.append(
            relevant_pool(
                [
                    asset
                    for asset in videos
                    if asset.kind == "semantic_clip"
                    and available(asset)
                ]
            )
        )
        pools.append(
            relevant_pool(
                [
                    asset
                    for asset in videos
                    if asset.kind == "video_clip"
                    and available(asset)
                ]
            )
        )
        pools.append(
            relevant_pool(
                [
                    asset
                    for asset in videos
                    if asset.kind == "open_video"
                    and available(asset)
                ]
            )
        )
    for pool in pools:
        if pool:
            return pool[fallback_index % len(pool)]
    return None


def _video_asset_relevance_score(asset: MaterialAsset, query_text: str | None) -> float:
    """Score generic video assets before the director uses them as b-roll.

    Semantic clips are matched upstream. This lightweight guard is for generic
    open videos, where the old behavior was "first available clip wins".
    """
    return _material_asset_relevance_score(asset, query_text)


def _video_quality_rank_bonus(asset: MaterialAsset) -> float:
    metadata = asset.metadata or {}
    try:
        quality = float(metadata.get("clip_quality_score") or 0.0)
    except Exception:
        quality = 0.0
    try:
        match = float(metadata.get("match_score") or 0.0)
    except Exception:
        match = 0.0
    action_bonus = 0.0
    action_unit = preferred_action_unit(metadata)
    if bool(metadata.get("complete_action") or (action_unit or {}).get("complete_action")):
        action_bonus += 0.045
    if bool(metadata.get("keep_whole_action") or (action_unit or {}).get("keep_whole_action")):
        action_bonus += 0.02
    return min(0.22, quality * 0.10 + match * 0.06 + action_bonus)


def _shot_material_query(shot: Shot, script: Script) -> str:
    segment = _segment_by_id(script).get(shot.segment_id)
    parts = [
        getattr(segment, "purpose", ""),
        getattr(segment, "text", ""),
        getattr(segment, "visual_hint", ""),
        getattr(segment, "visual_style", ""),
        shot.visual_prompt,
        shot.caption_overlay,
    ]
    return " ".join(str(part or "") for part in parts)


def _segment_material_query(shot: Shot, script: Script) -> str:
    """Query the script beat itself, without the current visual prompt.

    This is important when validating an existing director choice: if the
    current prompt is already wrong, including it in the query reinforces the
    wrong entity.
    """
    segment = _segment_by_id(script).get(shot.segment_id)
    parts = [
        getattr(segment, "purpose", ""),
        getattr(segment, "text", ""),
        getattr(segment, "visual_hint", ""),
        getattr(segment, "visual_style", ""),
    ]
    return " ".join(str(part or "") for part in parts)


def _broll_prompt_data(shot: Shot) -> dict | None:
    if shot.visual_engine != "broll" or not shot.visual_prompt:
        return None
    try:
        data = json.loads(shot.visual_prompt)
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    if data.get("kind") not in {"semantic_clip", "video_clip", "open_video"}:
        return None
    return data


def _screenshot_prompt_data(shot: Shot) -> dict | None:
    if shot.visual_engine != "screenshot" or not shot.visual_prompt:
        return None
    try:
        data = json.loads(shot.visual_prompt)
    except Exception:
        text = shot.visual_prompt or ""
        match = re.search(r"https?://\S+", text)
        if not match:
            return None
        return {"kind": "web_screenshot", "url": match.group(0).rstrip("),.;，。"), "title": text}
    if not isinstance(data, dict) or data.get("kind") not in {"web_screenshot", "open_image"}:
        return None
    return data


def _prompt_screenshot_key(data: dict) -> str:
    return str(data.get("url") or data.get("source_url") or data.get("local_path") or data.get("title") or "")


def _screenshot_asset_key(asset: MaterialAsset) -> str:
    return (_asset_url(asset) or asset.local_path or asset.source_url or asset.title or asset.asset_id or "").lower()


def _mark_screenshot_bridge_used(asset: MaterialAsset, used_screenshot_keys: set[str]) -> None:
    if asset.asset_id:
        used_screenshot_keys.add(asset.asset_id)
    if key := _screenshot_asset_key(asset):
        used_screenshot_keys.add(key)


def _prompt_video_clip_key(data: dict) -> str:
    source = data.get("source_url") or data.get("url") or data.get("local_path")
    start = data.get("start_seconds")
    end = data.get("end_seconds")
    if source and start not in (None, "") and end not in (None, ""):
        try:
            return f"{source}:{float(start):.2f}:{float(end):.2f}"
        except Exception:
            return f"{source}:{start}:{end}"
    return str(data.get("clip_key") or data.get("title") or "")


def _prompt_video_parent_key(data: dict) -> str:
    return str(data.get("source_url") or data.get("url") or data.get("local_path") or data.get("parent_key") or data.get("title") or "")


def _prompt_video_scene_key(data: dict) -> str:
    source = data.get("source_url") or data.get("url") or data.get("local_path")
    scene_index = data.get("source_scene_index")
    if source and scene_index not in (None, ""):
        return f"{source}:scene:{scene_index}"
    return str(data.get("source_scene_key") or _prompt_video_clip_key(data) or "")


def _demote_to_material_gap_card(shot: Shot, fallback_text: str) -> None:
    # Missing-material beats should not become on-screen "background" cards.
    # A plain black hold is less noisy and avoids pretending a synthetic card is evidence.
    shot.visual_engine = "blank"
    shot.visual_prompt = "material_gap_hidden_no_real_source"
    shot.caption_overlay = ""
    shot.transition_in = "cut"
    shot.transition_out = "cut"
    shot.asset_path = ""
    shot.asset_status = "planned"


_CALENDAR_NUMBER_RE = re.compile(
    r"(?:20\d{2}|19\d{2})\s*[年/-]\s*\d{1,2}\s*(?:月|/-)?\s*\d{0,2}\s*日?"
    r"|\d{1,2}\s*月\s*\d{1,2}\s*日"
    r"|\b\d{1,2}[/-]\d{1,2}\b"
)
_MEANINGFUL_METRIC_RE = re.compile(
    r"(?P<value>\d[\d,]*(?:\.\d+)?)\s*"
    r"(?P<unit>"
    r"x\s*/\s*year|x/year|倍|%|％|"
    r"万亿美元|亿美元|亿美金|万美元|亿元|美元|美金|"
    r"亿|万|个模型|个LLM|种语言|家公司|篇论文|条|次|小时|分钟|秒|"
    r"comparisons?|models?|llms?|languages?|papers?|benchmarks?|stars?"
    r")",
    flags=re.I,
)


def _text_without_calendar_numbers(text: str) -> str:
    text = _CALENDAR_NUMBER_RE.sub(" ", text or "")
    text = re.sub(r"\b20\d{2}\b", " ", text)
    return text


def _meaningful_metric_values(text: str, limit: int = 3) -> list[str]:
    cleaned = _text_without_calendar_numbers(text)
    values: list[str] = []
    for match in _MEANINGFUL_METRIC_RE.finditer(cleaned):
        metric = re.sub(r"\s+", "", match.group(0))
        if metric and metric not in values:
            values.append(metric)
        if len(values) >= limit:
            break
    return values


def _segment_key_phrases(segment: object | None, limit: int = 4) -> list[str]:
    text = sanitize_public_text(getattr(segment, "text", "") if segment else "")
    text = re.sub(r"https?://\S+", "", text)
    out: list[str] = []

    def add(value: str) -> None:
        value = sanitize_public_text(value).strip(" ，。！？!?:：'‘’“”")
        if not value or value in out:
            return
        if len(value) > 12:
            return
        out.append(value)

    known_terms = [
        "Anthropic", "Claude", "OpenAI", "DeepSeek", "Meta", "Llama",
        "OncoAgent", "TerminalBench", "Hacker News", "Latent Space", "NYT",
        "轮播图", "聊天机器人", "开发者生态", "医疗AI", "业务落地",
        "模型发布", "最强模型", "落地能力", "客户需求", "闪烁 Bug",
    ]
    lowered = text.lower()
    for term in known_terms:
        if term.lower() in lowered:
            add(term)
        if len(out) >= limit:
            break

    for metric in _meaningful_metric_values(text, limit=limit):
        add(metric)
        if len(out) >= limit:
            break

    if len(out) < limit:
        purpose = (getattr(segment, "purpose", "") if segment else "").lower()
        defaults = {
            "hook": ["开场冲突"],
            "setup": ["关键信号"],
            "evidence": ["真实来源"],
            "main_info": ["关键信息"],
            "counter": ["反方观点"],
            "opinion": ["我的判断"],
            "utility": ["行动建议"],
            "outro": ["最后记住"],
        }
        for item in defaults.get(purpose, ["信息补充"]):
            add(item)
    return out


def _segment_metrics(segment: object | None) -> dict[str, object]:
    text = getattr(segment, "text", "") if segment else ""
    metrics: dict[str, object] = {}
    for number in _meaningful_metric_values(text):
        label = compact_text(number.strip(), 10)
        if label and label not in metrics:
            metrics[label] = number.strip()
        if len(metrics) >= 3:
            break
    return metrics


def _component_for_segment(segment: object | None) -> str:
    text = getattr(segment, "text", "") if segment else ""
    purpose = (getattr(segment, "purpose", "") or "").lower()
    if _segment_metrics(segment):
        return "data_card"
    if purpose in {"setup", "evidence", "main_info", "reveal"}:
        return "process_card"
    if any(token in text for token in ("不是", "而是", "反差", "vs", "VS", "对比")):
        return "compare_card"
    return "transition_card"


def _viewer_safe_kicker(segment: object | None) -> str:
    purpose = (getattr(segment, "purpose", "") or "").lower()
    return {
        "hook": "先看这个",
        "setup": "关键信号",
        "evidence": "证据来了",
        "main_info": "信息推进",
        "opinion": "我的判断",
        "counter": "反方观点",
        "utility": "怎么判断",
        "outro": "最后记住",
    }.get(purpose, "信息补充")


def _replace_with_segment_keyword_motion(shot: Shot, segment: object | None, reason: str = "") -> None:
    title = _transition_title_for_segment(segment, shot.caption_overlay or "换个角度看")
    shot.visual_engine = "image_motion"
    shot.visual_prompt = (
        f"{title}, AI news documentary visual bridge, product interface texture, "
        "subtle motion, no readable text, no title card, no caption card, no watermark"
    )
    shot.caption_overlay = ""
    shot.transition_in = "cut"
    shot.transition_out = "cut"


def _segment_hint_fields(segment: object | None) -> dict[str, str]:
    raw = str(getattr(segment, "visual_hint", "") or "")
    fields: dict[str, str] = {}
    for part in raw.split(";"):
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        key = key.strip()
        value = value.strip()
        if key:
            fields[key] = value
    return fields


def _maybe_float(value: object) -> float | None:
    if value in {None, ""}:
        return None
    try:
        return float(value)
    except Exception:
        return None


def _bound_visual_from_segment(segment: object | None) -> tuple[str, str] | None:
    fields = _segment_hint_fields(segment)
    kind = fields.get("kind", "")
    local_path = fields.get("local_path", "")
    source_url = fields.get("source_url", "")
    title = fields.get("title", "") or fields.get("query", "") or "原始来源"
    if kind == "animation_data":
        segment_text = getattr(segment, "text", "") if segment else ""
        metrics = _meaningful_metric_values(" ".join([segment_text, title]), limit=3)
        prompt = {
            "chart": "concept_motion",
            "title": compact_text(title, 24) or "关键数字",
            "middle": compact_text(segment_text or title, 30),
        }
        if metrics:
            prompt["metrics"] = {f"信号{i + 1}": metric for i, metric in enumerate(metrics)}
        return "animation", json.dumps(prompt, ensure_ascii=False)
    if kind == "web_screenshot" and (local_path or source_url):
        prompt = json.dumps(
            {
                "kind": "web_screenshot",
                "url": source_url,
                "local_path": local_path,
                "purpose": title,
                "title": title,
                "provider": "material_contract",
            },
            ensure_ascii=False,
        )
        return "screenshot", prompt
    if kind in {"semantic_clip", "video_clip", "open_video", "stock_video"} and local_path:
        start = fields.get("start_seconds") or fields.get("start")
        end = fields.get("end_seconds") or fields.get("end")
        audio_policy = fields.get("source_audio_policy") or fields.get("audio_policy") or None
        material_role = fields.get("material_role") or None
        action_unit_id = fields.get("action_unit_id") or None
        prompt = json.dumps(
            {
                "kind": kind,
                "local_path": local_path,
                "source_url": source_url,
                "title": title,
                "purpose": title,
                "provider": "material_contract",
                "start_seconds": _maybe_float(start),
                "end_seconds": _maybe_float(end),
                "clip_key": fields.get("clip_key") or None,
                "parent_key": fields.get("parent_key") or fields.get("material_id") or None,
                "source_scene_key": fields.get("source_scene_key") or None,
                "source_scene_index": fields.get("source_scene_index") or None,
                "scene_detector": fields.get("scene_detector") or None,
                "material_role": material_role,
                "source_audio_policy": audio_policy,
                "audio_policy": audio_policy,
                "action_unit_id": action_unit_id,
            },
            ensure_ascii=False,
        )
        return "broll", prompt
    return None


def _apply_segment_bound_visual_hints(storyboard: Storyboard, script: Script) -> dict:
    """Real material bound in the script wins over card-style filler shots."""
    segment_by_id = _segment_by_id(script)
    replaced = 0
    target_engines = {"html_anim", "image_motion", "code_video", "freeze_frame", "reaction"}
    for shot in storyboard.shots:
        segment = segment_by_id.get(shot.segment_id)
        purpose = (getattr(segment, "purpose", "") or "").lower()
        if purpose in {"opinion", "utility", "outro", "cta", "punchline"}:
            continue
        bound = _bound_visual_from_segment(segment)
        if not bound:
            continue
        engine, prompt = bound
        if shot.visual_engine == engine and prompt in (shot.visual_prompt or ""):
            continue
        if shot.visual_engine not in target_engines and not (
            shot.visual_engine == "screenshot" and "local_path" not in (shot.visual_prompt or "")
        ):
            continue
        shot.visual_engine = engine
        shot.visual_prompt = prompt
        shot.caption_overlay = ""
        shot.transition_in = "cut"
        shot.transition_out = "cut"
        replaced += 1
    return {"segment_bound_visual_replacements": replaced}


def _shot_prompt_relevance_text(shot: Shot) -> str:
    raw = shot.visual_prompt or ""
    if raw.strip().startswith("{"):
        try:
            data = json.loads(raw)
        except Exception:
            data = {}
        if isinstance(data, dict):
            return " ".join(
                str(data.get(key) or "")
                for key in (
                    "kind", "query", "title", "purpose", "source_url", "url",
                    "local_path", "candidate_title", "description", "opening_title",
                )
            )
    return " ".join(str(part or "") for part in [shot.visual_engine, raw, shot.caption_overlay])


def _is_factual_shot_misaligned(shot: Shot, segment: object | None) -> bool:
    if shot.visual_engine not in _SEGMENT_BOUND_VISUAL_ENGINES:
        return False
    query_text = " ".join(
        str(part or "")
        for part in [
            getattr(segment, "purpose", "") if segment else "",
            getattr(segment, "text", "") if segment else "",
            getattr(segment, "visual_hint", "") if segment else "",
        ]
    )
    query_concepts = _director_concepts(query_text)
    if not query_concepts:
        return False
    prompt_text = _shot_prompt_relevance_text(shot)
    prompt_concepts = _director_concepts(prompt_text)
    if not (query_concepts & prompt_concepts):
        return True
    pseudo = MaterialAsset(
        kind=shot.visual_engine,
        title=prompt_text,
        description=prompt_text,
        purpose=shot.caption_overlay or "",
        source_url=prompt_text,
        metadata={"index_text": prompt_text},
    )
    return _material_asset_relevance_score(pseudo, query_text) < 0.08


def _enforce_segment_visual_alignment(storyboard: Storyboard, script: Script) -> dict:
    """Keep factual material on the same semantic beat as the narration.

    Wrong-but-real screenshots are worse than a clean local motion bridge: the
    viewer hears one thing and sees another. This pass demotes mismatched
    factual shots to a segment-level keyword animation, leaving relevant source
    screenshots and semantic clips intact.
    """
    segment_by_id = _segment_by_id(script)
    fixed = 0
    for shot in storyboard.shots:
        segment = segment_by_id.get(shot.segment_id)
        if not _is_factual_shot_misaligned(shot, segment):
            continue
        bound = _bound_visual_from_segment(segment)
        if bound:
            engine, prompt = bound
            shot.visual_engine = engine
            shot.visual_prompt = prompt
            shot.caption_overlay = ""
            shot.transition_in = "cut"
            shot.transition_out = "cut"
        else:
            _replace_with_segment_keyword_motion(shot, segment)
        fixed += 1
    return {"misaligned_factual_shots_replaced": fixed}


def _trim_redundant_animation_body(storyboard: Storyboard, script: Script) -> dict:
    """Do not let local motion cards become a second subtitle track."""
    segment_by_id = _segment_by_id(script)
    trimmed = 0
    for shot in storyboard.shots:
        if shot.visual_engine != "html_anim":
            continue
        spec = parse_visual_spec(shot.visual_prompt)
        if not spec or not spec.body:
            continue
        segment = segment_by_id.get(shot.segment_id)
        segment_text = getattr(segment, "text", "") if segment else ""
        body_key = _compact_screen_text(spec.body)
        title_key = _compact_screen_text(spec.title)
        segment_key = _compact_screen_text(segment_text)
        duplicates_title = bool(body_key and body_key == title_key)
        echoes_script = bool(body_key and len(body_key) >= 4 and body_key in segment_key)
        if not duplicates_title and not echoes_script and len(spec.body) < 36 and spec.body not in segment_text:
            continue
        shot.visual_prompt = dump_visual_spec(
            spec.component,
            kicker=spec.kicker,
            title=spec.title,
            subtitle=spec.subtitle,
            body="",
            source_name=spec.source_name,
            source_url=spec.source_url,
            metrics=spec.metrics,
            items=spec.items or _segment_key_phrases(segment),
            accent=spec.accent,
        )
        trimmed += 1
    return {"redundant_animation_bodies_trimmed": trimmed}


_WEAK_CARD_COMPONENTS = {
    "source_card",
    "compare_card",
    "data_card",
    "quote_card",
    "transition_card",
    "process_card",
    "takeaway_card",
    "reaction_card",
    "timeline_card",
    "material_gap_card",
}
_GENERIC_CARD_WORDS = {
    "信息补充",
    "行动建议",
    "最后记住",
    "怎么判断",
    "证据来了",
    "关键信号",
    "关键背景",
    "关键信息",
    "信息推进",
    "我的判断",
    "逻辑推进",
    "资料补充",
    "这一句的重点",
    "真实来源",
    "换个角度看",
    "反方观点",
}
_FACTUAL_REPLACEMENT_ENGINES = {"screenshot", "broll", "clip_search", "screen_capture"}


def _is_weak_card_token(value: object) -> bool:
    text = sanitize_public_text(value).strip(" ，。！？!?:：;；、")
    if not text:
        return True
    if text in _GENERIC_CARD_WORDS:
        return True
    if _CALENDAR_NUMBER_RE.fullmatch(text):
        return True
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        return True
    return False


def _meaningful_card_items(items: list[object]) -> list[str]:
    out: list[str] = []
    for item in items or []:
        text = sanitize_public_text(item).strip(" ，。！？!?:：;；、")
        if not text or _is_weak_card_token(text):
            continue
        key = _compact_screen_text(text)
        if not key or any(_compact_screen_text(prev) == key for prev in out):
            continue
        out.append(text)
    return out


def _compact_screen_text(value: object) -> str:
    text = sanitize_public_text(value)
    text = re.sub(r"[\s，。！？!?:：;；、,.\"'“”‘’（）()《》【】\[\]\-_/]+", "", text)
    return text.lower()


def _is_script_echo_html_anim_card(spec, segment: object | None, *, items_are_weak: bool) -> bool:
    """Detect text-only cards that merely repeat the narration/subtitle text."""
    if spec.component not in {
        "compare_card",
        "data_card",
        "transition_card",
        "process_card",
        "takeaway_card",
        "material_gap_card",
    }:
        return False

    kicker = sanitize_public_text(spec.kicker).strip()
    generic_kicker = not kicker or _is_weak_card_token(kicker)
    if not generic_kicker:
        return False

    visible_fields = [
        _compact_screen_text(spec.title),
        _compact_screen_text(spec.subtitle),
        _compact_screen_text(spec.body),
    ]
    visible = [field for field in visible_fields if field]
    if not visible:
        return True

    segment_text = _compact_screen_text(getattr(segment, "text", "") if segment else "")
    short_text_card = max((len(field) for field in visible), default=0) <= 18
    duplicates_itself = len(set(visible)) < len(visible)
    echoes_segment = bool(segment_text and any(len(field) >= 4 and field in segment_text for field in visible))
    generic_title = all(_is_weak_card_token(field) for field in [spec.title, spec.subtitle, spec.body] if str(field or "").strip())
    generic_items = items_are_weak or all(len(_compact_screen_text(item)) <= 8 for item in (spec.items or []))
    lonely_short_title = len(visible) == 1 and short_text_card and generic_items
    return short_text_card and (duplicates_itself or echoes_segment or generic_title or lonely_short_title)


def _spec_visible_text(spec) -> str:
    metric_text = " ".join(f"{k} {v}" for k, v in (spec.metrics or {}).items())
    item_text = " ".join(str(item or "") for item in (spec.items or []))
    return " ".join(
        str(part or "")
        for part in [spec.kicker, spec.title, spec.subtitle, spec.body, metric_text, item_text]
    )


def _spec_has_meaningful_metrics(spec, segment: object | None) -> bool:
    metric_text = " ".join(
        str(part or "")
        for part in [
            getattr(segment, "text", "") if segment else "",
            spec.title,
            spec.subtitle,
            spec.body,
            " ".join(f"{k} {v}" for k, v in (spec.metrics or {}).items()),
        ]
    )
    return bool(_meaningful_metric_values(metric_text))


def _is_unsupported_text_metric_card(spec, segment: object | None, *, items_are_weak: bool) -> bool:
    """Reject number cards that are really subtitle echoes with no source.

    Those cards were the source of the large "信息补充"/"最后记住" boxes the user
    kept seeing. Real data visualizations should either have a source attached
    or be rendered by the animation engine, not by a text-heavy html card.
    """
    if spec.component != "data_card":
        return False
    if (spec.source_url or "").strip() or (spec.source_name or "").strip():
        return False

    segment_text = _compact_screen_text(getattr(segment, "text", "") if segment else "")
    title_key = _compact_screen_text(spec.title)
    body_key = _compact_screen_text(spec.body)
    kicker_is_generic = _is_weak_card_token(spec.kicker)
    title_echoes_script = bool(segment_text and title_key and title_key in segment_text)
    body_echoes_script = bool(segment_text and body_key and body_key in segment_text)
    metric_values = _meaningful_metric_values(_spec_visible_text(spec), limit=4)
    only_tiny_metric_labels = bool(metric_values) and all(len(_compact_screen_text(v)) <= 8 for v in metric_values)
    short_or_echo_card = max(len(title_key), len(body_key), 0) <= 26 or title_echoes_script or body_echoes_script
    return kicker_is_generic and short_or_echo_card and (items_are_weak or only_tiny_metric_labels)


def _metric_animation_prompt_from_spec(spec, segment: object | None) -> str:
    title = compact_text(spec.title or getattr(segment, "text", "") or "关键数字", 34)
    metrics = _meaningful_metric_values(_spec_visible_text(spec), limit=3)
    if len(metrics) >= 2:
        return json.dumps(
            {
                "chart": "compare",
                "title": title,
                "items": [{"label": value, "value": value} for value in metrics[:3]],
                "motif": "signal_spike",
            },
            ensure_ascii=False,
        )
    value = metrics[0] if metrics else compact_text(title, 8)
    return json.dumps(
        {
            "chart": "counter",
            "data": {"target": value},
            "unit": "",
            "title": title,
            "motif": "signal_spike",
        },
        ensure_ascii=False,
    )


def _is_weak_html_anim_card(shot: Shot, segment: object | None) -> bool:
    if shot.visual_engine != "html_anim":
        return False
    spec = parse_visual_spec(shot.visual_prompt)
    if not spec or spec.component not in _WEAK_CARD_COMPONENTS:
        return False
    # Standalone html/card animations are no longer allowed in production.
    # PIPI's animation layer should be transparent/source-bound; if this is a
    # full-frame card, replace it with factual material or a black hold.
    return True

    has_source = bool((spec.source_url or "").strip() or (spec.source_name or "").strip())
    has_metrics = _spec_has_meaningful_metrics(spec, None)
    items = list(spec.items or [])
    items_are_weak = not items or all(_is_weak_card_token(item) for item in items)
    body = sanitize_public_text(spec.body).strip()
    title = sanitize_public_text(spec.title).strip()
    purpose = (getattr(segment, "purpose", "") or "").lower()

    if spec.component == "data_card" and not has_metrics:
        return True
    if _is_unsupported_text_metric_card(spec, segment, items_are_weak=items_are_weak):
        return True
    if spec.component == "compare_card" and not has_source and not has_metrics:
        if len(_meaningful_card_items(items)) < 2:
            return True
    if spec.component == "compare_card" and not has_source and not has_metrics and items_are_weak:
        return True
    if title and _CALENDAR_NUMBER_RE.search(title) and not has_metrics and not has_source:
        return True
    if purpose in {"utility", "outro", "cta", "punchline"} and not has_source and not has_metrics:
        return True
    if not has_source and not has_metrics and _is_script_echo_html_anim_card(spec, segment, items_are_weak=items_are_weak):
        return True
    if not has_source and not has_metrics and items_are_weak and (not body or _is_weak_card_token(body)):
        return True
    return False


def _is_reusable_factual_shot(shot: Shot) -> bool:
    if shot.visual_engine not in _FACTUAL_REPLACEMENT_ENGINES:
        return False
    prompt = shot.visual_prompt or ""
    if not prompt.strip():
        return False
    if shot.visual_engine == "screenshot" and _is_generic_open_image_shot(shot):
        return False
    return True


def _nearest_factual_replacement(shots: list[Shot], index: int) -> Shot | None:
    for distance in range(1, len(shots)):
        for candidate_index in (index - distance, index + distance):
            if candidate_index < 0 or candidate_index >= len(shots):
                continue
            candidate = shots[candidate_index]
            if _is_reusable_factual_shot(candidate):
                return candidate
    return None


def _replace_shot_with_factual_visual(target: Shot, source: Shot) -> None:
    target.visual_engine = source.visual_engine
    target.visual_prompt = source.visual_prompt
    target.caption_overlay = ""
    target.transition_in = "cut"
    target.transition_out = "cut"
    target.asset_path = ""
    target.asset_status = "planned"


def _replace_weak_html_anim_cards(storyboard: Storyboard, script: Script) -> dict:
    """Remove generic card filler before render.

    A segment can still need visual time for the narration, so this pass does
    not draw text-only filler. It replaces weak cards with nearby real material;
    if no real material exists, it leaves a deliberate black hold.
    """
    segment_by_id = _segment_by_id(script)
    replaced = 0
    downgraded = 0
    shots = list(storyboard.shots or [])
    for index, shot in enumerate(shots):
        segment = segment_by_id.get(shot.segment_id)
        if not _is_weak_html_anim_card(shot, segment):
            continue
        replacement = _nearest_factual_replacement(shots, index)
        if replacement:
            _replace_shot_with_factual_visual(shot, replacement)
            replaced += 1
            continue
        shot.visual_engine = "blank"
        shot.visual_prompt = "weak_text_card_hidden_no_real_source"
        shot.caption_overlay = ""
        shot.transition_in = "cut"
        shot.transition_out = "cut"
        shot.asset_path = ""
        shot.asset_status = "planned"
        downgraded += 1
    return {
        "weak_html_anim_cards_replaced": replaced,
        "weak_html_anim_cards_downgraded": downgraded,
    }


_USEFUL_ANIMATION_CHARTS = {
    "bar",
    "bar_race",
    "rank",
    "counter",
    "fact_grid",
    "facts",
    "timeline",
    "process",
    "signal_stack",
    "compare",
    "vs",
}


def _animation_payload_is_useful(payload: dict) -> bool:
    chart = str(payload.get("chart") or "").strip().lower()
    if chart not in _USEFUL_ANIMATION_CHARTS:
        return False
    if chart in {"bar", "bar_race", "rank"}:
        data = payload.get("data")
        return isinstance(data, dict) and len([v for v in data.values() if str(v).strip()]) >= 2
    if chart == "counter":
        return bool(payload.get("target") or payload.get("value") or payload.get("data"))
    if chart in {"fact_grid", "facts"}:
        facts = payload.get("facts") or payload.get("data")
        return isinstance(facts, list) and len(facts) >= 2
    if chart in {"timeline", "process", "signal_stack"}:
        events = payload.get("events") or payload.get("data")
        return bool(events)
    if chart in {"compare", "vs"}:
        data = payload.get("data")
        return bool((isinstance(data, dict) and len(data) >= 2) or (payload.get("left") and payload.get("right")))
    return False


def _replace_unsupported_animation_fillers(
    storyboard: Storyboard,
    script: Script | None = None,
    config: dict | None = None,
    material_pack: MaterialPack | None = None,
    *,
    max_parent_reuse: int = 1,
) -> dict:
    """Turn vague concept animations into deliberate black holds.

    Unsupported charts like network/flow/decision_path look like fake diagrams
    when rendered by the generic animation fallback. If no concrete data payload
    exists, leave the narration breathing room instead of adding noise.
    """
    visual_generation_cfg = ((config or {}).get("visual_generation", {}) or {})
    local_animation_cfg = (visual_generation_cfg.get("local_animation", {}) or {})
    local_animation_enabled = bool(local_animation_cfg.get("enabled", True))
    videos = _ready_open_video_assets(material_pack)
    screenshots = _enrich_screenshot_assets(_ready_screenshot_assets(material_pack), material_pack)
    used_asset_ids: set[str] = set()
    used_clip_keys: set[str] = set()
    used_parent_counts: Counter[str] = Counter()
    used_screenshot_ids: set[str] = set()
    for existing in storyboard.shots or []:
        _mark_used_video_prompt(existing, used_asset_ids, used_clip_keys, used_parent_counts)
        _mark_used_screenshot_prompt(existing, used_screenshot_ids)
    replaced = 0
    disabled_replaced = 0
    real_replacements = 0
    for shot in storyboard.shots or []:
        if shot.visual_engine != "animation":
            continue
        try:
            payload = json.loads(shot.visual_prompt or "")
        except Exception:
            payload = {}
        if local_animation_enabled and isinstance(payload, dict) and _animation_payload_is_useful(payload):
            continue
        query = _shot_material_query(shot, script) if script else (shot.visual_prompt or shot.caption_overlay)
        asset = _pick_video_asset_for_shot(
            videos,
            shot.segment_id,
            used_asset_ids,
            used_clip_keys,
            used_parent_counts,
            query_text=query,
            allow_cross_segment=True,
            fallback_index=real_replacements,
            max_parent_reuse=max_parent_reuse,
        )
        if asset:
            shot.visual_engine = "broll"
            shot.visual_prompt = _open_video_prompt_from_asset(asset)
            shot.caption_overlay = ""
            shot.transition_in = "cut"
            shot.transition_out = "cut"
            shot.asset_path = ""
            shot.asset_status = "planned"
            used_asset_ids.add(asset.asset_id)
            used_clip_keys.add(_video_clip_key(asset))
            used_parent_counts[_video_parent_key(asset)] += 1
            real_replacements += 1
            replaced += 1
            if not local_animation_enabled:
                disabled_replaced += 1
            continue
        screenshot = _pick_screenshot_bridge_asset(screenshots, query, used_screenshot_ids)
        if screenshot:
            shot.visual_engine = "screenshot"
            shot.visual_prompt = _screenshot_prompt_from_asset(screenshot)
            shot.caption_overlay = ""
            shot.transition_in = "cut"
            shot.transition_out = "cut"
            shot.asset_path = ""
            shot.asset_status = "planned"
            _mark_screenshot_bridge_used(screenshot, used_screenshot_ids)
            real_replacements += 1
            replaced += 1
            if not local_animation_enabled:
                disabled_replaced += 1
            continue
        shot.visual_engine = "blank"
        shot.visual_prompt = (
            "local_animation_disabled_hold_black"
            if not local_animation_enabled
            else "no trustworthy material for this beat; hold black"
        )
        shot.caption_overlay = ""
        shot.transition_in = "cut"
        shot.transition_out = "cut"
        shot.asset_path = ""
        shot.asset_status = "planned"
        replaced += 1
        if not local_animation_enabled:
            disabled_replaced += 1
    return {
        "unsupported_animation_fillers_blank": replaced,
        "disabled_animation_fillers_blank": disabled_replaced,
        "disabled_animation_replaced_with_material": real_replacements,
    }


def _fill_blank_shots_with_material(
    storyboard: Storyboard,
    script: Script,
    material_pack: MaterialPack | None,
    *,
    max_parent_reuse: int = 1,
) -> dict:
    """Use verified material for black holds before accepting an empty shot."""
    videos = _ready_open_video_assets(material_pack)
    screenshots = _enrich_screenshot_assets(_ready_screenshot_assets(material_pack), material_pack)
    if not videos and not screenshots:
        return {"blank_shots_filled_with_material": 0}
    used_asset_ids: set[str] = set()
    used_clip_keys: set[str] = set()
    used_parent_counts: Counter[str] = Counter()
    used_screenshot_ids: set[str] = set()
    for existing in storyboard.shots or []:
        _mark_used_video_prompt(existing, used_asset_ids, used_clip_keys, used_parent_counts)
    filled = 0
    for shot in storyboard.shots or []:
        if shot.visual_engine != "blank":
            continue
        if float(shot.duration or 0) < 0.45:
            continue
        query = _shot_material_query(shot, script)
        asset = _pick_video_asset_for_shot(
            videos,
            shot.segment_id,
            used_asset_ids,
            used_clip_keys,
            used_parent_counts,
            query_text=query,
            allow_cross_segment=True,
            fallback_index=filled,
            max_parent_reuse=max_parent_reuse,
        )
        if asset:
            shot.visual_engine = "broll"
            shot.visual_prompt = _open_video_prompt_from_asset(asset)
            shot.caption_overlay = ""
            shot.transition_in = "cut"
            shot.transition_out = "cut"
            shot.asset_path = ""
            shot.asset_status = "planned"
            used_asset_ids.add(asset.asset_id)
            used_clip_keys.add(_video_clip_key(asset))
            used_parent_counts[_video_parent_key(asset)] += 1
            filled += 1
            continue
        screenshot = _pick_screenshot_bridge_asset(screenshots, query, used_screenshot_ids)
        if screenshot:
            shot.visual_engine = "screenshot"
            shot.visual_prompt = _screenshot_prompt_from_asset(screenshot)
            shot.caption_overlay = ""
            shot.transition_in = "cut"
            shot.transition_out = "cut"
            shot.asset_path = ""
            shot.asset_status = "planned"
            _mark_screenshot_bridge_used(screenshot, used_screenshot_ids)
            filled += 1
    return {"blank_shots_filled_with_material": filled}


def _has_internal_public_marker(text: object) -> bool:
    lowered = str(text or "").lower()
    return any(marker.lower() in lowered for marker in _INTERNAL_PUBLIC_MARKERS)


def _viewer_safe_director_text(text: object, *, limit: int = 80) -> str:
    value = sanitize_public_text(text)
    value = re.sub(_URL_RE, "", value)
    value = _INTERNAL_PREFIX_RE.sub("", value)
    value = re.sub(r"\b(?:material|candidate|query)\b\s*[:：=]?", "", value, flags=re.I)
    value = re.sub(r"\s+", " ", value).strip(" ，。！？!?:：;；、\"'“”‘’")
    if not value or _has_internal_public_marker(value):
        return ""
    if value.lower() in {"material", "candidate", "query", "source", "local", "path"}:
        return ""
    return compact_text(value, limit)


def _sanitize_visual_spec_prompt(shot: Shot, segment: object | None) -> bool:
    spec = parse_visual_spec(shot.visual_prompt)
    if not spec:
        return False

    title = _viewer_safe_director_text(spec.title, limit=24)
    body = _viewer_safe_director_text(spec.body, limit=72)
    subtitle = _viewer_safe_director_text(spec.subtitle, limit=32)
    source_name = _viewer_safe_director_text(spec.source_name, limit=18)
    kicker = _viewer_safe_director_text(spec.kicker, limit=8) or _viewer_safe_kicker(segment)

    if not title:
        title = _transition_title_for_segment(segment, "信息补充")

    items: list[object] = []
    for item in spec.items or []:
        safe_item = _viewer_safe_director_text(item, limit=12)
        if safe_item and safe_item not in items:
            items.append(safe_item)
        if len(items) >= 3:
            break

    metrics: dict[str, object] = {}
    for key, value in (spec.metrics or {}).items():
        safe_key = _viewer_safe_director_text(key, limit=10)
        if not safe_key:
            continue
        metrics[safe_key] = value
        if len(metrics) >= 3:
            break

    shot.visual_prompt = dump_visual_spec(
        spec.component,
        kicker=kicker,
        title=title,
        subtitle=subtitle,
        body=body,
        source_name=source_name,
        source_url=spec.source_url,
        metrics=metrics,
        items=items,
        accent=spec.accent,
    )
    return True


def _sanitize_json_visual_prompt(shot: Shot, segment: object | None) -> bool:
    raw = (shot.visual_prompt or "").strip()
    if not raw.startswith("{"):
        return False
    try:
        payload = json.loads(raw)
    except Exception:
        return False
    if not isinstance(payload, dict):
        return False

    changed = False
    for key in (
        "title",
        "purpose",
        "source_name",
        "candidate_title",
        "description",
        "query",
        "opening_title",
    ):
        if key not in payload:
            continue
        safe = _viewer_safe_director_text(payload.get(key), limit=24)
        if not safe and key in {"title", "purpose", "opening_title"}:
            safe = _transition_title_for_segment(segment, "原始来源")
        if payload.get(key) != safe:
            payload[key] = safe
            changed = True

    if changed:
        shot.visual_prompt = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return changed


def _sanitize_plain_visual_prompt(shot: Shot, segment: object | None) -> bool:
    raw = (shot.visual_prompt or "").strip()
    if not raw:
        return False
    if raw.startswith("{") and shot.visual_engine in {"screenshot", "broll", "clip_search", "screen_capture"}:
        # Structured factual prompts carry routing fields such as local_path and
        # source_url. They are not rendered as public text, so do not erase the
        # path that downstream renderers need to load real material.
        return False
    match = _URL_RE.search(raw)
    if shot.visual_engine == "screenshot" and match and _has_internal_public_marker(raw):
        shot.visual_prompt = match.group(0).rstrip("),.;，。")
        return True
    if _has_internal_public_marker(raw):
        if shot.visual_engine in {"html_anim", "image_motion", "code_video", "freeze_frame"}:
            _replace_with_segment_keyword_motion(shot, segment)
            return True
        shot.visual_prompt = _viewer_safe_director_text(raw, limit=80)
        return True
    return False


def _sanitize_storyboard_public_text(storyboard: Storyboard, script: Script) -> dict:
    """Final public-text scrub before rendering.

    Earlier passes are allowed to carry useful routing metadata. This pass is
    the boundary where metadata stops: no material ids, backfill notes, deleted
    markers, or segment purpose prefixes should be visible to viewers.
    """
    segment_by_id = _segment_by_id(script)
    captions_cleared = 0
    prompts_cleaned = 0
    factual_engines = {"screenshot", "broll", "clip_search", "screen_capture"}

    for shot in storyboard.shots:
        segment = segment_by_id.get(shot.segment_id)

        if shot.caption_overlay:
            safe_caption = _viewer_safe_director_text(shot.caption_overlay, limit=12)
            if shot.visual_engine in factual_engines or safe_caption != shot.caption_overlay:
                captions_cleared += int(bool(shot.caption_overlay))
                shot.caption_overlay = "" if shot.visual_engine in factual_engines else safe_caption

        if _sanitize_visual_spec_prompt(shot, segment):
            prompts_cleaned += 1
        elif _sanitize_json_visual_prompt(shot, segment):
            prompts_cleaned += 1
        elif _sanitize_plain_visual_prompt(shot, segment):
            prompts_cleaned += 1

    return {
        "public_captions_cleared": captions_cleared,
        "public_prompts_cleaned": prompts_cleaned,
    }


def _is_generic_open_image_shot(shot: Shot) -> bool:
    if shot.visual_engine != "screenshot":
        return False
    prompt = shot.visual_prompt or ""
    if prompt.strip().startswith("{"):
        return False
    markers = (
        "主题语义开放素材",
        "主来源相关开放素材",
        "live.staticflickr.com",
        "upload.wikimedia.org",
    )
    return any(marker in prompt for marker in markers)


def _transition_title_for_segment(segment: object | None, fallback: str) -> str:
    text = sanitize_public_text(getattr(segment, "text", "") if segment else "")
    text = re.sub(r"https?://\S+", "", text)
    purpose = (getattr(segment, "purpose", "") if segment else "").lower()
    lower = text.lower()
    if "闪烁" in text and "bug" in lower:
        return "闪烁 Bug 修复"
    if "轮播图" in text and "聊天机器人" in text:
        return "客户需求变了"
    if "anthropic" in lower and ("meta" in lower or "裁员" in text or "痛苦" in text):
        return "增长和承压同台"
    if "anthropic" in lower and ("10" in text or "十" in text):
        return "增长速度拉开"
    if "oncoagent" in lower or "医疗" in text:
        return "医疗AI在落地"
    if ("业务" in text or "赚钱" in text or "落地" in text) and "模型" in text:
        return "模型进入业务"
    if "最强模型" in text:
        return "不只看最强模型"
    clauses = [part.strip(" ，。！？!?:：") for part in re.split(r"[，。！？!?；;]", text) if part.strip()]
    for clause in clauses:
        if 5 <= len(clause) <= 16 and "：" not in clause and ":" not in clause:
            return compact_text(clause, 16)
    keywords = _segment_key_phrases(segment, limit=2)
    if keywords:
        joined = " / ".join(keywords[:2])
        if 4 <= len(joined) <= 18:
            return joined
    return {
        "opinion": "我的判断",
        "counter": "反方观点",
        "utility": "怎么判断",
        "outro": "最后记住",
        "setup": "关键信号",
        "evidence": "证据来了",
        "main_info": "关键信息",
    }.get(purpose, compact_text(fallback or "换个角度看", 16))


def _replace_generic_open_images_with_transition_bridges(
    storyboard: Storyboard,
    script: Script,
    *,
    max_bridges: int = 3,
) -> dict:
    """Turn some low-specificity open-image slots into fixed local motion bridges.

    Openverse/Flickr material is useful as background texture, but too many
    generic images make a news video feel random. Keep the first few real
    source-backed shots, then use a deterministic bridge template to carry the
    narrative rhythm without pretending the image is evidence.
    """
    if max_bridges <= 0:
        return {"transition_bridges": 0}
    generic = [shot for shot in storyboard.shots if _is_generic_open_image_shot(shot)]
    if len(generic) <= 3:
        return {"transition_bridges": 0, "generic_open_image_shots": len(generic)}

    segment_by_id = _segment_by_id(script)
    replaced = 0
    for idx, shot in enumerate(generic):
        if replaced >= max_bridges:
            break
        # Keep early evidence/source images, then thin out the repeated texture.
        if idx < 2 or idx % 2 == 0:
            continue
        segment = segment_by_id.get(shot.segment_id)
        purpose = (getattr(segment, "purpose", "") or "").lower()
        _replace_with_segment_keyword_motion(shot, segment)
        shot.transition_in = "smooth"
        shot.transition_out = "cut"
        replaced += 1

    return {
        "transition_bridges": replaced,
        "generic_open_image_shots": len(generic),
    }


def _hook_shot(storyboard: Storyboard, script: Script) -> Shot | None:
    segment_by_id = _segment_by_id(script)
    for shot in sorted(storyboard.shots, key=lambda item: item.order):
        segment = segment_by_id.get(shot.segment_id)
        if (getattr(segment, "purpose", "") or "").lower() == "hook":
            return shot
    return None


def _opening_asset_score(asset: MaterialAsset, query_text: str | None = None) -> tuple[int, int, float, float, str]:
    """Rank assets for the first frame: verified source first, generic media last."""
    title = f"{asset.title} {asset.purpose} {asset.source_url}".lower()
    topical = int(any(token in title for token in ("openai", "anthropic", "arxiv", "paper", "论文", "官方", "research")))
    source_page = int(str(asset.provider or "").startswith("source_page") or str(asset.provider or "").startswith("source:"))
    kind_rank = {
        "semantic_clip": 0,
        "video_clip": 1,
        "open_video": 2,
        "video_query": 3,
        "web_screenshot": 4,
        "open_image": 5,
    }.get(asset.kind, 9)
    ready_rank = 0 if asset.status == "ready" else 1
    relevance = _material_asset_relevance_score(asset, query_text) if query_text else 0.0
    quality = _video_quality_rank_bonus(asset)
    return (kind_rank, ready_rank - topical - source_page, -relevance, -quality, asset.asset_id)


def _opening_query_text(hook: Shot, script: Script) -> str:
    """Use the whole day's editorial center, not only the hook wording."""
    segment_by_id = _segment_by_id(script)
    hook_segment = segment_by_id.get(hook.segment_id)
    early_segments = sorted(script.segments, key=lambda segment: segment.order)[:3]
    parts = [
        script.title,
        script.hook,
        getattr(hook_segment, "text", ""),
        getattr(hook_segment, "visual_hint", ""),
        " ".join(getattr(segment, "text", "") for segment in early_segments),
    ]
    return " ".join(str(part or "") for part in parts)


def _apply_representative_opening(
    storyboard: Storyboard,
    script: Script,
    material_pack: MaterialPack | None,
) -> dict:
    """Use a real captured/verified asset for the hook instead of a generic title card."""
    if not material_pack:
        return {"representative_opening": False}
    hook = _hook_shot(storyboard, script)
    if not hook:
        return {"representative_opening": False}
    first_order = min((shot.order for shot in storyboard.shots), default=hook.order)

    def pin_hook_first() -> None:
        if hook.order > first_order:
            hook.order = first_order - 1
        hook.duration = max(float(hook.duration or 0), 3.0)

    hook_query = _opening_query_text(hook, script) or _segment_material_query(hook, script)

    def opening_relevant_assets(assets: list[MaterialAsset]) -> list[MaterialAsset]:
        if not hook_query:
            return sorted(assets, key=_opening_asset_score)
        scored = [
            (score + _video_quality_rank_bonus(asset), asset)
            for asset in assets
            if (score := _material_asset_relevance_score(asset, hook_query)) >= 0.05
        ]
        if scored:
            scored.sort(key=lambda row: (-row[0], _opening_asset_score(row[1], hook_query)))
            return [asset for _, asset in scored]
        if _director_concepts(hook_query):
            return []
        return sorted(assets, key=lambda asset: _opening_asset_score(asset, hook_query))

    video_assets = opening_relevant_assets(_ready_open_video_assets(material_pack))
    if video_assets:
        asset = video_assets[0]
        pin_hook_first()
        hook.visual_engine = "broll"
        hook.visual_prompt = _open_video_prompt_from_asset(asset, start_seconds=2.0)
        hook.caption_overlay = ""
        hook.transition_in = "cut"
        hook.transition_out = "cut"
        hook.scene_position = hook.scene_position or "establish"
        return {
            "representative_opening": True,
            "opening_kind": asset.kind,
            "opening_asset_id": asset.asset_id,
            "opening_title": asset.title,
        }

    visual_assets = opening_relevant_assets([
        asset
        for asset in _ready_screenshot_assets(material_pack)
        if asset.status in {"ready", "candidate"}
    ])
    if visual_assets:
        asset = visual_assets[0]
        pin_hook_first()
        hook.visual_engine = "screenshot"
        hook.visual_prompt = _screenshot_prompt_from_asset(asset)
        hook.caption_overlay = ""
        hook.transition_in = "cut"
        hook.transition_out = "cut"
        return {
            "representative_opening": True,
            "opening_kind": asset.kind,
            "opening_asset_id": asset.asset_id,
            "opening_title": asset.title,
        }

    query_assets = opening_relevant_assets(_ready_video_query_assets(material_pack))
    if query_assets:
        asset = query_assets[0]
        pin_hook_first()
        hook.visual_engine = "clip_search"
        hook.visual_prompt = _compact_video_query_prompt_from_asset(asset)
        hook.caption_overlay = ""
        hook.transition_in = "cut"
        hook.transition_out = "cut"
        hook.scene_position = hook.scene_position or "establish"
        return {
            "representative_opening": True,
            "opening_kind": asset.kind,
            "opening_asset_id": asset.asset_id,
            "opening_title": asset.title,
        }

    return {"representative_opening": False}


def _story_package_block(state: PipiState) -> str:
    package = state.story_package or {}
    if not package:
        return ""
    coverage = package.get("material_coverage") or {}
    scene_plan = package.get("scene_material_plan") or []
    needs = package.get("visual_needs") or []
    backfill = package.get("material_backfill_requests") or []
    placeholders = package.get("ai_video_placeholders") or []
    lines = [
        "\n## 🎬 短视频项目包（director 必须按这个调度画面）",
        f"核心观点: {package.get('core_conflict', '')}",
        f"观众收益: {package.get('viewer_promise', '')}",
        f"素材覆盖: total={coverage.get('total_needs', 0)} covered={coverage.get('covered', 0)} partial={coverage.get('partial', 0)} missing={coverage.get('missing', 0)} ratio={coverage.get('coverage_ratio', 0)}",
    ]
    if scene_plan:
        lines.append("\n### 分段素材计划（优先于自由发挥）")
        for plan in scene_plan[:12]:
            lines.append(
                "- "
                f"scene={plan.get('scene_id')} segment={plan.get('segment_id')} order={plan.get('order')} "
                f"role={plan.get('role')} primary={plan.get('primary_asset_kind')} "
                f"status={plan.get('coverage_status')} "
                f"search_terms={_as_list(plan.get('search_terms'))[:3]} "
                f"fallback={(plan.get('fallback_animation') or {}).get('component', '')}"
            )
    lines.append("\n### 每段视觉需求和素材覆盖")
    for need in needs[:12]:
        matched = need.get("matched_assets") or []
        top = matched[0] if matched else {}
        lines.append(
            "- "
            f"segment={need.get('segment_id')} order={need.get('order')} purpose={need.get('purpose')} "
            f"status={need.get('coverage_status')} preferred={_as_list(need.get('preferred_asset_kinds'))[:3]} "
            f"top={top.get('kind', '')}:{top.get('asset_id', '')} score={top.get('score', '')} "
            f"query={_trim(need.get('query', ''), 80)}"
        )
    if backfill:
        lines.append("\n### 仍未解决的缺素材请求（不能假装已有素材）")
        for req in backfill[:6]:
            lines.append(
                "- "
                f"segment={req.get('segment_id')} priority={req.get('priority')} "
                f"kinds={_as_list(req.get('preferred_asset_kinds'))[:3]} "
                f"queries={_as_list(req.get('search_queries'))[:2]}"
            )
    if placeholders:
        lines.append("\n### AI 视频补位预留（当前 disabled，不要调用，不要假装生成）")
        for item in placeholders[:4]:
            lines.append(
                "- "
                f"segment={item.get('segment_id')} enabled={item.get('enabled')} "
                f"prompt_seed={_trim(item.get('prompt_seed', ''), 80)}"
            )
    return "\n".join(lines) + "\n"


def _scene_plan_by_segment(state: PipiState | None) -> dict[str, dict]:
    package = getattr(state, "story_package", None) or {}
    plans = package.get("scene_material_plan") or []
    return {
        str(plan.get("segment_id")): plan
        for plan in plans
        if isinstance(plan, dict) and plan.get("segment_id")
    }


def _scene_plan_query_text(plan: dict | None) -> str:
    if not plan:
        return ""
    parts = [
        plan.get("semantic_query"),
        " ".join(str(q) for q in (plan.get("search_terms") or [])),
        " ".join(str((row or {}).get(key) or "") for row in (plan.get("source_targets") or []) if isinstance(row, dict) for key in ("title", "purpose", "url")),
    ]
    return " ".join(str(part or "") for part in parts)


def _compact_segments(script: Script) -> list[dict]:
    return [
        {
            "seg_id": s.seg_id,
            "order": s.order,
            "purpose": s.purpose,
            "text": _trim(s.text, 110),
            "speaker": s.speaker.value,
            "duration": round(float(s.estimated_duration or 0), 2),
            "visual_style_hint": s.visual_style,
            "visual_hint": _trim(s.visual_hint, 80),
        }
        for s in script.segments
    ]


def _compact_treatment_block(treatment: dict) -> str:
    if not treatment:
        return ""
    lines = ["\n## 🎨 视觉策划锚点"]
    if treatment.get("tone"):
        lines.append(f"调性: {_trim(treatment.get('tone'), 100)}")
    if treatment.get("color_palette"):
        palette = treatment.get("color_palette")
        if isinstance(palette, dict):
            palette = dict(list(palette.items())[:5])
        else:
            palette = _as_list(palette)[:5]
        lines.append(f"色调: {json.dumps(palette, ensure_ascii=False)}")
    scenes = treatment.get("scenes") or []
    if scenes:
        lines.append("场景锚点:")
        for sc in scenes[:4]:
            lines.append(
                "- "
                f"{sc.get('id')}: {_trim(sc.get('description'), 70)} | "
                f"prompt={_trim(sc.get('image_motion_prompt'), 90)} | "
                f"use={','.join(str(item) for item in _as_list(sc.get('use_cases'))[:4])}"
            )
    if treatment.get("rules"):
        lines.append("规则: " + "；".join(_trim(rule, 70) for rule in _as_list(treatment.get("rules"))[:4]))
    return "\n".join(lines) + "\n"


def _material_usage_settings(config: dict) -> tuple[str, int]:
    usage = ((config or {}).get("director", {}) or {}).get("material_usage", {}) or {}
    mode = str(usage.get("mode") or "balanced")
    try:
        parent_reuse = int(usage.get("max_parent_reuse", 1))
    except Exception:
        parent_reuse = 1
    return mode, max(1, parent_reuse)


def _max_video_query_shots_without_ready_videos(config: dict) -> int:
    usage = ((config or {}).get("director", {}) or {}).get("material_usage", {}) or {}
    try:
        value = int(usage.get("max_video_query_shots_without_ready_videos", 7))
    except Exception:
        value = 7
    return max(0, value)


def _max_screenshot_reuse_per_url(config: dict) -> int:
    usage = ((config or {}).get("director", {}) or {}).get("material_usage", {}) or {}
    try:
        value = int(usage.get("max_screenshot_reuse_per_url", 1))
    except Exception:
        value = 1
    return max(1, value)


def _target_video_ratio(config: dict) -> float:
    usage = ((config or {}).get("director", {}) or {}).get("material_usage", {}) or {}
    try:
        value = float(usage.get("target_video_ratio", 0.5))
    except Exception:
        value = 0.5
    return max(0.0, min(0.85, value))


def _min_screenshot_shots(config: dict) -> int:
    usage = ((config or {}).get("director", {}) or {}).get("material_usage", {}) or {}
    try:
        value = int(usage.get("min_screenshot_shots", 5))
    except Exception:
        value = 5
    return max(0, value)


def _max_single_shot_seconds(config: dict) -> float:
    usage = ((config or {}).get("director", {}) or {}).get("material_usage", {}) or {}
    try:
        value = float(usage.get("max_single_shot_seconds", 4.2))
    except Exception:
        value = 4.2
    return max(2.0, min(6.0, value))


def _max_screenshot_shot_seconds(config: dict) -> float:
    usage = ((config or {}).get("director", {}) or {}).get("material_usage", {}) or {}
    try:
        value = float(usage.get("max_screenshot_shot_seconds", 3.4))
    except Exception:
        value = 3.4
    return max(2.0, min(_max_single_shot_seconds(config), value))


def _ai_gen_policy(config: dict) -> dict:
    raw = (((config or {}).get("director", {}) or {}).get("ai_gen_policy", {}) or {})
    enabled = bool(raw.get("enabled", False))

    def set_value(key: str, default: list[str]) -> set[str]:
        value = raw.get(key, default)
        if isinstance(value, str):
            return {value}
        return {str(item) for item in (value or default)}

    try:
        max_shots = int(raw.get("max_shots_per_video", 0))
    except Exception:
        max_shots = 0
    return {
        "enabled": enabled,
        "provider": str(raw.get("provider") or "seedance"),
        "max_shots_per_video": max(0, max_shots),
        "purposes": set_value("purposes", ["hook", "opinion", "utility", "outro"]),
        "protected_purposes": set_value(
            "protected_purposes",
            ["setup", "evidence", "main_info", "reveal", "data"],
        ),
        "replace_engines": set_value("replace_engines", ["image_motion", "html_anim", "blank"]),
        "prompt_suffix": str(
            raw.get("prompt_suffix")
            or (
                "cinematic AI-generated visual bridge for an AI podcast, realistic editorial style, "
                "subtle motion, no readable text, no subtitles, no logos, no watermark"
            )
        ),
    }


def _ai_generated_video_prompt_block(config: dict) -> str:
    policy = _ai_gen_policy(config)
    if not policy["enabled"] or policy["max_shots_per_video"] <= 0:
        return "\n## AI 生成视频策略\n- 当前关闭：不要主动使用 ai_gen。\n"
    return (
        "\n## AI 生成视频策略\n"
        f"- provider: {policy['provider']}（通过 ai_gen 进入 quota_pool；当前环境会路由到 Seedance）\n"
        f"- 最多 {policy['max_shots_per_video']} 个镜头使用 ai_gen\n"
        f"- 可用段落 purpose: {', '.join(sorted(policy['purposes']))}\n"
        f"- 禁止替代真实证据的 purpose: {', '.join(sorted(policy['protected_purposes']))}\n"
        "- ai_gen 只用于开场气氛、观点/建议/收束、缺素材的概念桥接；不要伪装成截图、新闻现场或来源证据。\n"
    )


def _ai_gen_prompt_for_segment(shot: Shot, segment: object | None, suffix: str) -> str:
    parts = [
        getattr(segment, "visual_hint", "") if segment else "",
        getattr(segment, "text", "") if segment else "",
        shot.visual_prompt,
    ]
    base = sanitize_public_text(" ".join(str(part or "") for part in parts)).strip()
    base = re.sub(r"\s+", " ", base)
    if len(base) > 360:
        base = base[:360]
    return f"{base or 'AI podcast visual bridge'}, {suffix}"


def _apply_ai_generated_video_policy(storyboard: Storyboard, script: Script, config: dict) -> dict:
    policy = _ai_gen_policy(config)
    if not policy["enabled"] or policy["max_shots_per_video"] <= 0:
        return {"ai_gen_policy_enabled": bool(policy["enabled"]), "ai_gen_policy_converted": 0}

    segment_by_id = _segment_by_id(script)
    existing = sum(1 for shot in storyboard.shots if shot.visual_engine == "ai_gen")
    budget = max(0, policy["max_shots_per_video"] - existing)
    converted = 0
    for shot in sorted(storyboard.shots, key=lambda item: item.order):
        if converted >= budget:
            break
        if shot.visual_engine == "ai_gen":
            continue
        if shot.visual_engine not in policy["replace_engines"]:
            continue
        segment = segment_by_id.get(shot.segment_id)
        purpose = (getattr(segment, "purpose", "") or "").lower()
        if purpose not in policy["purposes"] or purpose in policy["protected_purposes"]:
            continue
        if _bound_visual_from_segment(segment):
            continue
        shot.visual_engine = "ai_gen"
        shot.visual_prompt = _ai_gen_prompt_for_segment(shot, segment, policy["prompt_suffix"])
        shot.caption_overlay = ""
        shot.transition_in = "cut"
        shot.transition_out = "cut"
        shot.asset_path = ""
        shot.asset_status = "planned"
        converted += 1

    return {
        "ai_gen_policy_enabled": True,
        "ai_gen_policy_provider": policy["provider"],
        "ai_gen_policy_budget": policy["max_shots_per_video"],
        "ai_gen_policy_existing": existing,
        "ai_gen_policy_converted": converted,
        "ai_gen_shots_after_policy": sum(1 for shot in storyboard.shots if shot.visual_engine == "ai_gen"),
    }


def _compact_materials_block(
    pack,
    material_pack: MaterialPack | None,
    safe_screenshot_targets: list[dict],
) -> str:
    lines: list[str] = []
    if safe_screenshot_targets:
        lines.append("\n## 可用截图/来源")
        for t in safe_screenshot_targets[:5]:
            lines.append(
                "- "
                f"url={t.get('url')} local={t.get('local_path') or ''} "
                f"purpose={_trim(t.get('purpose'), 70)}"
            )
    if pack and pack.animation_data:
        lines.append("\n## 可用数据动画")
        for a in pack.animation_data[:4]:
            lines.append("- " + _compact_json(a)[:400])
    if pack and pack.clip_search_queries:
        lines.append("\n## 可用公开视频查询")
        for q in pack.clip_search_queries[:5]:
            lines.append(f"- query={_trim(q.get('query'), 90)} purpose={_trim(q.get('purpose'), 60)}")

    if not material_pack or not material_pack.assets:
        return "\n".join(lines) + ("\n" if lines else "")

    eligible_assets = [
        asset
        for asset in material_pack.assets
        if asset.kind in {
            "article", "web_screenshot", "open_image", "open_video",
            "video_clip", "semantic_clip", "stock_video", "video_query",
        }
        and asset.status not in {"failed", "skipped"}
    ]
    semantic_assets = [asset for asset in eligible_assets if asset.kind == "semantic_clip"]
    if semantic_assets:
        lines.append("\n## 已匹配本地视频片段（优先 broll，visual_prompt 填 json）")
        for asset in semantic_assets[:6]:
            lines.append(
                "- "
                f"segment={asset.metadata.get('segment_id')} score={asset.metadata.get('match_score')} "
                f"json={_compact_video_prompt_from_asset(asset)}"
            )

    by_kind: dict[str, list[MaterialAsset]] = {}
    for asset in eligible_assets:
        by_kind.setdefault(asset.kind, []).append(asset)
    compact_assets: list[MaterialAsset] = []
    for kind, limit in [
        ("web_screenshot", 5),
        ("open_video", 4),
        ("open_image", 3),
        ("video_query", 8),
        ("article", 4),
    ]:
        compact_assets.extend(by_kind.get(kind, [])[:limit])
    if compact_assets:
        lines.append("\n## 素材摘要")
        for asset in compact_assets[:14]:
            lines.append(
                "- "
                f"{asset.kind}/{asset.status} provider={asset.provider} "
                f"title={_trim(asset.title, 60)} local={asset.local_path or ''} "
                f"url={_trim(asset.source_url, 100)} purpose={_trim(asset.purpose, 60)}"
            )
    return "\n".join(lines) + "\n"


def _dedupe_storyboard_video_clips(
    storyboard: Storyboard,
    material_pack: MaterialPack | None,
    *,
    max_parent_reuse: int = 1,
) -> dict:
    videos = _ready_open_video_assets(material_pack)
    screenshots = _enrich_screenshot_assets(_ready_screenshot_assets(material_pack), material_pack)
    screenshot_i = 0
    used_clip_keys: set[str] = set()
    used_scene_keys: set[str] = set()
    used_parent_counts: Counter[str] = Counter()
    used_asset_ids: set[str] = set()
    used_screenshot_keys: set[str] = set()
    replaced = 0
    demoted = 0
    for existing in storyboard.shots:
        if data := _screenshot_prompt_data(existing):
            key = _prompt_screenshot_key(data).lower()
            if key:
                used_screenshot_keys.add(key)

    def replace_with_screenshot_or_gap(shot: Shot, fallback_text: str) -> None:
        nonlocal screenshot_i
        if screenshots:
            for _ in screenshots:
                asset = screenshots[screenshot_i % len(screenshots)]
                screenshot_i += 1
                key = _screenshot_asset_key(asset)
                if (asset.asset_id and asset.asset_id in used_screenshot_keys) or (key and key in used_screenshot_keys):
                    continue
                shot.visual_engine = "screenshot"
                shot.visual_prompt = _screenshot_prompt_from_asset(asset)
                shot.caption_overlay = ""
                shot.transition_in = "cut"
                shot.transition_out = "cut"
                shot.asset_path = ""
                shot.asset_status = "planned"
                _mark_screenshot_bridge_used(asset, used_screenshot_keys)
                return
        _demote_to_material_gap_card(shot, fallback_text)

    for shot in storyboard.shots:
        data = _broll_prompt_data(shot)
        if not data:
            if shot.visual_engine != "broll":
                continue
            asset = _pick_video_asset_for_shot(
                videos,
                shot.segment_id,
                used_asset_ids,
                used_clip_keys,
                used_parent_counts,
                query_text=None,
                allow_cross_segment=True,
                fallback_index=replaced + demoted,
                max_parent_reuse=max_parent_reuse,
            )
            if asset:
                shot.visual_prompt = _open_video_prompt_from_asset(asset)
                shot.caption_overlay = ""
                used_asset_ids.add(asset.asset_id)
                used_clip_keys.add(_video_clip_key(asset))
                if scene_key := _video_scene_key(asset):
                    used_scene_keys.add(scene_key)
                used_parent_counts[_video_parent_key(asset)] += 1
                replaced += 1
                continue
            replace_with_screenshot_or_gap(shot, shot.caption_overlay or "缺少真实视频素材")
            demoted += 1
            continue
        key = _prompt_video_clip_key(data)
        scene_key = _prompt_video_scene_key(data)
        parent_key = _prompt_video_parent_key(data)
        scene_is_new = not scene_key or scene_key not in used_scene_keys
        if key and key not in used_clip_keys and scene_is_new and used_parent_counts[parent_key] < max_parent_reuse:
            used_clip_keys.add(key)
            if scene_key:
                used_scene_keys.add(scene_key)
            if parent_key:
                used_parent_counts[parent_key] += 1
            continue

        asset = _pick_video_asset_for_shot(
            videos,
            shot.segment_id,
            used_asset_ids,
            used_clip_keys,
            used_parent_counts,
            allow_cross_segment=False,
            fallback_index=replaced + demoted,
            max_parent_reuse=max_parent_reuse,
        )
        if asset:
            shot.visual_prompt = _open_video_prompt_from_asset(asset)
            used_asset_ids.add(asset.asset_id)
            used_clip_keys.add(_video_clip_key(asset))
            if scene_key := _video_scene_key(asset):
                used_scene_keys.add(scene_key)
            used_parent_counts[_video_parent_key(asset)] += 1
            replaced += 1
            continue

        replace_with_screenshot_or_gap(shot, shot.caption_overlay or "避免重复视频片段")
        demoted += 1

    return {
        "unique_video_clips_after_dedupe": len(used_clip_keys),
        "unique_video_parents_after_dedupe": len(used_parent_counts),
        "deduped_video_replacements": replaced,
        "deduped_video_demotions": demoted,
    }


def _semantic_clip_duration_from_prompt(shot: Shot) -> float | None:
    data = _broll_prompt_data(shot)
    if not data or data.get("kind") not in {"semantic_clip", "video_clip"}:
        return None
    try:
        start = float(data.get("start_seconds"))
        end = float(data.get("end_seconds"))
    except Exception:
        return None
    duration = end - start
    return duration if duration > 0.25 else None


def _split_overlong_semantic_broll(
    storyboard: Storyboard,
    script: Script,
    material_pack: MaterialPack | None = None,
    config: dict | None = None,
    *,
    max_parent_reuse: int = 1,
) -> dict:
    """Do not stretch a short semantic video slice over a long narration beat."""
    segment_by_id = _segment_by_id(script)
    videos = _ready_open_video_assets(material_pack)
    screenshots = _enrich_screenshot_assets(_ready_screenshot_assets(material_pack), material_pack)
    used_asset_ids: set[str] = set()
    used_clip_keys: set[str] = set()
    used_parent_counts: Counter[str] = Counter()
    used_screenshot_ids: set[str] = set()
    for existing in storyboard.shots:
        _mark_used_video_prompt(existing, used_asset_ids, used_clip_keys, used_parent_counts)
        _mark_used_screenshot_prompt(existing, used_screenshot_ids)
    cfg = config or {}
    director_cfg = (cfg.get("director", {}) if isinstance(cfg, dict) else {}) or {}
    fill_cfg = (director_cfg.get("semantic_broll_fill", {}) if isinstance(director_cfg, dict) else {}) or {}
    allow_animation_fill = bool(fill_cfg.get("allow_animation", False))
    out: list[Shot] = []
    split = 0
    video_fillers = 0
    screenshot_fillers = 0
    blank_fillers = 0
    animation_fillers = 0
    for shot in sorted(storyboard.shots, key=lambda item: item.order):
        clip_duration = _semantic_clip_duration_from_prompt(shot)
        if not clip_duration or shot.duration <= clip_duration + 0.35:
            out.append(shot)
            continue

        original_duration = shot.duration
        shot.duration = max(0.8, min(original_duration, clip_duration))
        out.append(shot)
        split += 1

        remaining = original_duration - shot.duration
        segment = segment_by_id.get(shot.segment_id)
        bound = _bound_visual_from_segment(segment)
        fill_idx = 1
        while remaining > 0.3:
            fill_duration = min(5.2, remaining)
            asset = _pick_video_asset_for_shot(
                videos,
                shot.segment_id,
                used_asset_ids,
                used_clip_keys,
                used_parent_counts,
                query_text=_segment_material_query(shot, script) or _shot_material_query(shot, script),
                allow_cross_segment=True,
                fallback_index=video_fillers,
                max_parent_reuse=max_parent_reuse,
            )
            if asset:
                bridge = _video_bridge_shot(source=shot, asset=asset, duration=fill_duration, index=fill_idx)
                used_asset_ids.add(asset.asset_id)
                used_clip_keys.add(_video_clip_key(asset))
                used_parent_counts[_video_parent_key(asset)] += 1
                video_fillers += 1
            elif screenshot := _pick_screenshot_bridge_asset(
                screenshots,
                _segment_material_query(shot, script) or _shot_material_query(shot, script),
                used_screenshot_ids,
            ):
                bridge = _screenshot_bridge_shot(source=shot, asset=screenshot, duration=fill_duration, index=fill_idx)
                _mark_screenshot_bridge_used(screenshot, used_screenshot_ids)
                screenshot_fillers += 1
            elif allow_animation_fill and bound and bound[0] == "animation":
                engine, prompt = bound
                bridge = Shot(
                    shot_id=f"{shot.shot_id}_clip_anim_fill_{fill_idx}",
                    segment_id=shot.segment_id,
                    order=shot.order,
                    duration=fill_duration,
                    visual_engine=engine,
                    visual_prompt=prompt,
                    caption_overlay="",
                    transition_in="cut",
                    transition_out=shot.transition_out or "cut",
                    scene_position=shot.scene_position or "insert",
                    asset_status="planned",
                )
                animation_fillers += 1
            else:
                bridge = Shot(
                    shot_id=f"{shot.shot_id}_clip_blank_fill_{fill_idx}",
                    segment_id=shot.segment_id,
                    order=shot.order,
                    duration=fill_duration,
                    visual_engine="blank",
                    visual_prompt="no_real_material_for_remaining_action_unit",
                    caption_overlay="",
                    transition_in="cut",
                    transition_out=shot.transition_out or "cut",
                    scene_position=shot.scene_position or "insert",
                    asset_status="planned",
                )
                blank_fillers += 1
            out.append(bridge)
            fill_idx += 1
            remaining -= fill_duration

    for order, item in enumerate(out, start=1):
        item.order = order
    storyboard.shots = out
    return {
        "overlong_semantic_broll_split": split,
        "overlong_semantic_broll_video_fillers": video_fillers,
        "overlong_semantic_broll_screenshot_fillers": screenshot_fillers,
        "overlong_semantic_broll_blank_fillers": blank_fillers,
        "overlong_semantic_broll_animation_fillers": animation_fillers,
    }


def _mark_used_video_prompt(
    shot: Shot,
    used_asset_ids: set[str],
    used_clip_keys: set[str],
    used_parent_counts: Counter[str],
) -> None:
    data = _broll_prompt_data(shot)
    if not data:
        return
    clip_key = _prompt_video_clip_key(data)
    parent_key = _prompt_video_parent_key(data)
    if clip_key:
        used_clip_keys.add(clip_key)
    if parent_key:
        used_parent_counts[parent_key] += 1


def _mark_used_screenshot_prompt(shot: Shot, used_screenshot_keys: set[str]) -> None:
    data = _screenshot_prompt_data(shot)
    if not data:
        return
    key = _prompt_screenshot_key(data).lower()
    if key:
        used_screenshot_keys.add(key)


def _video_bridge_shot(
    *,
    source: Shot,
    asset: MaterialAsset,
    duration: float,
    index: int,
) -> Shot:
    return Shot(
        shot_id=f"{source.shot_id}_video_bridge_{index}",
        segment_id=source.segment_id,
        order=source.order,
        duration=duration,
        visual_engine="broll",
        visual_prompt=_open_video_prompt_from_asset(asset),
        caption_overlay="",
        transition_in="cut",
        transition_out=source.transition_out or "cut",
        scene_position=source.scene_position or "insert",
        asset_status="planned",
    )


def _pick_screenshot_bridge_asset(
    screenshots: list[MaterialAsset],
    query_text: str | None,
    used_screenshot_keys: set[str],
) -> MaterialAsset | None:
    candidates: list[tuple[float, MaterialAsset]] = []
    for asset in screenshots:
        key = _screenshot_asset_key(asset)
        if asset.asset_id in used_screenshot_keys or (key and key in used_screenshot_keys):
            continue
        score = _material_asset_relevance_score(asset, query_text)
        if score >= 0.02:
            candidates.append((score, asset))
    candidates.sort(key=lambda row: row[0], reverse=True)
    if candidates:
        return candidates[0][1]
    for asset in screenshots:
        key = _screenshot_asset_key(asset)
        if asset.asset_id not in used_screenshot_keys and (not key or key not in used_screenshot_keys):
            return asset
    return None


def _screenshot_bridge_shot(
    *,
    source: Shot,
    asset: MaterialAsset,
    duration: float,
    index: int,
) -> Shot:
    return Shot(
        shot_id=f"{source.shot_id}_source_bridge_{index}",
        segment_id=source.segment_id,
        order=source.order,
        duration=duration,
        visual_engine="screenshot",
        visual_prompt=_screenshot_prompt_from_asset(asset),
        caption_overlay="",
        transition_in="cut",
        transition_out=source.transition_out or "cut",
        scene_position=source.scene_position or "insert",
        asset_status="planned",
    )


def _motion_bridge_shot(
    *,
    source: Shot,
    segment: object | None,
    duration: float,
    index: int,
) -> Shot:
    # If no real bridge footage is available, hold black instead of inventing a
    # synthetic card or generated image. This keeps the narration honest: no
    # visual evidence is better than a misleading filler.
    return Shot(
        shot_id=f"{source.shot_id}_blank_bridge_{index}",
        segment_id=source.segment_id,
        order=source.order,
        duration=duration,
        visual_engine="blank",
        visual_prompt="no_real_material_for_visual_bridge",
        caption_overlay="",
        transition_in="cut",
        transition_out=source.transition_out or "cut",
        scene_position=source.scene_position or "insert",
        asset_status="planned",
    )


def _split_overlong_visual_shots(
    storyboard: Storyboard,
    script: Script,
    material_pack: MaterialPack | None,
    config: dict,
    *,
    max_parent_reuse: int = 1,
) -> dict:
    """Break long screenshots/animations before render so one visual never drags.

    The renderer aligns shots to the voice segment. If a segment only has one
    screenshot or animation, that single visual can be stretched for 8-14 seconds.
    Split it and use ready video snippets as bridges when possible.
    """
    max_single = _max_single_shot_seconds(config)
    max_screenshot = _max_screenshot_shot_seconds(config)
    videos = _ready_open_video_assets(material_pack)
    screenshots = _enrich_screenshot_assets(_ready_screenshot_assets(material_pack), material_pack)
    segment_by_id = _segment_by_id(script)
    used_asset_ids: set[str] = set()
    used_clip_keys: set[str] = set()
    used_parent_counts: Counter[str] = Counter()
    used_screenshot_ids: set[str] = set()
    for shot in storyboard.shots:
        _mark_used_video_prompt(shot, used_asset_ids, used_clip_keys, used_parent_counts)
        _mark_used_screenshot_prompt(shot, used_screenshot_ids)

    split = 0
    video_bridges = 0
    screenshot_bridges = 0
    motion_bridges = 0
    out: list[Shot] = []
    for shot in sorted(storyboard.shots, key=lambda item: item.order):
        limit = max_screenshot if shot.visual_engine in {"screenshot", "screen_capture"} else max_single
        if shot.visual_engine in {"reaction", "freeze_frame"} or shot.duration <= limit + 0.05:
            out.append(shot)
            continue

        original_duration = float(shot.duration)
        shot.duration = min(original_duration, limit)
        out.append(shot)
        split += 1
        remaining = original_duration - shot.duration
        bridge_index = 1
        segment = segment_by_id.get(shot.segment_id)
        while remaining > 0.35:
            duration = min(max_single, remaining)
            asset = _pick_video_asset_for_shot(
                videos,
                shot.segment_id,
                used_asset_ids,
                used_clip_keys,
                used_parent_counts,
                query_text=_segment_material_query(shot, script) or _shot_material_query(shot, script),
                allow_cross_segment=True,
                fallback_index=video_bridges,
                max_parent_reuse=max_parent_reuse,
            )
            if asset:
                bridge = _video_bridge_shot(source=shot, asset=asset, duration=duration, index=bridge_index)
                used_asset_ids.add(asset.asset_id)
                used_clip_keys.add(_video_clip_key(asset))
                used_parent_counts[_video_parent_key(asset)] += 1
                video_bridges += 1
            elif screenshot := _pick_screenshot_bridge_asset(
                screenshots,
                _segment_material_query(shot, script) or _shot_material_query(shot, script),
                used_screenshot_ids,
            ):
                bridge = _screenshot_bridge_shot(source=shot, asset=screenshot, duration=duration, index=bridge_index)
                _mark_screenshot_bridge_used(screenshot, used_screenshot_ids)
                screenshot_bridges += 1
            else:
                bridge = _motion_bridge_shot(source=shot, segment=segment, duration=duration, index=bridge_index)
                motion_bridges += 1
            out.append(bridge)
            remaining -= duration
            bridge_index += 1

    for order, item in enumerate(out, start=1):
        item.order = order
    storyboard.shots = out
    return {
        "overlong_visual_shots_split": split,
        "overlong_visual_video_bridges": video_bridges,
        "overlong_visual_screenshot_bridges": screenshot_bridges,
        "overlong_visual_motion_bridges": motion_bridges,
    }


def _dedupe_storyboard_screenshots(
    storyboard: Storyboard,
    script: Script,
    material_pack: MaterialPack | None,
    *,
    max_reuse_per_url: int = 1,
    max_parent_reuse: int = 1,
) -> dict:
    """Thin repeated source screenshots after LLM/director generation.

    The director may receive several shots with the same YouTube/article page
    because the same source is relevant to multiple beats. A couple of repeats
    are acceptable; after that we swap to another verified screenshot or a
    ready video clip. This keeps the visual mainline varied without pretending
    a fallback card is real evidence.
    """
    if not material_pack:
        return {"deduped_screenshot_replacements": 0, "deduped_screenshot_demotions": 0}

    max_reuse_per_url = max(1, max_reuse_per_url)
    screenshots = _enrich_screenshot_assets(_ready_screenshot_assets(material_pack), material_pack)
    videos = _ready_open_video_assets(material_pack)
    used_screenshot_ids: set[str] = set()
    used_screenshot_keys: Counter[str] = Counter()
    used_video_ids: set[str] = set()
    used_clip_keys: set[str] = set()
    used_parent_counts: Counter[str] = Counter()
    replaced_with_screenshot = 0
    replaced_with_video = 0
    demoted = 0

    def screenshot_asset_key(asset: MaterialAsset) -> str:
        return (_asset_url(asset) or asset.local_path or asset.title or asset.asset_id).lower()

    def mark_asset_used(asset: MaterialAsset) -> None:
        used_screenshot_ids.add(asset.asset_id)
        key = screenshot_asset_key(asset)
        if key:
            used_screenshot_keys[key] += 1

    def query_for_shot(shot: Shot) -> str:
        return _shot_material_query(shot, script) or _segment_material_query(shot, script)

    def pick_replacement_screenshot(shot: Shot) -> MaterialAsset | None:
        query = query_for_shot(shot)
        candidates: list[tuple[float, MaterialAsset]] = []
        for asset in screenshots:
            key = screenshot_asset_key(asset)
            if asset.asset_id in used_screenshot_ids:
                continue
            if key and used_screenshot_keys[key] >= max_reuse_per_url:
                continue
            score = _material_asset_relevance_score(asset, query)
            if score >= 0.05:
                candidates.append((score, asset))
        candidates.sort(key=lambda row: row[0], reverse=True)
        if candidates:
            return candidates[0][1]
        if _hard_query_concepts(query):
            return None
        for asset in screenshots:
            key = screenshot_asset_key(asset)
            if asset.asset_id in used_screenshot_ids:
                continue
            if key and used_screenshot_keys[key] >= max_reuse_per_url:
                continue
            return asset
        return None

    for shot in storyboard.shots:
        data = _screenshot_prompt_data(shot)
        if not data:
            continue
        key = _prompt_screenshot_key(data).lower()
        if not key:
            continue
        if used_screenshot_keys[key] < max_reuse_per_url:
            used_screenshot_keys[key] += 1
            continue

        asset = pick_replacement_screenshot(shot)
        if asset:
            shot.visual_prompt = _screenshot_prompt_from_asset(asset)
            shot.caption_overlay = (asset.purpose or asset.title or shot.caption_overlay or "原始来源")[:14]
            shot.transition_in = "cut"
            shot.transition_out = "cut"
            mark_asset_used(asset)
            replaced_with_screenshot += 1
            continue

        video = _pick_video_asset_for_shot(
            videos,
            shot.segment_id,
            used_video_ids,
            used_clip_keys,
            used_parent_counts,
            query_text=query_for_shot(shot),
            allow_cross_segment=True,
            fallback_index=replaced_with_video,
            max_parent_reuse=max_parent_reuse,
        )
        if video:
            shot.visual_engine = "broll"
            shot.visual_prompt = _open_video_prompt_from_asset(video)
            shot.caption_overlay = (video.purpose or video.title or shot.caption_overlay or "现场素材")[:14]
            shot.transition_in = "cut"
            shot.transition_out = "cut"
            used_video_ids.add(video.asset_id)
            used_clip_keys.add(_video_clip_key(video))
            used_parent_counts[_video_parent_key(video)] += 1
            replaced_with_video += 1
            continue

        _demote_to_material_gap_card(shot, shot.caption_overlay or "换个角度看")
        demoted += 1

    return {
        "deduped_screenshot_replacements": replaced_with_screenshot + replaced_with_video,
        "deduped_screenshot_to_screenshot": replaced_with_screenshot,
        "deduped_screenshot_to_video": replaced_with_video,
        "deduped_screenshot_demotions": demoted,
        "unique_screenshot_sources_after_dedupe": len(used_screenshot_keys),
    }


def _boost_storyboard_video_ratio(
    storyboard: Storyboard,
    script: Script,
    material_pack: MaterialPack | None,
    *,
    target_video_ratio: float = 0.5,
    min_screenshot_shots: int = 5,
    max_parent_reuse: int = 1,
) -> dict:
    """Promote downloaded video clips from accent material to the main line.

    Earlier source-first passes intentionally protect local screenshots. That
    is useful for citation, but it can make the final video feel like a long
    scroll capture. This pass keeps a floor of source screenshots, then swaps
    some remaining visual slots to verified local video clips.
    """
    videos = _ready_open_video_assets(material_pack)
    if not videos or target_video_ratio <= 0:
        return {
            "video_ratio_target": target_video_ratio,
            "video_ratio_boosted": 0,
            "video_shots_after_boost": sum(1 for shot in storyboard.shots if shot.visual_engine == "broll"),
            "screenshot_shots_after_boost": sum(1 for shot in storyboard.shots if shot.visual_engine == "screenshot"),
        }

    segment_by_id = _segment_by_id(script)

    def eligible_for_ratio(shot: Shot) -> bool:
        segment = segment_by_id.get(shot.segment_id)
        purpose = (getattr(segment, "purpose", "") or "").lower()
        if purpose in {"hook", "data"}:
            return False
        if shot.visual_engine == "broll":
            return _broll_prompt_data(shot) is None
        if shot.visual_engine in {"animation", "freeze_frame", "reaction"}:
            return False
        return shot.visual_engine in {"screenshot", "image_motion", "code_video", "clip_search", "html_anim"}

    video_shots = [shot for shot in storyboard.shots if _broll_prompt_data(shot)]
    ratio_scope = [
        shot
        for shot in storyboard.shots
        if (getattr(segment_by_id.get(shot.segment_id), "purpose", "") or "").lower() not in {"data"}
        and shot.visual_engine not in {"animation", "freeze_frame", "reaction"}
    ]
    target_count = int(len(ratio_scope) * target_video_ratio + 0.999)
    needed = max(0, target_count - len(video_shots))
    if needed <= 0:
        return {
            "video_ratio_target": target_video_ratio,
            "video_ratio_boosted": 0,
            "video_shots_after_boost": len(video_shots),
            "screenshot_shots_after_boost": sum(1 for shot in storyboard.shots if shot.visual_engine == "screenshot"),
        }

    screenshot_count = sum(1 for shot in storyboard.shots if shot.visual_engine == "screenshot")
    replaceable_screenshot_budget = max(0, screenshot_count - min_screenshot_shots)
    non_screenshot_budget = sum(
        1
        for shot in storyboard.shots
        if eligible_for_ratio(shot) and shot.visual_engine != "screenshot"
    )
    needed = min(needed, replaceable_screenshot_budget + non_screenshot_budget)
    if needed <= 0:
        return {
            "video_ratio_target": target_video_ratio,
            "video_ratio_boosted": 0,
            "video_shots_after_boost": len(video_shots),
            "screenshot_shots_after_boost": screenshot_count,
        }

    used_asset_ids: set[str] = set()
    used_clip_keys: set[str] = set()
    used_parent_counts: Counter[str] = Counter()
    for shot in video_shots:
        data = _broll_prompt_data(shot)
        if not data:
            continue
        clip_key = _prompt_video_clip_key(data)
        parent_key = _prompt_video_parent_key(data)
        if clip_key:
            used_clip_keys.add(clip_key)
        if parent_key:
            used_parent_counts[parent_key] += 1

    candidates = [shot for shot in storyboard.shots if eligible_for_ratio(shot)]
    boosted = 0
    for target in _spread_targets(candidates, needed):
        if boosted >= needed:
            break
        asset = _pick_video_asset_for_shot(
            videos,
            target.segment_id,
            used_asset_ids,
            used_clip_keys,
            used_parent_counts,
            query_text=_shot_material_query(target, script),
            allow_cross_segment=True,
            fallback_index=boosted,
            max_parent_reuse=max_parent_reuse,
        )
        if not asset:
            continue
        target.visual_engine = "broll"
        target.visual_prompt = _open_video_prompt_from_asset(asset, start_seconds=3.0 + boosted * 4.5)
        target.caption_overlay = ""
        target.transition_in = "cut"
        target.transition_out = "cut"
        target.scene_position = target.scene_position or "insert"
        target.asset_path = ""
        target.asset_status = "planned"
        used_asset_ids.add(asset.asset_id)
        used_clip_keys.add(_video_clip_key(asset))
        used_parent_counts[_video_parent_key(asset)] += 1
        boosted += 1

    return {
        "video_ratio_target": target_video_ratio,
        "video_ratio_boosted": boosted,
        "video_shots_after_boost": sum(1 for shot in storyboard.shots if shot.visual_engine == "broll"),
        "screenshot_shots_after_boost": sum(1 for shot in storyboard.shots if shot.visual_engine == "screenshot"),
        "unique_video_parents_after_boost": len(used_parent_counts),
        "unique_video_clips_after_boost": len(used_clip_keys),
    }


def _fallback_shots_from_script(script: Script) -> list[Shot]:
    """Build a usable storyboard when the director LLM returns no shots."""
    shots: list[Shot] = []
    for seg in script.segments:
        purpose = (seg.purpose or "").lower()
        engine = seg.visual_style if seg.visual_style in _VALID_ENGINES else "image_motion"
        if purpose == "hook":
            engine = "image_motion"
        elif purpose in {"evidence", "setup", "main_info", "counter"} and engine == "image_motion":
            engine = "screenshot"
        elif purpose in {"opinion", "utility", "outro"} and engine == "image_motion":
            engine = "image_motion"
        prompt = seg.visual_hint or seg.text or purpose or "AI 新闻关键画面"
        if engine == "image_motion":
            prompt = (
                f"{prompt}, realistic vertical documentary visual, newsroom and product workflow context, "
                "stable camera, no text, no watermark"
            )
        shots.append(
            Shot(
                segment_id=seg.seg_id,
                order=seg.order,
                duration=max(1.5, seg.estimated_duration or 4.0),
                visual_engine=engine,
                visual_prompt=prompt,
                caption_overlay="" if engine == "image_motion" else (seg.visual_hint or purpose or "原始来源")[:12],
                transition_in="cut",
                transition_out="cut",
            )
        )
    return sorted(shots, key=lambda shot: shot.order)


def _inject_material_pack_assets(
    storyboard: Storyboard,
    script: Script,
    material_pack: MaterialPack | None,
    *,
    material_mode: str = "balanced",
    max_parent_reuse: int = 1,
    max_screenshot_reuse_per_url: int = 1,
    max_video_query_shots_without_ready_videos: int = 4,
    scene_plan_by_segment: dict[str, dict] | None = None,
) -> dict:
    """Deterministically route verified material_scout assets into the main timeline."""
    if not material_pack:
        return {"local_videos": 0, "filtered_failed_urls": 0, "local_screenshots": 0}

    failed_urls = _failed_material_urls(material_pack)
    failed_hosts = _failed_material_hosts(material_pack)
    ready_urls = _ready_material_urls(material_pack)
    screenshots = _enrich_screenshot_assets(_ready_screenshot_assets(material_pack), material_pack)
    videos = _ready_open_video_assets(material_pack)
    video_queries = _ready_video_query_assets(material_pack)
    screenshot_i = 0
    filtered = 0
    local_screenshots = 0
    image_motion_replaced = 0
    image_motion_demoted = 0
    generic_source_replaced = 0
    mismatched_video_queries_replaced = 0
    video_queries_replaced_with_source = 0
    hard_source_screenshots_applied = 0
    clip_queries_injected = 0
    segment_by_id = _segment_by_id(script)
    scene_plan_by_segment = scene_plan_by_segment or {}
    # Treat deterministic routing as the source of truth. LLM-proposed
    # placements can put a good source on the wrong segment; pre-reserving
    # those URLs prevents us from moving the source back to the evidence beat
    # that actually needs it.
    used_screenshot_counts: Counter[str] = Counter()
    max_screenshot_reuse_per_url = max(1, int(max_screenshot_reuse_per_url or 1))

    def screenshot_key(asset: MaterialAsset) -> str:
        return (_asset_url(asset) or asset.local_path or asset.asset_id).lower()

    def screenshot_available(asset: MaterialAsset) -> bool:
        key = screenshot_key(asset)
        return used_screenshot_counts[key] < max_screenshot_reuse_per_url

    def mark_screenshot_used(asset: MaterialAsset) -> None:
        used_screenshot_counts[screenshot_key(asset)] += 1

    def next_unused_screenshot() -> MaterialAsset | None:
        nonlocal screenshot_i
        if not screenshots:
            return None
        for offset in range(len(screenshots)):
            idx = (screenshot_i + offset) % len(screenshots)
            asset = screenshots[idx]
            if not screenshot_available(asset):
                continue
            screenshot_i = (idx + 1) % len(screenshots)
            mark_screenshot_used(asset)
            return asset
        return None

    def pick_relevant_screenshot(query_text: str | None) -> MaterialAsset | None:
        available = [asset for asset in screenshots if screenshot_available(asset)]
        if not available:
            return None
        if query_text:
            scored = [
                (score, asset)
                for asset in available
                if (score := _material_asset_relevance_score(asset, query_text)) >= 0.05
            ]
            scored.sort(key=lambda row: row[0], reverse=True)
            if scored:
                asset = scored[0][1]
                mark_screenshot_used(asset)
                return asset
            if _hard_query_concepts(query_text):
                return None
        return next_unused_screenshot()

    def material_query_for_shot(shot: Shot, *, include_shot_prompt: bool = False) -> str:
        plan_query = _scene_plan_query_text(scene_plan_by_segment.get(shot.segment_id))
        if plan_query:
            return plan_query
        if include_shot_prompt:
            return _shot_material_query(shot, script)
        return _segment_material_query(shot, script)

    def pick_screenshot_for_shot(shot: Shot) -> MaterialAsset | None:
        return pick_relevant_screenshot(material_query_for_shot(shot))

    def pick_video_query_for_shot(shot: Shot, used_queries: set[str]) -> MaterialAsset | None:
        query_text = material_query_for_shot(shot)
        scored: list[tuple[float, MaterialAsset]] = []
        fallback: MaterialAsset | None = None
        for candidate in video_queries:
            query = str((candidate.metadata or {}).get("query") or candidate.title or "")
            if query and query in used_queries:
                continue
            if fallback is None:
                fallback = candidate
            score = _material_asset_relevance_score(candidate, query_text)
            if score >= 0.05:
                scored.append((score, candidate))
        scored.sort(key=lambda row: row[0], reverse=True)
        if scored:
            return scored[0][1]
        if _hard_query_concepts(query_text):
            return None
        return fallback

    def inject_video_queries(max_count: int) -> int:
        if not video_queries or max_count <= 0:
            return 0
        eligible = _eligible_video_shots(
            storyboard,
            script,
            failed_urls=failed_urls,
            failed_hosts=failed_hosts,
            ready_urls=ready_urls,
        )
        if not eligible:
            eligible = [
                shot
                for shot in storyboard.shots
                if shot.visual_engine in {"screenshot", "image_motion", "html_anim", "code_video"}
                and not (shot.visual_engine == "screenshot" and "local_path" in (shot.visual_prompt or ""))
                and not (shot.visual_engine == "html_anim" and not _is_video_query_replaceable_html_anim(shot))
                and (getattr(segment_by_id.get(shot.segment_id), "purpose", "") or "").lower()
                not in {"data"}
            ]
        injected = 0
        used_queries: set[str] = {
            key
            for shot in storyboard.shots
            if (key := _video_query_key_from_prompt(shot.visual_prompt))
        }
        targets = _spread_targets(eligible, min(max_count, len(video_queries), len(eligible)))
        for shot in targets:
            segment = segment_by_id.get(shot.segment_id)
            purpose = (getattr(segment, "purpose", "") or "").lower()
            if purpose == "data" or shot.visual_engine == "animation":
                continue
            asset = pick_video_query_for_shot(shot, used_queries)
            if not asset:
                continue
            query = str((asset.metadata or {}).get("query") or asset.title or "")
            shot.visual_engine = "clip_search"
            shot.visual_prompt = _compact_video_query_prompt_from_asset(asset)
            shot.caption_overlay = ""
            shot.transition_in = "cut"
            shot.transition_out = "cut"
            used_queries.add(query)
            injected += 1
            if injected >= max_count:
                break
        return injected

    for shot in storyboard.shots:
        if not _contains_failed_material_reference(
            shot.visual_prompt,
            failed_urls=failed_urls,
            failed_hosts=failed_hosts,
            ready_urls=ready_urls,
        ):
            continue
        filtered += 1
        asset = pick_relevant_screenshot(material_query_for_shot(shot, include_shot_prompt=True))
        if asset:
            shot.visual_engine = "screenshot"
            shot.visual_prompt = _screenshot_prompt_from_asset(asset)
            shot.caption_overlay = (asset.purpose or asset.title or "原始来源")[:14]
            shot.transition_in = "cut"
            shot.transition_out = "cut"
            local_screenshots += int(asset.kind == "web_screenshot")
        else:
            _demote_to_material_gap_card(shot, shot.caption_overlay or "不可访问来源已移出主线")

    protected_without_material = {"hook"}
    for shot in storyboard.shots:
        if shot.visual_engine != "clip_search" or not _is_video_query_prompt(shot.visual_prompt):
            continue
        segment = segment_by_id.get(shot.segment_id)
        purpose = (getattr(segment, "purpose", "") or "").lower()
        if purpose in protected_without_material or purpose == "data":
            continue
        query_text = material_query_for_shot(shot)
        hard_concepts = _hard_query_concepts(query_text)
        if not hard_concepts:
            continue
        asset = pick_screenshot_for_shot(shot)
        if asset:
            shot.visual_engine = "screenshot"
            shot.visual_prompt = _screenshot_prompt_from_asset(asset)
            shot.caption_overlay = (asset.purpose or asset.title or shot.caption_overlay or "原始来源")[:14]
            shot.transition_in = "cut"
            shot.transition_out = "cut"
            local_screenshots += int(asset.kind == "web_screenshot")
            video_queries_replaced_with_source += 1
            continue
        prompt_text = _video_query_prompt_text(shot.visual_prompt)
        if hard_concepts & _director_concepts(prompt_text):
            continue
        used_queries = {
            key
            for other in storyboard.shots
            if other.shot_id != shot.shot_id
            if (key := _video_query_key_from_prompt(other.visual_prompt))
        }
        video_asset = pick_video_query_for_shot(shot, used_queries)
        if not video_asset:
            continue
        shot.visual_prompt = _compact_video_query_prompt_from_asset(video_asset)
        shot.caption_overlay = ""
        shot.transition_in = "cut"
        shot.transition_out = "cut"
        mismatched_video_queries_replaced += 1

    for shot in storyboard.shots:
        if shot.visual_engine != "clip_search":
            continue
        if _is_video_query_prompt(shot.visual_prompt):
            continue
        segment = segment_by_id.get(shot.segment_id)
        purpose = (getattr(segment, "purpose", "") or "").lower()
        if purpose in protected_without_material or purpose == "data":
            continue
        if not _hard_query_concepts(material_query_for_shot(shot)):
            continue
        asset = pick_screenshot_for_shot(shot)
        if not asset:
            continue
        shot.visual_engine = "screenshot"
        shot.visual_prompt = _screenshot_prompt_from_asset(asset)
        shot.caption_overlay = (asset.purpose or asset.title or shot.caption_overlay or "原始来源")[:14]
        shot.transition_in = "cut"
        shot.transition_out = "cut"
        local_screenshots += int(asset.kind == "web_screenshot")
        generic_source_replaced += 1

    for shot in storyboard.shots:
        if shot.visual_engine not in {"image_motion", "code_video", "screenshot"}:
            continue
        if shot.visual_engine == "screenshot" and "local_path" in (shot.visual_prompt or ""):
            continue
        segment = segment_by_id.get(shot.segment_id)
        purpose = (getattr(segment, "purpose", "") or "").lower()
        if purpose in protected_without_material or purpose == "data":
            continue
        if not _hard_query_concepts(material_query_for_shot(shot)):
            continue
        asset = pick_screenshot_for_shot(shot)
        if not asset:
            continue
        shot.visual_engine = "screenshot"
        shot.visual_prompt = _screenshot_prompt_from_asset(asset)
        shot.caption_overlay = (asset.purpose or asset.title or shot.caption_overlay or "原始来源")[:14]
        shot.transition_in = "cut"
        shot.transition_out = "cut"
        local_screenshots += int(asset.kind == "web_screenshot")
        image_motion_replaced += 1
        hard_source_screenshots_applied += 1

    if not videos:
        video_query_target = max(2, min(max_video_query_shots_without_ready_videos, len(video_queries)))
        clip_queries_injected += inject_video_queries(video_query_target)
        for shot in storyboard.shots:
            if shot.visual_engine != "image_motion":
                continue
            segment = segment_by_id.get(shot.segment_id)
            purpose = (getattr(segment, "purpose", "") or "").lower()
            if purpose in protected_without_material:
                continue
            asset = pick_screenshot_for_shot(shot)
            if asset:
                shot.visual_engine = "screenshot"
                shot.visual_prompt = _screenshot_prompt_from_asset(asset)
                shot.caption_overlay = (asset.purpose or asset.title or shot.caption_overlay or "原始来源")[:14]
                shot.transition_in = "cut"
                shot.transition_out = "cut"
                local_screenshots += int(asset.kind == "web_screenshot")
                image_motion_replaced += 1
                continue
            _demote_to_material_gap_card(
                shot,
                getattr(segment, "text", "") or shot.caption_overlay or "素材缺口，改用信息卡承接",
            )
            image_motion_demoted += 1
        return {
            "local_videos": 0,
            "filtered_failed_urls": filtered,
            "local_screenshots": local_screenshots,
            "clip_search_from_video_query": clip_queries_injected,
            "generic_clip_search_replaced_with_source": generic_source_replaced,
            "mismatched_video_queries_replaced": mismatched_video_queries_replaced,
            "video_queries_replaced_with_source": video_queries_replaced_with_source,
            "hard_source_screenshots_applied": hard_source_screenshots_applied,
            "image_motion_replaced_with_material": image_motion_replaced,
            "image_motion_demoted_to_card": image_motion_demoted,
            "remaining_image_motion": sum(1 for shot in storyboard.shots if shot.visual_engine == "image_motion"),
        }

    matched_segment_ids = {
        str(asset.metadata.get("segment_id"))
        for asset in videos
        if asset.kind == "semantic_clip" and asset.metadata.get("segment_id")
    }
    semantic_video_count = sum(1 for asset in videos if asset.kind == "semantic_clip")
    generic_video_count = sum(1 for asset in videos if asset.kind in {"video_clip", "open_video"})
    allow_generic_video = generic_video_count > 0
    eligible = _eligible_video_shots(
        storyboard,
        script,
        failed_urls=failed_urls,
        failed_hosts=failed_hosts,
        ready_urls=ready_urls,
    )
    unrestricted = material_mode == "unrestricted"
    if unrestricted:
        extra_eligible = [
            shot
            for shot in storyboard.shots
            if shot.visual_engine in {"image_motion", "clip_search", "code_video"}
        ]
        eligible_ids = {shot.shot_id for shot in eligible}
        eligible.extend(shot for shot in extra_eligible if shot.shot_id not in eligible_ids)
        max_video_shots = max(1, len(eligible))
    else:
        max_video_shots = max(3, min(6, len(storyboard.shots) // 3))
    desired_video_shots = max(
        len(matched_segment_ids),
        min(semantic_video_count + generic_video_count, max_video_shots),
    )
    min_video_shots = min(desired_video_shots, max_video_shots)
    clip_queries_injected += inject_video_queries(max(0, min(3, len(video_queries)) - min_video_shots))
    injected = 0
    used_shot_ids: set[str] = set()
    used_asset_ids: set[str] = set()
    used_clip_keys: set[str] = set()
    used_parent_counts: Counter[str] = Counter()
    max_parent_reuse = max(1, max_parent_reuse)
    for target in _spread_targets(eligible, min_video_shots):
        if injected >= min_video_shots:
            break
        if target.shot_id in used_shot_ids:
            continue
        asset = _pick_video_asset_for_shot(
            videos,
            target.segment_id,
            used_asset_ids,
            used_clip_keys,
            used_parent_counts,
            query_text=material_query_for_shot(target, include_shot_prompt=True),
            allow_cross_segment=allow_generic_video,
            max_parent_reuse=max_parent_reuse,
        )
        if not asset:
            continue
        target.visual_engine = "broll"
        target.visual_prompt = _open_video_prompt_from_asset(asset, start_seconds=2.0 + injected * 5.0)
        target.caption_overlay = (asset.purpose or asset.title or target.caption_overlay or "现场素材")[:14]
        target.transition_in = "cut"
        target.transition_out = "cut"
        target.scene_position = target.scene_position or "insert"
        used_shot_ids.add(target.shot_id)
        used_asset_ids.add(asset.asset_id)
        used_clip_keys.add(_video_clip_key(asset))
        used_parent_counts[_video_parent_key(asset)] += 1
        injected += 1

    max_screenshot_cards = max(3, min(5, len(storyboard.shots) // 4))
    screenshot_shots = [
        shot
        for shot in storyboard.shots
        if shot.visual_engine == "screenshot"
        and "local_path" not in (shot.visual_prompt or "")
    ]
    replaced_excess = 0
    for shot in screenshot_shots[max_screenshot_cards:]:
        if videos:
            asset = _pick_video_asset_for_shot(
                videos,
                shot.segment_id,
                used_asset_ids,
                used_clip_keys,
                used_parent_counts,
                query_text=material_query_for_shot(shot, include_shot_prompt=True),
                allow_cross_segment=True,
                fallback_index=replaced_excess,
                max_parent_reuse=max_parent_reuse,
            )
            if not asset:
                _demote_to_material_gap_card(shot, shot.caption_overlay or "减少来源卡重复")
                replaced_excess += 1
                continue
            shot.visual_engine = "broll"
            shot.visual_prompt = _open_video_prompt_from_asset(
                asset,
                start_seconds=4.0 + replaced_excess * 6.0,
            )
            shot.caption_overlay = (asset.purpose or asset.title or shot.caption_overlay or "现场素材")[:14]
            shot.transition_in = "cut"
            shot.transition_out = "cut"
            shot.scene_position = shot.scene_position or "insert"
            used_asset_ids.add(asset.asset_id)
            used_clip_keys.add(_video_clip_key(asset))
            used_parent_counts[_video_parent_key(asset)] += 1
            injected += 1
        else:
            _demote_to_material_gap_card(shot, shot.caption_overlay or "减少来源卡重复")
        replaced_excess += 1

    for shot in storyboard.shots:
        if shot.visual_engine != "image_motion":
            continue
        segment = segment_by_id.get(shot.segment_id)
        purpose = (getattr(segment, "purpose", "") or "").lower()
        if purpose in protected_without_material:
            continue
        asset = pick_screenshot_for_shot(shot)
        if asset:
            shot.visual_engine = "screenshot"
            shot.visual_prompt = _screenshot_prompt_from_asset(asset)
            shot.caption_overlay = (asset.purpose or asset.title or shot.caption_overlay or "原始来源")[:14]
            shot.transition_in = "cut"
            shot.transition_out = "cut"
            local_screenshots += int(asset.kind == "web_screenshot")
            image_motion_replaced += 1
            continue
        _demote_to_material_gap_card(
            shot,
            getattr(segment, "text", "") or shot.caption_overlay or "素材缺口，改用信息卡承接",
        )
        image_motion_demoted += 1

    return {
        "local_videos": injected,
        "semantic_clips": sum(1 for shot in storyboard.shots if '"kind": "semantic_clip"' in (shot.visual_prompt or "")),
        "unique_video_clips": len(used_clip_keys),
        "unique_video_parents": len(used_parent_counts),
        "filtered_failed_urls": filtered,
        "local_screenshots": local_screenshots,
        "clip_search_from_video_query": clip_queries_injected,
        "generic_clip_search_replaced_with_source": generic_source_replaced,
        "mismatched_video_queries_replaced": mismatched_video_queries_replaced,
        "video_queries_replaced_with_source": video_queries_replaced_with_source,
        "hard_source_screenshots_applied": hard_source_screenshots_applied,
        "replaced_excess_screenshots": replaced_excess,
        "image_motion_replaced_with_material": image_motion_replaced,
        "image_motion_demoted_to_card": image_motion_demoted,
        "remaining_image_motion": sum(1 for shot in storyboard.shots if shot.visual_engine == "image_motion"),
    }


def _apply_comfyui_concept_fill(
    storyboard: Storyboard,
    script: Script,
    config: dict,
) -> dict:
    """Optionally reserve a tiny number of generated concept slots.

    This is deliberately behind config. Pipi's main line is factual material:
    screenshots, local open_video, and data animation. ComfyUI is only a
    supplemental concept visual when a segment has no usable real material.
    """
    cfg = (((config or {}).get("visual_generation", {}) or {}).get("comfyui", {}) or {})
    if not cfg.get("enabled") or not cfg.get("use_for_missing_material", False):
        return {"comfyui_concept_slots": 0}

    max_count = max(0, int(cfg.get("max_shots_per_video", 1)))
    if max_count <= 0:
        return {"comfyui_concept_slots": 0}

    segment_by_id = _segment_by_id(script)
    converted = 0
    for shot in storyboard.shots:
        if converted >= max_count:
            break
        segment = segment_by_id.get(shot.segment_id)
        purpose = (getattr(segment, "purpose", "") or "").lower()
        if purpose in {"hook", "setup", "evidence", "main_info", "data"}:
            continue
        if shot.visual_engine not in {"image_motion", "html_anim"}:
            continue
        semantic = _segment_material_query(shot, script)
        shot.visual_engine = "comfy_image"
        shot.visual_prompt = (
            f"{semantic[:220]}, conceptual filler visual for commentary only, "
            "not a screenshot, no text, no watermark"
        )
        shot.caption_overlay = ""
        shot.transition_in = "cut"
        shot.transition_out = "cut"
        converted += 1

    return {"comfyui_concept_slots": converted}


def run(state: PipiState) -> PipiState:
    if not state.final_script:
        return state

    script = state.final_script
    sys_prompt = render_brand_block(state.brand) + "\n\n" + load_prompt("director/storyboard.md")

    seg_dump = _compact_segments(script)

    res = state.config.get("output", {}).get("default_resolution", {})
    target_res = res.get(state.target_aspect, [1080, 1920])

    # 视觉策划锚点（visual_treatment）
    treatment = state.brand.get("_visual_treatment") or {}
    treatment_block = _compact_treatment_block(treatment)

    # 给 director 一个具体素材库（从 research_pack + material_pack）。
    # 失败素材不进入 prompt，也不进入后续 deterministic guards。
    pack = state.research_pack
    material_pack = state.material_pack
    safe_screenshot_targets = _safe_material_screenshot_targets(
        list((pack.screenshot_targets if pack else []) or []),
        material_pack,
    )
    guard_pack = (
        pack.model_copy(update={"screenshot_targets": safe_screenshot_targets})
        if pack
        else None
    )
    materials_block = _compact_materials_block(pack, material_pack, safe_screenshot_targets)

    package_block = _story_package_block(state)
    ai_gen_policy_block = _ai_generated_video_prompt_block(state.config)
    material_gate = evaluate_material_gate(state)
    no_fallback_mode = bool(((state.config or {}).get("pipeline", {}) or {}).get("no_fallback_mode", False))
    if material_gate["enabled"] and not material_gate["ok"]:
        state.add_decision(
            agent="director",
            decision_type="material_gate",
            chosen=material_gate,
            rationale="director 前检查 ready 素材。video_query 只算查询候选，不算 ready 视频素材。",
            confidence=0.9,
        )
        if no_fallback_mode or material_gate.get("block_on_fail", False):
            state.add_error(
                agent="director",
                severity="error",
                message=(
                    "ready 素材不足，no_fallback_mode/material_gate 阻止直接出片: "
                    + ", ".join(material_gate.get("reasons") or [])
                ),
            )
            return state

    user_msg = f"""## 脚本
标题: {script.title}
模式: {state.dialogue_mode}
目标时长: {script.estimated_duration}s

## 段落
{json.dumps(seg_dump, ensure_ascii=False, indent=2)}
{treatment_block}
{materials_block}
{package_block}
{ai_gen_policy_block}

## 输出规格
分辨率: {target_res}
横竖屏: {state.target_aspect}

按 prompt 给出 storyboard JSON。**特别注意**：
- 同一个 scene_anchor_id 至少**连续覆盖 2-3 段**（不要每段切一次场景）
- image_motion / comfy_image 只是最后兜底；优先真实截图、本地 semantic_clip/video_clip；ai_gen 只按上方 AI 生成视频策略用于概念桥接
- comfy_image 只能用于明确缺真实素材的概念补画面，不能作为来源证据，不能伪装成真实截图/新闻现场
- 整片 scene_anchor 切换 ≤ 4 次
- 凡是段落讲数据 → 优先用真实截图/视频承载，再用透明 overlay 标注；不要生成独立数据卡
- 凡是段落讲演讲/演示 → 必须用 clip_search（用 treatment 的 protagonist 实体名）
- 凡是段落讲推文/论文/新闻 → 必须用 screenshot（从 materials 里挑）
- 如果 materials 里有 semantic_clip，优先按 segment_id 匹配使用 broll；不要随意换到不相关段落
- 如果素材包里有 ready/candidate 的 web_screenshot 或 open_image，优先把它们用于 evidence/reveal 段
- 如果素材包里有 ready 且 local 不为空的 semantic_clip/video_clip，必须把 1-2 个 setup/reveal/evidence 段做成 broll，visual_prompt 填该素材 JSON，保留 start_seconds/end_seconds/clip_key
- 如果 story_package 标记某段 coverage_status=missing，只能用黑场/真实素材补抓结果承接，不能编造来源截图、本地视频或数据卡
- material_backfill_requests 是内部补素材任务；当前 run 不要假装已经抓到了，也不要把“资料缺口 / 二次补抓 / 导演重排 / 转场补位”等内部流程词写进画面
- 如果需要 Seedance/AI 生成视频镜头，visual_engine 必须明确写 ai_gen；不要把 AI 生成内容写成 broll/screenshot/clip_search
- 如果素材包里只有 video_query，不要假装已经有本地视频，仍使用 clip_search 引擎
- failed/skipped 或不可访问来源不能作为视觉主线，不要生成它们的 source card
- code_video / freeze_frame / reaction 加起来 ≤ 3 个
- 不要生成 transition_card / process_card / material_gap_card / data_card / compare_card / quote_card / source_card 这类整屏卡片；结构化数字只允许作为真实素材上的短标注 overlay
- 画面里不要渲染与字幕相同的大段文案；code_video 只给数字、时间线、对比表这类结构化信息用
- hook/punchline 不要用整句文字定格卡，优先使用当天代表性截图、本地 open_video 或本地 HTML/Canvas 动效
"""

    sb_data, _ = call_llm_json(
        prompt=user_msg, system=sys_prompt,
        state=state, agent="director", tier="primary",
        max_tokens=8192, temperature=0.5,
    )

    shots: list[Shot] = []
    for sh in sb_data.get("shots", []):
        # 校正 visual_engine
        if sh.get("visual_engine") not in _VALID_ENGINES:
            sh["visual_engine"] = "image_motion"
        # caption_overlay 长度限制
        cap = (sh.get("caption_overlay") or "").strip()
        if len(cap) > 14:
            sh["caption_overlay"] = cap[:12]
        keep = {k: v for k, v in sh.items() if k in Shot.model_fields}
        try:
            shots.append(Shot(**keep))
        except Exception as e:
            state.add_error(agent="director", severity="warning",
                            message=f"shot 解析失败 (skip): {e}")
            continue
    used_director_fallback = False
    if not shots:
        if no_fallback_mode:
            state.add_error(
                agent="director",
                severity="error",
                message="director 没有生成有效分镜，no_fallback_mode 阻止使用保底分镜。",
            )
            return state
        shots = _fallback_shots_from_script(script)
        used_director_fallback = True

    sb = Storyboard(
        script_id=script.script_id,
        aspect=sb_data.get("aspect", state.target_aspect),
        resolution=tuple(sb_data.get("resolution", target_res)),
        fps=int(sb_data.get("fps", 30)),
        shots=shots,
    )
    sb = enforce_storyboard_guards(
        sb,
        script,
        guard_pack,
        tuple(target_res),
    )
    material_injection = _apply_representative_opening(sb, script, material_pack)
    material_mode, max_parent_reuse = _material_usage_settings(state.config)
    material_injection.update(
        _inject_material_pack_assets(
            sb,
            script,
            material_pack,
            material_mode=material_mode,
            max_parent_reuse=max_parent_reuse,
            max_screenshot_reuse_per_url=_max_screenshot_reuse_per_url(state.config),
            max_video_query_shots_without_ready_videos=_max_video_query_shots_without_ready_videos(state.config),
            scene_plan_by_segment=_scene_plan_by_segment(state),
        )
    )
    material_injection.update(
        _dedupe_storyboard_video_clips(sb, material_pack, max_parent_reuse=max_parent_reuse)
    )
    material_injection.update(
        _dedupe_storyboard_screenshots(
            sb,
            script,
            material_pack,
            max_reuse_per_url=_max_screenshot_reuse_per_url(state.config),
            max_parent_reuse=max_parent_reuse,
        )
    )
    bridge_cfg = ((state.config or {}).get("director", {}) or {}).get("transition_bridges", {}) or {}
    material_injection.update(
        _replace_generic_open_images_with_transition_bridges(
            sb,
            script,
            max_bridges=int(bridge_cfg.get("max_per_video", 3)),
        )
    )
    material_injection.update(_apply_segment_bound_visual_hints(sb, script))
    material_injection.update(_enforce_segment_visual_alignment(sb, script))
    material_injection.update(_trim_redundant_animation_body(sb, script))
    material_injection.update(_apply_comfyui_concept_fill(sb, script, state.config))
    # Segment alignment and concept fill may introduce source screenshots after
    # the first thinning pass. Run the screenshot de-dupe again as the final
    # material pass so the rendered timeline honors the configured repeat cap.
    material_injection.update(
        _dedupe_storyboard_screenshots(
            sb,
            script,
            material_pack,
            max_reuse_per_url=_max_screenshot_reuse_per_url(state.config),
            max_parent_reuse=max_parent_reuse,
        )
    )
    material_injection.update(
        _boost_storyboard_video_ratio(
            sb,
            script,
            material_pack,
            target_video_ratio=_target_video_ratio(state.config),
            min_screenshot_shots=_min_screenshot_shots(state.config),
            max_parent_reuse=max_parent_reuse,
        )
    )
    material_injection.update(
        _dedupe_storyboard_video_clips(sb, material_pack, max_parent_reuse=max_parent_reuse)
    )
    material_injection.update(
        _split_overlong_semantic_broll(
            sb,
            script,
            material_pack,
            state.config,
            max_parent_reuse=max_parent_reuse,
        )
    )
    material_injection.update(
        _split_overlong_visual_shots(
            sb,
            script,
            material_pack,
            state.config,
            max_parent_reuse=max_parent_reuse,
        )
    )
    material_injection.update(_replace_weak_html_anim_cards(sb, script))
    if bool((((state.config or {}).get("director", {}) or {}).get("blank_unsupported_animation", True))):
        material_injection.update(
            _replace_unsupported_animation_fillers(
                sb,
                script,
                state.config,
                material_pack,
                max_parent_reuse=max_parent_reuse,
            )
        )
    material_injection.update(
        _fill_blank_shots_with_material(sb, script, material_pack, max_parent_reuse=max_parent_reuse)
    )
    material_injection.update(
        _dedupe_storyboard_video_clips(sb, material_pack, max_parent_reuse=max_parent_reuse)
    )
    material_injection.update(
        _dedupe_storyboard_screenshots(
            sb,
            script,
            material_pack,
            max_reuse_per_url=_max_screenshot_reuse_per_url(state.config),
            max_parent_reuse=max_parent_reuse,
        )
    )
    material_injection.update(_apply_ai_generated_video_policy(sb, script, state.config))
    material_injection.update(_sanitize_storyboard_public_text(sb, script))
    material_injection["material_mode"] = material_mode
    if used_director_fallback:
        material_injection["director_fallback_shots"] = len(shots)
    state.storyboard = sb
    state.add_decision(
        agent="director",
        decision_type="storyboard",
        chosen={
            "shots": len(sb.shots),
            "duration": sum(sh.duration for sh in sb.shots),
            "resolution": list(sb.resolution),
            "engines": sorted({sh.visual_engine for sh in sb.shots}),
            "material_injection": material_injection,
            "material_gate": material_gate,
            "prompt_chars": len(user_msg),
        },
    )
    return state
