"""Lightweight character and dialogue continuity tracker."""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from core.film_schema import (
    FilmCharacterMention,
    FilmCharacterProfile,
    FilmIndex,
    clean_subtitle_text,
    text_keywords,
)
from core.state import PipiState


_SPEAKER_RE = re.compile(r"^\s*([A-Za-z][A-Za-z0-9_ -]{1,24}|[\u4e00-\u9fff]{2,6})[：:]\s*(.+)$")
_NAME_HINT_RE = re.compile(r"[\u4e00-\u9fff]{2,3}(?=说|问|喊|看|走|笑|哭|沉默|回来|离开)")


def _run_dir(state: PipiState) -> Path:
    return state.to_run_dir(Path(state.config.get("data_dir", "./data")))


def _index_from_state(state: PipiState) -> FilmIndex | None:
    payload = ((state.story_package or {}).get("film_index") or {})
    if not isinstance(payload, dict) or not payload:
        return None
    return FilmIndex.model_validate(payload)


def _scene_for_time(index: FilmIndex, start: float, end: float) -> str:
    for scene in index.scenes:
        if scene.end > start and scene.start < end:
            return scene.scene_id
    return ""


def _normal_name(value: str) -> str:
    value = clean_subtitle_text(value)
    value = re.sub(r"\s+", "", value)
    return value[:16]


def build_character_map(state: PipiState) -> dict[str, Any]:
    index = _index_from_state(state)
    if not index:
        return {"characters": [], "mentions": [], "scene_characters": {}}
    mentions: list[FilmCharacterMention] = []
    counter: Counter[str] = Counter()
    first_seen: dict[str, float] = {}
    last_seen: dict[str, float] = {}
    scene_characters: dict[str, set[str]] = defaultdict(set)

    for cue in index.subtitles:
        text = clean_subtitle_text(cue.text)
        scene_id = _scene_for_time(index, cue.start, cue.end)
        names: list[str] = []
        match = _SPEAKER_RE.match(text)
        if match:
            names.append(_normal_name(match.group(1)))
            text = clean_subtitle_text(match.group(2))
        names.extend(_normal_name(name) for name in _NAME_HINT_RE.findall(text))
        for name in names:
            if not name:
                continue
            character_id = f"char_{abs(hash(name)) % 100000:05d}"
            counter[name] += 1
            first_seen.setdefault(name, cue.start)
            last_seen[name] = cue.end
            if scene_id:
                scene_characters[scene_id].add(name)
            mentions.append(
                FilmCharacterMention(
                    character_id=character_id,
                    name=name,
                    scene_id=scene_id,
                    cue_id=cue.cue_id,
                    start=cue.start,
                    end=cue.end,
                    text=text,
                    role_hint="speaker_or_named_subject",
                )
            )

    if not counter and index.subtitles:
        # No explicit names: still create a generic protagonist anchor so later
        # modules can reason about continuity without pretending to know faces.
        counter["主角"] = len(index.subtitles)
        first_seen["主角"] = index.subtitles[0].start
        last_seen["主角"] = index.subtitles[-1].end

    profiles = [
        FilmCharacterProfile(
            character_id=f"char_{abs(hash(name)) % 100000:05d}",
            name=name,
            mentions=count,
            first_seen=first_seen.get(name, 0.0),
            last_seen=last_seen.get(name, 0.0),
            role_hint="main" if rank == 0 else "supporting",
            keywords=text_keywords(name),
        )
        for rank, (name, count) in enumerate(counter.most_common(12))
    ]
    return {
        "characters": [profile.model_dump() for profile in profiles],
        "mentions": [mention.model_dump() for mention in mentions[:300]],
        "scene_characters": {scene: sorted(names) for scene, names in scene_characters.items()},
    }


def run(state: PipiState) -> PipiState:
    character_map = build_character_map(state)
    run_dir = _run_dir(state)
    path = run_dir / "character_map.json"
    path.write_text(json.dumps(character_map, ensure_ascii=False, indent=2), encoding="utf-8")
    state.story_package = dict(state.story_package or {})
    state.story_package["film_character_map"] = character_map
    state.story_package["film_character_map_path"] = str(path)
    state.add_decision(
        agent="film_character_tracker",
        decision_type="film_character_map",
        chosen={
            "characters": len(character_map.get("characters") or []),
            "mentions": len(character_map.get("mentions") or []),
            "path": str(path),
        },
        rationale="先用字幕说话人/姓名线索建立人物连续性锚点；没有字幕时保持降级。",
        confidence=0.68 if character_map.get("characters") else 0.25,
    )
    return state
