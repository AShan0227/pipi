"""Shadow brand/logo asset scout.

The first production-safe step is observability: detect brand entities, produce
copyright/trademark-aware asset candidates, and write a manifest without
changing the visual pipeline. Turning off ``shadow_mode`` only appends the safe
reference-label assets, never unclear scraped logos.
"""
from __future__ import annotations

import hashlib
import html
import json
import re
from pathlib import Path
from typing import Any

from core.asset_policy import can_use_asset, publish_gate_report
from core.brand_asset import (
    BrandAsset,
    BrandEntity,
    detect_brand_entities,
    official_logo_candidate,
    reference_label_asset,
    simple_icons_candidate,
)
from core.state import MaterialAsset, MaterialPack, PipiState


def _config(state: PipiState) -> dict[str, Any]:
    cfg = dict(((state.config or {}).get("asset_scout", {}) or {}))
    cfg.setdefault("enabled", True)
    cfg.setdefault("shadow_mode", True)
    cfg.setdefault("write_report", True)
    cfg.setdefault("max_entities", 8)
    cfg.setdefault("providers", ["reference_label", "official", "simple_icons"])
    cfg.setdefault("append_safe_reference_assets", True)
    cfg.setdefault("manual_assets", [])
    return cfg


def _cache_root(state: PipiState) -> Path:
    return Path(state.config.get("cache_dir", "./data/cache") if isinstance(state.config, dict) else "./data/cache") / "brand_assets"


def _safe_slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9._-]+", "-", str(value or "").strip().lower())
    return re.sub(r"-{2,}", "-", slug).strip("-._") or "brand"


def _initials(name: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9\u4e00-\u9fff ]+", " ", str(name or "")).strip()
    if not clean:
        return "AI"
    words = [part for part in clean.split() if part]
    if len(words) >= 2 and all(re.match(r"^[A-Za-z]", part) for part in words[:2]):
        return "".join(part[0] for part in words[:2]).upper()
    if re.match(r"^[A-Za-z]", clean):
        return clean[:2].upper()
    return clean[:1]


def _accent_for_slug(slug: str) -> str:
    palette = ["#2F5BFF", "#0EA5E9", "#14B8A6", "#7C3AED", "#EAB308", "#F97316"]
    digest = hashlib.sha1(slug.encode("utf-8")).hexdigest()
    return palette[int(digest[:2], 16) % len(palette)]


def _write_reference_label_svg(state: PipiState, asset: BrandAsset) -> BrandAsset:
    """Create a publish-safe local SVG label for a brand entity."""

    slug = _safe_slug(asset.entity_slug or asset.entity_name)
    out_dir = _cache_root(state) / slug
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "reference_label.svg"
    name = asset.entity_name or asset.entity_slug or "AI"
    initials = _initials(name)
    accent = _accent_for_slug(slug)
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="512" height="512" viewBox="0 0 512 512">
  <rect width="512" height="512" rx="112" fill="#ffffff"/>
  <rect x="18" y="18" width="476" height="476" rx="96" fill="none" stroke="{accent}" stroke-width="18" opacity="0.18"/>
  <circle cx="256" cy="230" r="146" fill="{accent}" opacity="0.10"/>
  <text x="256" y="278" text-anchor="middle" font-family="Arial, Helvetica, sans-serif" font-size="148" font-weight="900" fill="{accent}">{html.escape(initials)}</text>
  <text x="256" y="406" text-anchor="middle" font-family="Arial, Helvetica, sans-serif" font-size="42" font-weight="800" fill="#111827">{html.escape(name[:18])}</text>
