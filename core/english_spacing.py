"""Lightweight repair for English tokens that models sometimes glue together."""
from __future__ import annotations

import re


ENGLISH_SPACING_HINTS = [
    "Anthropic", "OpenAI", "DeepSeek", "Claude", "Gemini", "Google", "Meta",
    "Microsoft", "Amazon", "Nvidia", "VentureBeat", "LatentSpace", "Latent",
    "Space", "GPT", "Compute", "War", "Arrives", "Drops", "Situation",
    "INSANE", "scares", "Phone", "Code", "your", "observability", "agent",
    "scheduled", "batch", "job", "rollback", "growth", "growing", "year",
    "while", "everyone", "else", "laying", "off", "workforce", "DeepMind",
    "Deep", "Mind", "Safety", "Research", "asks", "sharp", "question",
    "Chain", "Thought", "monitoring", "means", "reading", "model", "models",
    "Labs", "care", "because", "agents", "do", "not", "just", "answer",
    "They", "click", "plan", "darker", "version", "scheming", "aligned",
    "surface", "frontier", "training", "breaks", "monitorability", "pointing",
    "very", "specific", "failure", "mode", "full", "paper", "authors",
    "old", "hope", "simple", "read", "scratchpad", "before", "acts",
    "keeps", "rewarding", "outcomes", "suspicious", "reason", "That", "This",
    "is", "the", "from", "made", "similar", "warning", "Here", "missing",
    "context", "not", "about", "one", "scary", "demo", "style", "coding",
    "does", "mean", "every", "production", "ready", "But", "nasty",
]


def _wordninja_split(token: str) -> list[str]:
    if len(token) < 14 or not token.islower():
        return [token]
    try:
        import wordninja
    except Exception:
        return [token]
    parts = [p for p in wordninja.split(token) if p]
    if len(parts) <= 1:
        return [token]
    return parts


def repair_english_spacing(text: str) -> str:
    """Recover spaces in glued English without touching normal Chinese text."""

    def repair(match: re.Match[str]) -> str:
        token = match.group(0)
        spaced = token
        for hint in sorted(ENGLISH_SPACING_HINTS, key=len, reverse=True):
            spaced = re.sub(f"(?i)({re.escape(hint)})", r" \1 ", spaced)
        spaced = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", spaced)
        spaced = re.sub(r"(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])", " ", spaced)
        spaced = re.sub(r"\s+", " ", spaced).strip()

        parts: list[str] = []
        for part in spaced.split():
            parts.extend(_wordninja_split(part))
        spaced = " ".join(parts) if parts else spaced
        spaced = re.sub(r"\b(\d+)\s+x\b", r"\1x", spaced, flags=re.I)
        for old, new in {
            "Deep Seek": "DeepSeek",
            "Open AI": "OpenAI",
            "Latent Space": "Latent Space",
            "V 4": "V4",
            "GPT 5 . 5": "GPT 5.5",
            "Chain -of- Thought": "Chain-of-Thought",
            "Chain - of - Thought": "Chain-of-Thought",
            "read ing": "reading",
            "mean s": "means",
            "plan ning": "planning",
            "re war ding": "rewarding",
            "re war": "reward",
            " ata ": " at a ",
            "m is sing": "missing",
            "thisis": "this is",
            "Thisis": "This is",
            "Ph one": "Phone",
            "research ers": "researchers",
            "agent s": "agents",
            "do es": "does",
            "meane very": "mean every",
            "read y": "ready",
            "war ning": "warning",
            "Google Deep Mind": "Google DeepMind",
            "Chain -of- thought": "Chain-of-thought",
        }.items():
            spaced = spaced.replace(old, new)
        return spaced if " " in spaced else token

    return re.sub(r"[A-Za-z][A-Za-z0-9.+-]{10,}", repair, text)
