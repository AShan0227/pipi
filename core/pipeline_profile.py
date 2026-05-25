"""Pipeline profile presets for keeping heavy modules optional.

PIPI has grown into several production layers. Profiles make those layers
explicit instead of letting every new dependency become part of the default
path.
"""
from __future__ import annotations

import copy
import os
from typing import Any


PRODUCTION_CORE_NODES = [
    "producer",
    "scout",
    "trend",
    "researcher",
    "material_scout",
    "material_indexer",
    "script_planner",
    "screenwriter",
    "script_editor",
    "hook_engineer",
    "material_curator",
    "material_backfill",
    "material_reindex",
    "material_recurator",
    "director",
    "quality_repair",
    "motion_prompt_planner",
    "motion_designer",
    "voice",
    "visual",
    "editor",
    "critic",
    "vision_critic",
]

REFINE_NODES = [
    "producer",
    "scout",
    "trend",
    "researcher",
    "material_scout",
    "asset_scout",
    "material_indexer",
    "visual_treatment",
    "script_planner",
    "screenwriter",
    "duo_conversation_planner",
    "script_editor",
    "audience",
    "hook_engineer",
    "material_curator",
    "material_backfill",
    "material_reindex",
    "material_recurator",
    "director",
    "quality_repair",
    "motion_prompt_planner",
    "motion_designer",
    "voice",
    "visual",
    "editor",
    "critic",
    "vision_critic",
]

EXPERIMENTAL_NODES = [*REFINE_NODES, "publisher"]

FILM_EXPLAINER_NODES = [
    "film_asr_subtitle_extractor",
    "film_ingestor",
    "film_scene_vector_index",
    "film_character_tracker",
    "film_semantic_analyzer",
    "film_story_analyzer",
    "film_hook_selector",
    "film_visual_hook_analyzer",
    "film_teaser_hook",
    "film_screenwriter",
    "film_story_screenwriter_llm",
    "semantic_film_clip_binder",
    "film_rights_guard",
    "film_director",
    "voice",
    "editor",
    "film_qc_report",
    "film_preview_review_loop",
]


PROFILES: dict[str, dict[str, Any]] = {
    "production_core": {
        "pipeline": {
            "profile": "production_core",
            "profile_label": "正式出片主链路",
            "enabled_nodes": PRODUCTION_CORE_NODES,
            "profile_features": {
                "action_units": "pyscenedetect+opencv",
                "visual_memory": "jsonl",
                "motion_renderer": "remotion_overlay/native_fallback",
                "optional_layers": "refine/experimental",
            },
        },
        "asset_scout": {"enabled": False},
        "audience_simulation": {"enabled": False},
        "material_indexer": {
            "scene_detect_enabled": True,
            "action_unit_motion_score_enabled": True,
            "clip_embedding_enabled": False,
            "chroma_enabled": False,
            "clip_embedding_backend": "subprocess",
        },
        "material_memory": {
            "backend": "jsonl",
            "chroma_enabled": False,
        },
        "output": {
            "motion_renderer": {
                "enabled": True,
                "provider": "remotion",
                "apply_to_existing_material": True,
                "existing_material_layer_mode": "overlay",
                "fallback_to_original": True,
            },
            "motion_effects": {"enabled": False},
            "montage": {"enabled": True},
        },
        "visual_generation": {
            "local_animation": {
                "enabled": False,
                "disabled_engines": ["animation", "html_anim", "motion_spec"],
                "disabled_action": "blank",
            }
        },
        "motion_prompt_planner": {
            "enabled": True,
            "llm_enrich": False,
            "write_report": True,
        },
    },
    "refine": {
        "pipeline": {
            "profile": "refine",
            "profile_label": "精修模式",
            "enabled_nodes": REFINE_NODES,
            "profile_features": {
                "action_units": "pyscenedetect+opencv",
                "visual_memory": "openclip+chroma",
                "motion_renderer": "remotion_overlay/native_fallback",
            },
        },
        "material_indexer": {
            "scene_detect_enabled": True,
            "action_unit_motion_score_enabled": True,
            "clip_embedding_enabled": True,
            "clip_embedding_backend": "subprocess",
            "clip_device": "mps",
            "chroma_enabled": True,
        },
        "material_memory": {
            "backend": "chroma",
            "chroma_enabled": True,
        },
        "material_curator": {
            "clip_embedding_match": True,
            "material_memory_recall": True,
        },
        "output": {
            "motion_renderer": {
                "enabled": True,
                "provider": "remotion",
                "apply_to_existing_material": True,
                "existing_material_layer_mode": "overlay",
                "fallback_to_original": True,
            },
            "motion_effects": {"enabled": False},
            "montage": {"enabled": True},
        },
        "visual_generation": {
            "local_animation": {
                "enabled": False,
                "disabled_engines": ["animation", "html_anim", "motion_spec"],
                "disabled_action": "blank",
            }
        },
        "motion_prompt_planner": {
            "enabled": True,
            "llm_enrich": False,
            "write_report": True,
        },
    },
    "experimental": {
        "pipeline": {
            "profile": "experimental",
            "profile_label": "实验模式",
            "enabled_nodes": EXPERIMENTAL_NODES,
            "profile_features": {
                "action_units": "pyscenedetect+opencv",
                "visual_memory": "openclip+chroma",
                "motion_renderer": "auto(remotion/revideo/motion_canvas/native)",
            },
        },
        "material_indexer": {
            "scene_detect_enabled": True,
            "action_unit_motion_score_enabled": True,
            "clip_embedding_enabled": True,
            "clip_embedding_backend": "subprocess",
            "clip_device": "mps",
            "chroma_enabled": True,
        },
        "material_memory": {
            "backend": "chroma",
            "chroma_enabled": True,
        },
        "material_curator": {
            "clip_embedding_match": True,
            "material_memory_recall": True,
        },
        "output": {
            "motion_renderer": {
                "enabled": True,
                "provider": "auto",
                "apply_to_existing_material": True,
                "existing_material_layer_mode": "overlay",
                "fallback_to_original": True,
            },
            "motion_effects": {"enabled": False},
            "montage": {"enabled": True},
        },
        # Keep old free-form local animation engines disabled even in
        # experimental mode. The experimental surface is the MotionSpec renderer,
        # not the old card generators that caused text-heavy visuals.
        "visual_generation": {
            "local_animation": {
                "enabled": False,
                "disabled_engines": ["animation", "html_anim", "motion_spec"],
                "disabled_action": "blank",
            }
        },
        "motion_prompt_planner": {
            "enabled": True,
            "llm_enrich": False,
            "write_report": True,
        },
    },
    "film_explainer": {
        "pipeline": {
            "profile": "film_explainer",
            "profile_label": "影视解说本地片源链路",
            "enabled_nodes": FILM_EXPLAINER_NODES,
            "profile_features": {
                "input": "legal_local_film_or_tv_file",
                "indexing": "ffprobe+pyscenedetect_or_fixed_windows+local_subtitles+optional_asr",
                "semantics": "scene_vectors+characters+plot_actions+hook_candidates",
                "binding": "script_action_unit_to_semantic_scene_dedupe_rhythm_guard",
                "render": "existing_voice_subtitle_timeline",
                "guard": "rights_manifest+clip_duration_limits+qc_review_packet",
            },
        },
        "material_indexer": {
            "enabled": False,
            "clip_embedding_enabled": False,
            "chroma_enabled": False,
        },
        "material_memory": {
            "enabled": False,
            "backend": "jsonl",
            "chroma_enabled": False,
        },
        "output": {
            "motion_renderer": {
                "enabled": False,
                "provider": "none",
                "apply_to_existing_material": False,
            },
            "motion_effects": {"enabled": False},
            "montage": {"enabled": True},
            "timeline_transitions": {
                "enabled": True,
                "mode": "fade_handles",
                "duration_seconds": 0.10,
                "apply_to_engines": ["broll"],
            },
        },
        "visual_generation": {
            "local_animation": {
                "enabled": False,
                "disabled_engines": ["animation", "html_anim", "motion_spec"],
                "disabled_action": "blank",
            }
        },
        "motion_prompt_planner": {"enabled": False},
    },
}


