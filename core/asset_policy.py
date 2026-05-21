"""Copyright/trademark policy helpers for PIPI asset usage."""
from __future__ import annotations

from typing import Literal

from core.brand_asset import BrandAsset


UsageMode = Literal["preview", "publish"]

PUBLISH_SAFE_STATUSES = {
    "manual_approved",
    "generated_owned",
    "public_domain",
    "reference_label_only",
}

CONDITIONAL_OPEN_STATUSES = {
    "open_license",
    "api_with_terms",
    "official",
}

UNCLEAR_STATUSES = {
    "",
    "unknown",
    "unclear",
    "search_result",
    "third_party_scrape",
    "favicon_preview",
    "generated_unverified",
}

PROTECTED_LOGO_EFFECTS = {
    "glitch",
    "warp",
    "morph",
    "liquify",
    "stretch",
    "colorize",
    "recolor",
    "crop",
    "mask_cut",
    "distort",
    "pixel_sort",
}


def can_use_asset(asset: BrandAsset, mode: UsageMode = "preview") -> bool:
    """Return whether an asset may be used in the requested mode."""

    status = str(asset.license.license_status or "").strip().lower()
    scopes = {str(item).strip().lower() for item in asset.license.usage_scope}
    if mode not in scopes:
        return False
    if mode == "preview":
        return status not in UNCLEAR_STATUSES
    if status in PUBLISH_SAFE_STATUSES:
        return True
    if status in CONDITIONAL_OPEN_STATUSES:
        return bool(asset.license.commercial_allowed and asset.license.source_url)
    return False


def needs_manual_review(asset: BrandAsset) -> bool:
    status = str(asset.license.license_status or "").strip().lower()
    return bool(
        asset.metadata.get("needs_manual_review")
        or status in {"official", "api_with_terms"}
        or (status == "open_license" and not asset.license.commercial_allowed)
    )


def sanitize_logo_effects(asset: BrandAsset, effects: list[str]) -> list[str]:
    """Remove transformations that may violate brand-guideline constraints."""

    if asset.kind not in {"logo", "icon"}:
        return list(effects)
    if asset.license.transform_allowed:
        return list(effects)
    out: list[str] = []
    for effect in effects:
        normalized = str(effect or "").strip().lower()
        if normalized and normalized not in PROTECTED_LOGO_EFFECTS:
            out.append(effect)
    return out


def attribution_line(asset: BrandAsset) -> str:
    if asset.license.attribution:
        return asset.license.attribution
    name = asset.entity_name or asset.entity_slug
    source = asset.license.source_url
    license_name = asset.license.license_name
    parts = [part for part in [name, license_name, source] if part]
    return " | ".join(parts)


def publish_gate_report(assets: list[BrandAsset]) -> dict:
    blocked = [asset for asset in assets if not can_use_asset(asset, "publish")]
    review = [asset for asset in assets if needs_manual_review(asset)]
    return {
        "total": len(assets),
        "publish_allowed": len(assets) - len(blocked),
        "blocked": [
            {
                "asset_id": asset.asset_id,
                "entity": asset.entity_name or asset.entity_slug,
                "provider": asset.provider,
                "license_status": asset.license.license_status,
                "reason": "not allowed for publish without explicit license/trademark review",
            }
            for asset in blocked
        ],
        "needs_manual_review": [
            {
                "asset_id": asset.asset_id,
                "entity": asset.entity_name or asset.entity_slug,
                "provider": asset.provider,
                "license_status": asset.license.license_status,
            }
            for asset in review
        ],
    }
