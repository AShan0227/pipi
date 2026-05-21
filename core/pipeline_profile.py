"""Pipeline profile presets for keeping heavy modules optional.

PIPI has grown into several production layers. Profiles make those layers
explicit instead of letting every new dependency become part of the default
path.
"""
from __future__ import annotations

import copy
import os
from typing import Any


PROFILES: dict[str, dict[str, Any]] = {
    "production": {
        "pipeline": {
            "profile": "production",
            "profile_label": "稳定生产模式",
            "profile_features": {
                "action_units": "pyscenedetect+opencv",
                "visual_memory": "jsonl",
                "motion_renderer": "native",
            },
        },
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
                "provider": "native",
                "apply_to_existing_material": True,
                "fallback_to_original": True,
            },
            "motion_effects": {"enabled": False},
            "montage": {"enabled": False},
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
            "profile_features": {
                "action_units": "pyscenedetect+opencv",
                "visual_memory": "openclip+chroma",
                "motion_renderer": "native",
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
                "provider": "native",
                "apply_to_existing_material": True,
                "fallback_to_original": True,
            }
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
                "fallback_to_original": True,
            }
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
    if name in {"prod", "formal"}:
        name = "production"
    if name in {"quality", "polish"}:
        name = "refine"
    if name in {"exp", "lab"}:
        name = "experimental"
    if name == "custom":
        return "custom"
    return name if name in PROFILES else "production"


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
    return {
        "profile": pipeline.get("profile") or "production",
        "label": pipeline.get("profile_label") or "",
        "features": pipeline.get("profile_features") or {},
        "clip_embedding_enabled": bool(((config or {}).get("material_indexer") or {}).get("clip_embedding_enabled")),
        "chroma_enabled": bool(((config or {}).get("material_indexer") or {}).get("chroma_enabled"))
        or bool(((config or {}).get("material_memory") or {}).get("chroma_enabled")),
        "motion_provider": (((config or {}).get("output") or {}).get("motion_renderer") or {}).get("provider"),
    }
