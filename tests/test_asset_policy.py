from __future__ import annotations

from core.asset_policy import attribution_line, can_use_asset, publish_gate_report, sanitize_logo_effects
from core.brand_asset import AssetLicense, BrandAsset


def _asset(status: str, *, scopes: list[str] | None = None, commercial: bool = False, transform: bool = False) -> BrandAsset:
    return BrandAsset(
        asset_id="brand_openai_logo_test",
        entity_slug="openai",
        entity_name="OpenAI",
        kind="logo",
        provider="official",
        license=AssetLicense(
            license_status=status,
            license_name="Test License",
            source_url="https://openai.com",
            usage_scope=scopes or ["preview"],
            commercial_allowed=commercial,
            transform_allowed=transform,
            attribution="OpenAI | Test License",
        ),
    )


def test_asset_policy_blocks_unclear_and_preview_only_logo_for_publish():
    unclear = _asset("unknown", scopes=["preview", "publish"], commercial=True)
    official_preview = _asset("official", scopes=["preview"], commercial=False)

    assert not can_use_asset(unclear, "preview")
    assert not can_use_asset(unclear, "publish")
    assert can_use_asset(official_preview, "preview")
    assert not can_use_asset(official_preview, "publish")


def test_asset_policy_allows_reference_label_for_publish():
    label = BrandAsset(
        asset_id="brand_deepseek_label_test",
        entity_slug="deepseek",
        entity_name="DeepSeek",
        kind="label",
        provider="pipi",
        license=AssetLicense(
            license_status="reference_label_only",
            usage_scope=["preview", "publish"],
            commercial_allowed=True,
            transform_allowed=True,
        ),
    )

    assert can_use_asset(label, "publish")
    assert publish_gate_report([label])["blocked"] == []


def test_asset_policy_sanitizes_logo_distortion_effects():
    logo = _asset("official", scopes=["preview"])

    assert sanitize_logo_effects(logo, ["glow", "glitch", "shadow", "recolor"]) == ["glow", "shadow"]
    assert attribution_line(logo) == "OpenAI | Test License"
