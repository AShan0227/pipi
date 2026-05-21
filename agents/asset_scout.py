"""Shadow brand/logo asset scout.

The first production-safe step is observability: detect brand entities, produce
copyright/trademark-aware asset candidates, and write a manifest without
changing the visual pipeline. Turning off ``shadow_mode`` only appends the safe
reference-label assets, never unclear scraped logos.
"""
from __future__ import annotations

import json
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
    return cfg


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

    manifest = _manifest(state, entities, assets, shadow_mode=shadow_mode)
    report_path: Path | None = None
    if bool(cfg.get("write_report", True)):
        report_path = _write_report(state, manifest)

    appended = 0
    if not shadow_mode and bool(cfg.get("append_safe_reference_assets", True)):
        appended = _append_reference_assets(state, assets)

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
