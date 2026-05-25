"""Select strong opening candidates for film explainer edits."""
from __future__ import annotations

import json
from pathlib import Path

from core.film_schema import FilmHookCandidate, FilmSemanticScene
from core.state import PipiState


def _run_dir(state: PipiState) -> Path:
    return state.to_run_dir(Path(state.config.get("data_dir", "./data")))


def _semantic_scenes(state: PipiState) -> list[FilmSemanticScene]:
    rows = ((state.story_package or {}).get("film_semantic_scenes") or [])
    return [FilmSemanticScene.model_validate(row) for row in rows if isinstance(row, dict)]


def build_hook_candidates(state: PipiState) -> list[FilmHookCandidate]:
    scenes = _semantic_scenes(state)
    spoiler = str((((state.config or {}).get("film_explainer") or {}).get("spoiler") or "full")).lower()
    candidates: list[FilmHookCandidate] = []
    for scene in scenes:
        if spoiler in {"none", "no", "不剧透"} and scene.spoiler_level == "high":
            continue
        duration = max(0.5, min(5.0, scene.end - scene.start))
        start = max(0.0, min(scene.start, scene.end - duration))
        score = scene.hook_score
        if scene.role in {"conflict", "reveal"}:
            score += 0.12
        if scene.stage == "opening":
            score += 0.05
        reason = ",".join([scene.stage, scene.role, *scene.actions[:2], *scene.emotions[:2]]).strip(",")
        candidates.append(
            FilmHookCandidate(
                hook_id=f"hook_{len(candidates)+1:03d}",
                scene_id=scene.scene_id,
                start=round(start, 2),
                end=round(min(scene.end, start + duration), 2),
                score=round(min(1.0, score), 4),
                reason=reason or "视觉段落强度较高",
                text=scene.subtitle_text[:80],
                visual_terms=scene.visual_terms[:6],
            )
        )
    candidates.sort(key=lambda row: row.score, reverse=True)
    return candidates[:8]


def run(state: PipiState) -> PipiState:
    candidates = build_hook_candidates(state)
    run_dir = _run_dir(state)
    path = run_dir / "hook_candidates.json"
    path.write_text(json.dumps([row.model_dump() for row in candidates], ensure_ascii=False, indent=2), encoding="utf-8")
    state.story_package = dict(state.story_package or {})
    state.story_package["film_hook_candidates"] = [row.model_dump() for row in candidates]
    state.story_package["film_hook_candidates_path"] = str(path)
    state.add_decision(
        agent="film_hook_selector",
        decision_type="film_hook_candidates",
        chosen={
            "candidates": len(candidates),
            "top": candidates[0].model_dump() if candidates else None,
            "path": str(path),
        },
        rationale="影视解说开头优先找冲突、反转、强动作和强情绪片段，而不是默认顺序开场。",
        confidence=0.75 if candidates else 0.25,
    )
    return state
