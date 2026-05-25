"""Film semantic analyzer for plot, emotion, action, and scene importance."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core.film_schema import (
    FilmIndex,
    FilmSceneVector,
    FilmSemanticScene,
    clean_subtitle_text,
    text_keywords,
)
from core.state import PipiState


ACTION_TERMS = {
    "threat": ["威胁", "危险", "杀", "死", "枪", "血", "爆炸", "追", "逃", "抓"],
    "conflict": ["吵", "争", "别", "不行", "为什么", "凭什么", "骗", "背叛", "隐瞒"],
    "reveal": ["真相", "发现", "原来", "秘密", "证据", "知道", "看见", "明白"],
    "choice": ["选择", "决定", "必须", "只能", "离开", "回来", "救"],
}
EMOTION_TERMS = {
    "fear": ["怕", "危险", "逃", "死", "救命"],
    "anger": ["滚", "恨", "怒", "凭什么", "闭嘴"],
    "doubt": ["为什么", "怎么会", "不可能", "真的", "隐瞒"],
    "sadness": ["哭", "对不起", "失去", "再见"],
    "tension": ["别动", "快走", "马上", "来不及"],
}


def _run_dir(state: PipiState) -> Path:
    return state.to_run_dir(Path(state.config.get("data_dir", "./data")))


def _index_from_state(state: PipiState) -> FilmIndex | None:
    payload = ((state.story_package or {}).get("film_index") or {})
    if not isinstance(payload, dict) or not payload:
        return None
    return FilmIndex.model_validate(payload)


def _vectors_from_state(state: PipiState) -> dict[str, FilmSceneVector]:
    rows = ((state.story_package or {}).get("film_scene_vectors") or [])
    vectors = [FilmSceneVector.model_validate(row) for row in rows if isinstance(row, dict)]
    return {row.scene_id: row for row in vectors}


def _scene_characters(state: PipiState) -> dict[str, list[str]]:
    raw = (((state.story_package or {}).get("film_character_map") or {}).get("scene_characters") or {})
    return {str(key): [str(v) for v in value] for key, value in raw.items() if isinstance(value, list)}


def _tags(text: str, mapping: dict[str, list[str]]) -> list[str]:
    out = []
    for tag, terms in mapping.items():
        if any(term in text for term in terms):
            out.append(tag)
    return out


def _stage(order: int, total: int) -> str:
    if total <= 1:
        return "middle"
    ratio = order / max(1, total)
    if ratio <= 0.18:
        return "opening"
    if ratio <= 0.45:
        return "setup"
    if ratio <= 0.74:
        return "turning"
    if ratio <= 0.92:
        return "climax"
    return "ending"


def _role(stage: str, actions: list[str], text: str) -> str:
    if "reveal" in actions:
        return "reveal"
    if "conflict" in actions or "threat" in actions:
        return "conflict"
    if stage == "opening":
        return "setup"
    if stage == "climax":
        return "payoff"
    if stage == "ending":
        return "takeaway"
    if text:
        return "dialogue"
    return "context"


def _spoiler_level(stage: str, actions: list[str]) -> str:
    if stage in {"climax", "ending"} or "reveal" in actions:
        return "high"
    if stage == "turning":
        return "medium"
    return "low"


def build_semantic_scenes(state: PipiState) -> list[FilmSemanticScene]:
    index = _index_from_state(state)
    if not index:
        return []
    vectors = _vectors_from_state(state)
    characters = _scene_characters(state)
    total = max(1, len(index.scenes))
    rows: list[FilmSemanticScene] = []
    for order, scene in enumerate(index.scenes, start=1):
        vector = vectors.get(scene.scene_id)
        text = clean_subtitle_text(scene.subtitle_text)
        actions = _tags(text, ACTION_TERMS)
        emotions = _tags(text, EMOTION_TERMS)
        stage = _stage(order, total)
        motion = float(vector.motion_score if vector else 0.0)
        quality = float(vector.quality_score if vector else 0.0)
        importance = min(
            1.0,
            0.20
            + 0.12 * len(actions)
            + 0.08 * len(emotions)
            + 0.15 * min(1.0, motion * 4)
            + 0.10 * min(1.0, quality),
        )
        if stage in {"turning", "climax"}:
            importance += 0.08
        hook_score = min(1.0, importance + (0.18 if actions else 0.0) + (0.12 if text else 0.0))
        summary_seed = text[:42] if text else f"{scene.start:.1f}s 到 {scene.end:.1f}s 的视觉段落"
        rows.append(
            FilmSemanticScene(
                scene_id=scene.scene_id,
                start=scene.start,
                end=scene.end,
                role=_role(stage, actions, text),
                stage=stage,
                summary=f"{stage}/{_role(stage, actions, text)}：{summary_seed}",
                subtitle_text=text,
                characters=characters.get(scene.scene_id, []),
                actions=actions,
                emotions=emotions,
                keywords=text_keywords(" ".join([text, " ".join(scene.keywords)]), limit=10),
                visual_terms=list(vector.visual_terms if vector else []),
                importance=round(min(1.0, importance), 4),
                hook_score=round(hook_score, 4),
                spoiler_level=_spoiler_level(stage, actions),
            )
        )
    return rows


def run(state: PipiState) -> PipiState:
    semantic_scenes = build_semantic_scenes(state)
    run_dir = _run_dir(state)
    path = run_dir / "semantic_scenes.json"
    path.write_text(json.dumps([row.model_dump() for row in semantic_scenes], ensure_ascii=False, indent=2), encoding="utf-8")
    state.story_package = dict(state.story_package or {})
    state.story_package["film_semantic_scenes"] = [row.model_dump() for row in semantic_scenes]
    state.story_package["film_semantic_scenes_path"] = str(path)
    state.add_decision(
        agent="film_semantic_analyzer",
        decision_type="film_semantic_scenes",
        chosen={
            "semantic_scenes": len(semantic_scenes),
            "high_importance": sum(1 for row in semantic_scenes if row.importance >= 0.5),
            "with_actions": sum(1 for row in semantic_scenes if row.actions),
            "path": str(path),
        },
        rationale="把电影场景提升为剧情/动作/情绪/人物语义单元，给编剧和语义绑定共用。",
        confidence=0.78 if semantic_scenes else 0.25,
    )
    return state
