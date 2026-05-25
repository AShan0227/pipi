"""Shared AI-term normalization for voice and subtitle timing.

This is intentionally small and deterministic. Open-source Chinese word
segmenters help with ordinary syntax, but PIPI also needs a local dictionary
for fast-moving AI product names, model names, and benchmark terms.
"""
from __future__ import annotations

import re


AI_PROTECTED_TERMS: tuple[str, ...] = (
    "OpenAI",
    "Anthropic",
    "Google DeepMind",
    "Hugging Face",
    "GitHub trending",
    "Chain-of-Thought",
    "Content Credentials",
    "OpenAI for Singapore",
    "GCP Vertex AI",
    "Azure OpenAI",
    "Claude Code",
    "Claude Code on your Phone",
    "Gemini 3.5 Flash",
    "Gemini 3.5",
    "Gemini 3",
    "DeepSeek V4",
    "GPT 5.5",
    "GPT-5.5-Cyber",
    "Qwen 3.7",
    "Cursor Composer 2.5",
    "foundation model",
    "building blocks",
    "API稳定性",
    "API",
    "SDK",
    "LLM",
    "TTS",
    "WhisperX",
    "stable-ts",
    "FunASR",
)


_LITERAL_REPLACEMENTS: tuple[tuple[str, str], ...] = (
    ("Google Deep Mind", "Google DeepMind"),
    ("GitHubtrending", "GitHub trending"),
    ("Git Hubtrending", "GitHub trending"),
    ("Git Hub trending", "GitHub trending"),
    ("chain-of-t hought", "Chain-of-Thought"),
    ("Chain-of-T hought", "Chain-of-Thought"),
    ("buildingblocks", "building blocks"),
    ("buildingbl ocks", "building blocks"),
    ("flashpreview", "flash preview"),
    ("Importantcaveat", "Important caveat"),
    ("Thetopicis", "The topic is"),
)


def normalize_ai_terms(text: str) -> str:
    """Normalize known mixed AI terms before TTS, chunking, or QA."""
    out = str(text or "")
    for old, new in _LITERAL_REPLACEMENTS:
        out = re.sub(re.escape(old), new, out, flags=re.I)
    out = re.sub(r"(?i)\bchain\s*-\s*of\s*-\s*thought\b", "Chain-of-Thought", out)
    out = re.sub(r"(?i)\bAPI\s+稳定性", "API稳定性", out)
    out = re.sub(r"(?i)(?<![A-Za-z])(Gemini)\s*(\d(?:\.\d+)?)\s*(Flash|Pro|Preview)\b", r"\1 \2 \3", out)
    out = re.sub(r"(?i)(?<![A-Za-z])Git\s+Hub\s*(?=trending)", "GitHub ", out)
    out = re.sub(r"(?i)\bGitHub\s*trending\b", "GitHub trending", out)
    out = re.sub(r"(?<![A-Za-z])Git\s+Hub\b", "GitHub", out)
    out = re.sub(r"(?i)\bison\b", "is on", out)
    out = re.sub(r"(?<=[a-z])\.(?=[A-Z])", ". ", out)
    out = re.sub(r"(?<=[a-z0-9])(?=GitHub\s+trending\b)", " ", out)
    return re.sub(r"\s+", " ", out).strip()


def compact_for_compare(text: str) -> str:
    """Return punctuation-free text for coverage and protected-term checks."""
    out = normalize_ai_terms(text)
    out = re.sub(r"(?<=[A-Za-z0-9])[，。！？、：；,!?;:]+(?=[A-Za-z0-9])", " ", out)
    out = re.sub(r"[，。！？、：；,!?;:]+", "", out)
    out = re.sub(r"(?<![A-Za-z0-9])\.|\.(?![A-Za-z0-9])", "", out)
    out = re.sub(r"[“”‘’\"'（）()《》〈〉【】\[\]]", "", out)
    out = out.replace("——", "").replace("--", "").replace("—", "")
    return re.sub(r"\s+", "", out).strip()


def protected_terms_in_text(text: str) -> list[str]:
    compact = compact_for_compare(text).lower()
    terms = []
    for term in AI_PROTECTED_TERMS:
        term_compact = compact_for_compare(term).lower()
        if term_compact and term_compact in compact:
            terms.append(term)
    return terms
