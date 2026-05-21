"""Brand/entity asset models for copyright-aware editorial motion.

This module is deliberately conservative: it can identify brand-like entities
and describe candidate logo/icon assets, but it does not assume that a found
logo is automatically safe for publication. The policy gate lives in
``core.asset_policy``.
"""
from __future__ import annotations

import hashlib
import re
from typing import Any

from pydantic import BaseModel, Field


class BrandEntity(BaseModel):
    """A product/company/model/source entity that may need a visual asset."""

    name: str
    slug: str = ""
    aliases: list[str] = Field(default_factory=list)
    domain: str = ""
    kind: str = "brand"  # brand/model/tool/repo/paper/source
    confidence: float = 0.0
    evidence_url: str = ""
    source: str = "text"


class AssetLicense(BaseModel):
    """Usage metadata that must travel with every brand asset candidate."""

    license_status: str = "unknown"
    license_name: str = ""
    license_url: str = ""
    source_url: str = ""
    guidelines_url: str = ""
    attribution: str = ""
    usage_scope: list[str] = Field(default_factory=lambda: ["preview"])
    commercial_allowed: bool = False
    transform_allowed: bool = False
    requires_attribution: bool = False
    trademark_notice: str = ""
    notes: str = ""


class BrandAsset(BaseModel):
    """A logo/icon/label candidate with provenance and local-cache metadata."""

    asset_id: str
    entity_slug: str
    entity_name: str = ""
    kind: str = "logo"  # logo/icon/label/screenshot/lottie/texture/sfx/font
    provider: str = ""
    local_path: str = ""
    normalized_path: str = ""
    mime_type: str = ""
    license: AssetLicense = Field(default_factory=AssetLicense)
    metadata: dict[str, Any] = Field(default_factory=dict)


KNOWN_BRANDS: list[dict[str, Any]] = [
    {
        "name": "Claude Code",
        "aliases": ["ClaudeCode"],
        "domain": "anthropic.com",
        "kind": "tool",
    },
    {
        "name": "Anthropic",
        "aliases": ["Claude"],
        "domain": "anthropic.com",
        "kind": "brand",
    },
    {"name": "OpenAI", "aliases": ["ChatGPT", "GPT"], "domain": "openai.com", "kind": "brand"},
    {"name": "DeepSeek", "aliases": ["DeepSeek-TUI", "deepseek-ai"], "domain": "deepseek.com", "kind": "model"},
    {"name": "GitHub", "aliases": ["GitHub Copilot", "Copilot"], "domain": "github.com", "kind": "brand"},
    {"name": "Cursor", "aliases": [], "domain": "cursor.com", "kind": "tool"},
    {"name": "NVIDIA", "aliases": ["CUDA"], "domain": "nvidia.com", "kind": "brand"},
    {"name": "Google", "aliases": ["Gemini"], "domain": "google.com", "kind": "brand"},
    {"name": "Meta", "aliases": ["Llama"], "domain": "meta.com", "kind": "brand"},
    {"name": "Hugging Face", "aliases": ["HuggingFace"], "domain": "huggingface.co", "kind": "brand"},
    {"name": "Microsoft", "aliases": [], "domain": "microsoft.com", "kind": "brand"},
    {"name": "Mistral", "aliases": ["Mistral AI"], "domain": "mistral.ai", "kind": "brand"},
    {"name": "Qwen", "aliases": ["通义千问"], "domain": "qwenlm.github.io", "kind": "model"},
    {"name": "Kimi", "aliases": ["Moonshot"], "domain": "moonshot.cn", "kind": "tool"},
]


def slugify_brand(value: str) -> str:
    """Create a filesystem/API friendly slug while keeping non-ASCII stable."""

    text = re.sub(r"\s+", "-", str(value or "").strip().lower())
    text = re.sub(r"[^a-z0-9._-]+", "-", text)
    text = re.sub(r"-{2,}", "-", text).strip("-._")
    if text:
        return text
    digest = hashlib.sha1(str(value or "brand").encode("utf-8")).hexdigest()[:10]
    return f"brand-{digest}"


def stable_asset_id(entity_slug: str, kind: str, provider: str) -> str:
    raw = f"{entity_slug}:{kind}:{provider}"
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]
    return f"brand_{entity_slug}_{kind}_{digest}"


def _domain_from_url(url: str) -> str:
    match = re.search(r"https?://(?:www\.)?([^/?#]+)", str(url or ""), re.I)
    return match.group(1).lower() if match else ""


def _brand_patterns() -> list[tuple[re.Pattern[str], dict[str, Any]]]:
    out: list[tuple[re.Pattern[str], dict[str, Any]]] = []
    for row in KNOWN_BRANDS:
        names = [row["name"], *(row.get("aliases") or [])]
        for name in names:
            if not name:
                continue
            out.append((re.compile(rf"(?<![A-Za-z0-9]){re.escape(str(name))}(?![A-Za-z0-9])", re.I), row))
    return out