def available_profiles() -> list[str]:
    return sorted(PROFILES)


def _deep_merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def selected_profile(config: dict[str, Any] | None = None, profile: str | None = None) -> str:
    raw = (
        profile
        or os.getenv("PIPI_PIPELINE_PROFILE")
        or (((config or {}).get("pipeline") or {}).get("profile"))
        or "production"
    )
    name = str(raw or "production").strip().lower()
    if name in {"prod", "formal", "production", "core"}:
        name = "production_core"
    if name in {"quality", "polish"}:
        name = "refine"
    if name in {"exp", "lab"}:
        name = "experimental"
    if name in {"film", "movie", "film_explain", "film_commentary", "影视解说"}:
        name = "film_explainer"
    if name == "custom":
        return "custom"
    return name if name in PROFILES else "production_core"


def apply_pipeline_profile(config: dict[str, Any], profile: str | None = None) -> dict[str, Any]:
    """Return a config copy with a named profile applied.

    ``custom`` deliberately applies no preset, which is useful for one-off
    debugging when a developer wants every field to come from YAML/env only.
    """
    cfg = copy.deepcopy(config or {})
    name = selected_profile(cfg, profile)
    cfg.setdefault("pipeline", {})["profile"] = name
    if name == "custom":
        cfg["pipeline"]["profile_label"] = "自定义模式"
        cfg["pipeline"]["profile_features"] = {}
        return cfg
    merged = _deep_merge(cfg, PROFILES[name])
    merged.setdefault("pipeline", {})["profile"] = name
    merged["pipeline"]["profile_applied"] = True
    return merged


def profile_summary(config: dict[str, Any]) -> dict[str, Any]:
    pipeline = (config or {}).get("pipeline") or {}
    enabled_nodes = pipeline.get("enabled_nodes") or []
    return {
        "profile": pipeline.get("profile") or "production_core",
        "label": pipeline.get("profile_label") or "",
        "features": pipeline.get("profile_features") or {},
        "enabled_nodes": enabled_nodes,
        "node_count": len(enabled_nodes) if isinstance(enabled_nodes, list) else 0,
        "clip_embedding_enabled": bool(((config or {}).get("material_indexer") or {}).get("clip_embedding_enabled")),
        "chroma_enabled": bool(((config or {}).get("material_indexer") or {}).get("chroma_enabled"))
        or bool(((config or {}).get("material_memory") or {}).get("chroma_enabled")),
        "motion_provider": (((config or {}).get("output") or {}).get("motion_renderer") or {}).get("provider"),
    }
