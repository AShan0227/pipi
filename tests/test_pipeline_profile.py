from __future__ import annotations

from core.pipeline_profile import apply_pipeline_profile, profile_summary, selected_profile
from core.studio import pipeline_node_sequence


def _base_config() -> dict:
    return {
        "pipeline": {},
        "material_indexer": {
            "clip_embedding_enabled": False,
            "chroma_enabled": False,
            "action_unit_motion_score_enabled": False,
        },
        "material_memory": {"backend": "jsonl", "chroma_enabled": False},
        "output": {"motion_renderer": {"enabled": True, "provider": "auto"}},
        "visual_generation": {"local_animation": {"enabled": True}},
    }


def test_production_core_profile_keeps_heavy_modules_off_by_default(monkeypatch):
    monkeypatch.delenv("PIPI_PIPELINE_PROFILE", raising=False)

    cfg = apply_pipeline_profile(_base_config(), "production_core")

    assert cfg["pipeline"]["profile"] == "production_core"
    assert cfg["material_indexer"]["scene_detect_enabled"] is True
    assert cfg["material_indexer"]["action_unit_motion_score_enabled"] is True
    assert cfg["material_indexer"]["clip_embedding_enabled"] is False
    assert cfg["material_indexer"]["chroma_enabled"] is False
    assert cfg["material_memory"]["backend"] == "jsonl"
    assert cfg["output"]["motion_renderer"]["provider"] == "remotion"
    assert cfg["output"]["motion_effects"]["enabled"] is False
    assert cfg["visual_generation"]["local_animation"]["enabled"] is False
    assert "audience" not in pipeline_node_sequence(cfg)
    assert "publisher" not in pipeline_node_sequence(cfg)


def test_refine_profile_enables_semantic_memory_without_template_renderer(monkeypatch):
    monkeypatch.delenv("PIPI_PIPELINE_PROFILE", raising=False)

    cfg = apply_pipeline_profile(_base_config(), "refine")

    assert cfg["pipeline"]["profile"] == "refine"
    assert cfg["material_indexer"]["clip_embedding_enabled"] is True
    assert cfg["material_indexer"]["clip_embedding_backend"] == "subprocess"
    assert cfg["material_indexer"]["clip_device"] == "mps"
    assert cfg["material_indexer"]["chroma_enabled"] is True
    assert cfg["material_memory"]["backend"] == "chroma"
    assert cfg["output"]["motion_renderer"]["provider"] == "remotion"


def test_experimental_profile_uses_auto_motion_renderer(monkeypatch):
    monkeypatch.delenv("PIPI_PIPELINE_PROFILE", raising=False)

    cfg = apply_pipeline_profile(_base_config(), "experimental")

    assert cfg["pipeline"]["profile"] == "experimental"
    assert cfg["material_indexer"]["clip_embedding_enabled"] is True
    assert cfg["material_memory"]["chroma_enabled"] is True
    assert cfg["output"]["motion_renderer"]["provider"] == "auto"


def test_custom_profile_does_not_override_yaml_values(monkeypatch):
    monkeypatch.delenv("PIPI_PIPELINE_PROFILE", raising=False)
    base = _base_config()

    cfg = apply_pipeline_profile(base, "custom")

    assert cfg["pipeline"]["profile"] == "custom"
    assert cfg["material_indexer"]["action_unit_motion_score_enabled"] is False
    assert cfg["output"]["motion_renderer"]["provider"] == "auto"
    assert cfg["visual_generation"]["local_animation"]["enabled"] is True


def test_env_profile_can_select_refine(monkeypatch):
    monkeypatch.setenv("PIPI_PIPELINE_PROFILE", "polish")

    assert selected_profile(_base_config()) == "refine"
    cfg = apply_pipeline_profile(_base_config())
    summary = profile_summary(cfg)

    assert summary["profile"] == "refine"
    assert summary["clip_embedding_enabled"] is True
    assert summary["chroma_enabled"] is True


def test_production_alias_selects_core_profile(monkeypatch):
    monkeypatch.delenv("PIPI_PIPELINE_PROFILE", raising=False)

    assert selected_profile(_base_config(), "production") == "production_core"
    cfg = apply_pipeline_profile(_base_config(), "prod")
    assert cfg["pipeline"]["profile"] == "production_core"


def test_studio_can_switch_profiles_from_yaml_baseline(monkeypatch):
    monkeypatch.delenv("PIPI_PIPELINE_PROFILE", raising=False)

    from core.studio import Studio

    studio = Studio()
    assert studio.studio_cfg["pipeline"]["profile"] == "production_core"

    studio.set_profile("experimental")
    assert studio.studio_cfg["output"]["motion_renderer"]["provider"] == "auto"
    assert studio.studio_cfg["material_indexer"]["clip_embedding_enabled"] is True

    studio.set_profile("custom")
    assert studio.studio_cfg["output"]["motion_renderer"]["provider"] == "remotion"
    assert studio.studio_cfg["material_indexer"]["clip_embedding_enabled"] is False