def detect_brand_entities(text: str, *, evidence_url: str = "", max_entities: int = 8) -> list[BrandEntity]:
    """Detect known brand/product entities in text without calling an LLM."""

    raw = str(text or "")
    matches: list[tuple[int, int, dict[str, Any]]] = []
    for pattern, row in _brand_patterns():
        for match in pattern.finditer(raw):
            matches.append((match.start(), match.end(), row))
    matches.sort(key=lambda item: (item[0], -(item[1] - item[0]), str(item[2]["name"]).lower()))

    entities: list[BrandEntity] = []
    seen: set[str] = set()
    spans: list[tuple[int, int]] = []
    for start, end, row in matches:
        if any(start < prev_end and end > prev_start for prev_start, prev_end in spans):
            continue
        slug = slugify_brand(row["name"])
        if slug in seen:
            continue
        seen.add(slug)
        spans.append((start, end))
        entities.append(
            BrandEntity(
                name=row["name"],
                slug=slug,
                aliases=list(row.get("aliases") or []),
                domain=str(row.get("domain") or ""),
                kind=str(row.get("kind") or "brand"),
                confidence=0.86,
                evidence_url=evidence_url,
            )
        )
        if len(entities) >= max_entities:
            break

    if len(entities) < max_entities:
        domain = _domain_from_url(evidence_url)
        for row in KNOWN_BRANDS:
            if domain and str(row.get("domain") or "").lower() in domain:
                slug = slugify_brand(row["name"])
                if slug not in seen:
                    entities.append(
                        BrandEntity(
                            name=row["name"],
                            slug=slug,
                            aliases=list(row.get("aliases") or []),
                            domain=str(row.get("domain") or ""),
                            kind=str(row.get("kind") or "brand"),
                            confidence=0.72,
                            evidence_url=evidence_url,
                            source="domain",
                        )
                    )
                break
    return entities[:max_entities]


def reference_label_asset(entity: BrandEntity) -> BrandAsset:
    """A legally safer fallback that renders text initials instead of a logo."""

    slug = entity.slug or slugify_brand(entity.name)
    return BrandAsset(
        asset_id=stable_asset_id(slug, "label", "pipi"),
        entity_slug=slug,
        entity_name=entity.name,
        kind="label",
        provider="pipi",
        mime_type="text/reference",
        license=AssetLicense(
            license_status="reference_label_only",
            license_name="PIPI generated text label",
            source_url=entity.evidence_url,
            usage_scope=["preview", "publish"],
            commercial_allowed=True,
            transform_allowed=True,
            notes="Renders a neutral text/initials label; does not reproduce an official logo.",
        ),
        metadata={"entity_kind": entity.kind, "domain": entity.domain},
    )


def official_logo_candidate(entity: BrandEntity) -> BrandAsset:
    """Describe an official-domain logo candidate without downloading it."""

    slug = entity.slug or slugify_brand(entity.name)
    source_url = f"https://{entity.domain}" if entity.domain else entity.evidence_url
    return BrandAsset(
        asset_id=stable_asset_id(slug, "logo", "official"),
        entity_slug=slug,
        entity_name=entity.name,
        kind="logo",
        provider="official",
        license=AssetLicense(
            license_status="official",
            license_name="Official brand asset candidate",
            source_url=source_url,
            guidelines_url=source_url,
            usage_scope=["preview"],
            commercial_allowed=False,
            transform_allowed=False,
            trademark_notice="Official marks need brand-guideline and trademark review before publish use.",
        ),
        metadata={"entity_kind": entity.kind, "domain": entity.domain, "needs_manual_review": True},
    )


def simple_icons_candidate(entity: BrandEntity) -> BrandAsset:
    """Describe a Simple Icons candidate; publish still requires trademark review."""

    slug = entity.slug or slugify_brand(entity.name)
    return BrandAsset(
        asset_id=stable_asset_id(slug, "icon", "simple-icons"),
        entity_slug=slug,
        entity_name=entity.name,
        kind="icon",
        provider="simple-icons",
        license=AssetLicense(
            license_status="open_license",
            license_name="Simple Icons metadata/library license; trademarks remain with owners",
            license_url="https://github.com/simple-icons/simple-icons/blob/develop/LICENSE.md",
            source_url=f"https://simpleicons.org/icons/{slug}.svg",
            guidelines_url="https://simpleicons.org/disclaimer/",
            usage_scope=["preview"],
            commercial_allowed=False,
            transform_allowed=False,
            trademark_notice="Do not publish a trademark logo without checking the brand's own guidelines.",
        ),
        metadata={"entity_kind": entity.kind, "domain": entity.domain, "needs_manual_review": True},
    )
