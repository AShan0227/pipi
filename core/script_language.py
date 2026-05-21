"""Final script language normalization."""
from __future__ import annotations

import re

from core.english_spacing import repair_english_spacing
from core.language import content_language
from core.state import PipiState, Script


ENGLISH_TEXT_REPLACEMENTS = {
    "这条英文来源给了关键背景": "This English source adds key context",
    "这条来源给了关键背景": "This source adds key context",
    "这条来源": "This source",
    "关键背景": "key context",
    "论文": "paper",
}


def normalize_english_script_text(text: str) -> str:
    cleaned = str(text or "")
    for old, new in ENGLISH_TEXT_REPLACEMENTS.items():
        cleaned = cleaned.replace(old, new)
    cleaned = (
        cleaned.replace("，", ",")
        .replace("。", ".")
        .replace("？", "?")
        .replace("！", "!")
        .replace("；", ";")
        .replace("：", ":")
    )
    cleaned = repair_english_spacing(cleaned)
    for old, new in {
        "Chain -of- Thought": "Chain-of-Thought",
        "Chain -of- thought": "Chain-of-thought",
        "Chain - of - Thought": "Chain-of-Thought",
        "Google Dee.": "Google DeepMind.",
        "Google Dee ": "Google DeepMind ",
        "Google Deep Mind": "Google DeepMind",
        "Research is pointing ata ": "Research is pointing at a ",
        "meane very": "mean every",
        "Butit": "But it",
        "butit": "but it",
        "Evolve- style": "Evolve-style",
        "isfrom": "is from",
        "Isfrom": "Is from",
        "research ers": "researchers",
        "Research ers": "Researchers",
        "war ning": "warning",
        "War ning": "Warning",
        "read y": "ready",
        "Read y": "Ready",
        "do es": "does",
        "Do es": "Does",
        "agent s": "agents",
        "Agent s": "Agents",
        "thisis": "this is",
        "Thisis": "This is",
        "That is the nasty": "That is the nasty",
        "This is not": "This is not",
        "It is about": "It is about",
    }.items():
        cleaned = cleaned.replace(old, new)
    cleaned = re.sub(r"(?<=[A-Za-z])，", ",", cleaned)
    cleaned = re.sub(r"\s+([,.!?;:])", r"\1", cleaned)
    cleaned = re.sub(r"([,.!?;:])(?=[A-Za-z])", r"\1 ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.;:")
    cleaned = re.sub(r"\s+[A-Za-z]$", "", cleaned).strip(" ,.;:")
    if re.search(r"[\u4e00-\u9fff]", cleaned):
        without_cjk = re.sub(r"[\u4e00-\u9fff]+", "", cleaned)
        without_cjk = re.sub(r"\s+", " ", without_cjk).strip(" ,.;:")
        cleaned = without_cjk or "This source adds key context"
    return cleaned


def enforce_script_content_language(script: Script, state: PipiState | None) -> Script:
    if content_language(state) != "en":
        return script
    script.title = normalize_english_script_text(script.title)
    script.hook = normalize_english_script_text(script.hook)
    script.outro = normalize_english_script_text(script.outro)
    for segment in script.segments:
        segment.text = normalize_english_script_text(segment.text)
    return script
