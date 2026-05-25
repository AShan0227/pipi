"""Build a lightweight semantic/visual index for film scenes."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core.film_schema import FilmIndex, FilmSceneVector
from core.state import PipiState


def _run_dir(state: PipiState) -> Path:
    return state.to_run_dir(Path(state.config.get("data_dir", "./data")))


def _film_cfg(state: PipiState) -> dict[str, Any]:
    return dict(((state.config or {}).get("film_explainer") or {}))


def _index_from_state(state: PipiState) -> FilmIndex | None:
    payload = ((state.story_package or {}).get("film_index") or {})
    if not isinstance(payload, dict) or not payload:
        return None
    return FilmIndex.model_validate(payload)


def build_scene_vector_index(state: PipiState) -> list[FilmSceneVector]:
    index = _index_from_state(state)
    if not index:
        return []
    cfg = _film_cfg(state)
    vector_cfg = dict(cfg.get("scene_vector_index") or {})
    source = Path(index.source.path).expanduser().resolve()
    if not source.exists():
        return []
    max_scenes = int(vector_cfg.get("max_scenes", 120))
    frame_samples = int(vector_cfg.get("frame_samples_per_scene", 3))
    clip_embedding_enabled = bool(vector_cfg.get("clip_embedding_enabled", False))
    frames_dir = _run_dir(state) / "scene_vectors" / "frames"

    from agents.material_indexer import _clip_visual_features, _extract_clip_frames

    rows: list[FilmSceneVector] = []
    for scene in index.scenes[:max_scenes]:
        key = f"{scene.scene_id}_{scene.start:.2f}_{scene.end:.2f}"
        frame_paths = _extract_clip_frames(source, scene.start, scene.end, frames_dir, key, samples=frame_samples)
        features = _clip_visual_features(
            frame_paths,
            clip_embedding_enabled=clip_embedding_enabled,
            clip_model_name=str(vector_cfg.get("clip_model_name") or "ViT-B-32"),
            clip_pretrained=str(vector_cfg.get("clip_pretrained") or "laion2b_s34b_b79k"),
            clip_device=str(vector_cfg.get("clip_device") or "cpu"),
            clip_embedding_backend=str(vector_cfg.get("clip_embedding_backend") or "subprocess"),
            clip_embedding_timeout_seconds=int(vector_cfg.get("clip_embedding_timeout_seconds") or 120),
        )
        rows.append(
            FilmSceneVector(
                scene_id=scene.scene_id,
                start=scene.start,
                end=scene.end,
                frame_paths=[str(path) for path in frame_paths],
                visual_terms=[str(term) for term in (features.get("visual_terms") or [])],
                visual_profile=dict(features.get("visual_profile") or {}),
                visual_vector=[float(v) for v in (features.get("visual_vector") or [])],
                clip_embedding=[float(v) for v in (features.get("clip_embedding") or [])],
                motion_score=float(features.get("scene_motion_score") or 0.0),
                quality_score=float(features.get("clip_quality_score") or 0.0),
                index_text=" ".join([scene.subtitle_text, " ".join(scene.keywords)]).strip(),
            )
        )
    return rows


def run(state: PipiState) -> PipiState:
    vectors = build_scene_vector_index(state)
    run_dir = _run_dir(state)
    path = run_dir / "scene_vector_index.json"
    path.write_text(json.dumps([row.model_dump() for row in vectors], ensure_ascii=False, indent=2), encoding="utf-8")
    state.story_package = dict(state.story_package or {})
    state.story_package["film_scene_vectors"] = [row.model_dump() for row in vectors]
    state.story_package["film_scene_vector_index_path"] = str(path)
    state.add_decision(
        agent="film_scene_vector_index",
        decision_type="film_scene_vectors",
        chosen={
            "scenes_indexed": len(vectors),
            "with_frames": sum(1 for row in vectors if row.frame_paths),
            "with_clip_embedding": sum(1 for row in vectors if row.clip_embedding),
            "path": str(path),
        },
        rationale="把电影场景变成可检索的视觉/语义候选片段，供后续按稿子反向匹配。",
        confidence=0.78 if vectors else 0.25,
    )
    return state
