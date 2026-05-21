"""Run-level language helpers for script, voice and subtitle contracts."""
from __future__ import annotations

from core.state import PipiState


def content_language(state: PipiState | None) -> str:
    value = str(getattr(state, "content_language", "auto") or "auto").lower().strip()
    return value if value in {"auto", "zh", "en", "mixed"} else "auto"


def language_instruction(state: PipiState | None) -> str:
    language = content_language(state)
    if language == "en":
        return (
            "Target language: English only. Write every title, hook, narration segment, "
            "outro and subtitle-facing line in natural English. Do not write Chinese "
            "sentences or Chinese punctuation. Keep source names, model names and product "
            "names in English."
        )
    if language == "mixed":
        return (
            "Target language: Chinese-English mixed. Use Chinese as the main narration "
            "spine, but keep natural English AI terms and short phrases such as model, "
            "agent, benchmark, AI infra, control plane, workflow and product/source names. "
            "Do not translate every English proper noun into Chinese."
        )
    if language == "zh":
        return "Target language: Chinese. Use natural short-video Chinese narration, keeping only unavoidable product names in English."
    return "Target language: follow the user's brief and source material naturally."