</svg>
"""
    out_path.write_text(svg, encoding="utf-8")
    return asset.model_copy(
        update={
            "local_path": str(out_path),
            "normalized_path": str(out_path),
            "mime_type": "image/svg+xml",
        }
    )


def _collect_text_blocks(state: PipiState) -> list[tuple[str, str]]:
    blocks: list[tuple[str, str]] = []
    if state.user_brief:
        blocks.append((state.user_brief, "brief"))
    if state.selected_topic:
        topic = state.selected_topic
        blocks.append((" ".join([topic.title, topic.angle, " ".join(topic.keywords)]), "topic"))
        for item in topic.source_items:
            text = " ".join([item.title, item.summary or "", item.url])
            blocks.append((text, item.url or "topic.source_item"))
    if state.research_pack:
        for fact in state.research_pack.facts:
            blocks.append((json.dumps(fact, ensure_ascii=False) if isinstance(fact, dict) else str(fact), "research.fact"))
        for number in state.research_pack.numbers:
            blocks.append((json.dumps(number, ensure_ascii=False), "research.number"))
        for target in state.research_pack.screenshot_targets:
            blocks.append((json.dumps(target, ensure_ascii=False), str(target.get("url") or "research.screenshot")))
    if state.final_script:
        blocks.append((state.final_script.title, "script.title"))
        for segment in state.final_script.segments:
            blocks.append((" ".join([segment.text, segment.visual_hint]), f"script.{segment.seg_id}"))
    if isinstance(state.story_package, dict):
        blocks.append((json.dumps(state.story_package, ensure_ascii=False, default=str)[:20000], "story_package"))
    return blocks


def _dedupe_entities(candidates: list[BrandEntity], max_entities: int) -> list[BrandEntity]:
    out: list[BrandEntity] = []
    by_slug: dict[str, BrandEntity] = {}
    for entity in candidates:
        slug = entity.slug
        current = by_slug.get(slug)
        if current is None or entity.confidence > current.confidence:
            by_slug[slug] = entity
    for entity in by_slug.values():
        out.append(entity)
    out.sort(key=lambda item: (-item.confidence, item.name.lower()))
    return out[:max_entities]


def _extract_entities(state: PipiState, max_entities: int) -> list[BrandEntity]:
    found: list[BrandEntity] = []
    for text, evidence_url in _collect_text_blocks(state):
        found.extend(detect_brand_entities(text, evidence_url=evidence_url, max_entities=max_entities))
    return _dedupe_entities(found, max_entities)


def _asset_candidates(entity: BrandEntity, providers: list[str]) -> list[BrandAsset]:
    assets: list[BrandAsset] = []
    if "reference_label" in providers or "label" in providers:
        assets.append(reference_label_asset(entity))
    if "official" in providers:
        assets.append(official_logo_candidate(entity))
    if "simple_icons" in providers or "simple-icons" in providers:
        assets.append(simple_icons_candidate(entity))
    return assets


def _manual_asset_candidates(state: PipiState, rows: list[Any]) -> list[BrandAsset]:
    out: list[BrandAsset] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or row.get("entity_name") or row.get("slug") or "").strip()
        slug = _safe_slug(str(row.get("slug") or name))
        local_path = str(row.get("path") or row.get("local_path") or "").strip()
        if not name or not local_path:
            continue
        path = Path(local_path).expanduser()
        if not path.is_absolute():
            path = Path.cwd() / path
        asset = BrandAsset(
            asset_id=str(row.get("asset_id") or f"brand_{slug}_{row.get('kind', 'logo')}_manual"),
            entity_slug=slug,
            entity_name=name,
            kind=str(row.get("kind") or "logo"),
            provider=str(row.get("provider") or "manual"),
            local_path=str(path),
            normalized_path=str(path),
            mime_type=str(row.get("mime_type") or ""),
            license={
                "license_status": str(row.get("license_status") or "manual_approved"),
                "license_name": str(row.get("license_name") or "Manual approved asset"),
                "license_url": str(row.get("license_url") or ""),
                "source_url": str(row.get("source_url") or ""),
                "guidelines_url": str(row.get("guidelines_url") or ""),
                "attribution": str(row.get("attribution") or name),
                "usage_scope": list(row.get("usage_scope") or ["preview", "publish"]),
                "commercial_allowed": bool(row.get("commercial_allowed", True)),
                "transform_allowed": bool(row.get("transform_allowed", False)),
                "requires_attribution": bool(row.get("requires_attribution", False)),
                "trademark_notice": str(row.get("trademark_notice") or "Manually approved for this PIPI workspace."),
            },
            metadata={"manual_asset": True, **(row.get("metadata") if isinstance(row.get("metadata"), dict) else {})},
        )
        if Path(asset.local_path).exists():
            out.append(asset)
        else:
            state.add_error(
                agent="asset_scout",
                severity="warning",
                message=f"manual brand asset missing on disk: {asset.local_path}",
            )
    return out


def _manifest(state: PipiState, entities: list[BrandEntity], assets: list[BrandAsset], *, shadow_mode: bool) -> dict[str, Any]:
    by_provider: dict[str, int] = {}
    by_license: dict[str, int] = {}
    for asset in assets:
        by_provider[asset.provider] = by_provider.get(asset.provider, 0) + 1
        status = asset.license.license_status
        by_license[status] = by_license.get(status, 0) + 1
    return {
        "schema": "pipi.brand_assets.v1",
        "run_id": state.run_id,
        "mode": "shadow" if shadow_mode else "active",
        "entities": [entity.model_dump(mode="json") for entity in entities],
        "assets": [asset.model_dump(mode="json") for asset in assets],
        "publish_gate": publish_gate_report(assets),
        "summary": {
            "entities": len(entities),
            "assets": len(assets),
            "by_provider": by_provider,
            "by_license_status": by_license,
            "publish_ready_assets": sum(1 for asset in assets if can_use_asset(asset, "publish")),
            "preview_ready_assets": sum(1 for asset in assets if can_use_asset(asset, "preview")),
        },
        "notes": [
            "Shadow mode does not download or inject trademark logo files.",
            "Official/Simple Icons candidates are preview-only until brand-guideline and trademark review passes.",
            "reference_label_only assets are neutral PIPI-generated labels and may be used for publish.",
        ],
    }


def _write_report(state: PipiState, manifest: dict[str, Any]) -> Path:
    data_dir = Path(state.config.get("data_dir", "./data") if isinstance(state.config, dict) else "./data")
    run_dir = state.to_run_dir(data_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    path = run_dir / "brand_asset_manifest.json"
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _append_reference_assets(state: PipiState, assets: list[BrandAsset]) -> int:
    safe_assets = [
        asset for asset in assets
        if asset.kind == "label" and can_use_asset(asset, "publish")
    ]
    if not safe_assets:
        return 0
    if state.material_pack is None:
        topic_id = state.selected_topic.topic_id if state.selected_topic else "unknown"
        state.material_pack = MaterialPack(topic_id=topic_id)
    existing = {asset.asset_id for asset in state.material_pack.assets}
    added = 0
    for asset in safe_assets:
        asset = _write_reference_label_svg(state, asset)
        if asset.asset_id in existing:
            continue
        state.material_pack.assets.append(
            MaterialAsset(
                asset_id=asset.asset_id,
                kind="brand_label",
                provider="asset_scout",
                source_url=asset.license.source_url,
                title=asset.entity_name or asset.entity_slug,
                description="Neutral generated text label for brand-aware motion layers.",
                purpose="brand_asset_reference",
                local_path=asset.normalized_path or asset.local_path,
                status="ready",
                license=asset.license.license_status,
                attribution=asset.license.attribution or asset.entity_name,
                mime_type=asset.mime_type,
                metadata={
                    "brand_asset": asset.model_dump(mode="json"),
                    "publish_safe": True,
                    "copyright_strategy": "reference_label_only",
                },
            )
        )
        added += 1
    return added


def _append_publish_safe_file_assets(state: PipiState, assets: list[BrandAsset]) -> int:
    safe_assets = [
        asset for asset in assets
        if asset.kind in {"logo", "icon"} and asset.local_path and can_use_asset(asset, "publish")
    ]
    if not safe_assets:
        return 0
    if state.material_pack is None:
        topic_id = state.selected_topic.topic_id if state.selected_topic else "unknown"
        state.material_pack = MaterialPack(topic_id=topic_id)
    existing = {asset.asset_id for asset in state.material_pack.assets}
    added = 0
    for asset in safe_assets:
        if asset.asset_id in existing:
            continue
        state.material_pack.assets.append(
            MaterialAsset(
                asset_id=asset.asset_id,
                kind=f"brand_{asset.kind}",
                provider=f"asset_scout:{asset.provider}",
                source_url=asset.license.source_url,
                title=asset.entity_name or asset.entity_slug,
                description="Publish-safe brand visual asset approved for MotionSpec asset layers.",
                purpose="brand_asset_visual",
                local_path=asset.normalized_path or asset.local_path,
                status="ready",
                license=asset.license.license_status,
                attribution=asset.license.attribution or asset.entity_name,
                mime_type=asset.mime_type,
                metadata={
                    "brand_asset": asset.model_dump(mode="json"),
                    "publish_safe": True,
                    "copyright_strategy": "manual_or_policy_approved",
                },
            )
        )
        added += 1
    return added


def run(state: PipiState) -> PipiState:
    cfg = _config(state)
    if not cfg.get("enabled", True):
        state.add_decision(
            agent="asset_scout",
            decision_type="asset_scout_skipped",
            chosen={"reason": "disabled"},
            confidence=0.8,
        )
        return state

    max_entities = max(1, int(cfg.get("max_entities", 8)))
    providers = [str(item).strip() for item in cfg.get("providers") or [] if str(item).strip()]
    shadow_mode = bool(cfg.get("shadow_mode", True))
    entities = _extract_entities(state, max_entities)
    assets: list[BrandAsset] = []
    for entity in entities:
        assets.extend(_asset_candidates(entity, providers))
    assets.extend(_manual_asset_candidates(state, list(cfg.get("manual_assets") or [])))

    if not shadow_mode and bool(cfg.get("append_safe_reference_assets", True)):
        assets = [
            _write_reference_label_svg(state, asset)
            if asset.kind == "label" and can_use_asset(asset, "publish")
            else asset
            for asset in assets
        ]

    manifest = _manifest(state, entities, assets, shadow_mode=shadow_mode)
    report_path: Path | None = None
    if bool(cfg.get("write_report", True)):
        report_path = _write_report(state, manifest)

    appended = 0
    if not shadow_mode and bool(cfg.get("append_safe_reference_assets", True)):
        appended = _append_reference_assets(state, assets)
        appended += _append_publish_safe_file_assets(state, assets)

    state.add_decision(
        agent="asset_scout",
        decision_type="brand_asset_shadow_manifest" if shadow_mode else "brand_asset_manifest",
        chosen={
            "entities": len(entities),
            "assets": len(assets),
            "shadow_mode": shadow_mode,
            "appended_material_assets": appended,
            "publish_ready_assets": manifest["summary"]["publish_ready_assets"],
            "blocked_for_publish": len(manifest["publish_gate"]["blocked"]),
            "report": str(report_path) if report_path else "",
        },
        rationale="识别品牌/产品实体并生成带授权状态的图标候选；默认 shadow 模式只记录合规 manifest，不抓取或注入不确定 logo。",
        confidence=0.78 if entities else 0.35,
    )
    return state
