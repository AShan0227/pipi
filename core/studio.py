"""LangGraph 主编排 - Pipi 工作室的"项目管理"

Pipeline:
  The active node sequence is selected by the pipeline profile. The default
  production_core path keeps only the evidence-to-clip chain; refine and
  experimental profiles add audience simulation, asset scouting, and publishing.

每个节点是一个 agent。状态在节点之间流动 (PipiState)。
关键节点支持 checkpoint，可暂停等用户输入。
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Callable

import yaml

from core.pipeline_profile import apply_pipeline_profile
from core.state import PipiState, utcnow
from telemetry import get_logger

log = get_logger("pipi.pipeline")


FULL_PIPELINE_NODES = [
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
    "publisher",
]


def load_yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def load_config(config_dir: Path, profile: str | None = None) -> tuple[dict, dict]:
    studio = apply_pipeline_profile(load_yaml(config_dir / "studio.yaml"), profile)
    brand = load_yaml(config_dir / "brand.yaml")
    return studio, brand


def _wrap(agent_callable: Callable[[PipiState], PipiState], phase: str):
    def node(state: PipiState) -> dict:
        t0 = time.time()
        state.transition(phase)
        log.info("▶ %s start run=%s", phase, state.run_id)
        try:
            updated = agent_callable(state)
            if updated is None:
                updated = state
            elapsed = time.time() - t0
            if updated.errors:
                last_error = updated.errors[-1]
                log.info(
                    "✓ %s done %.1fs errors=%s last=%s:%s",
                    phase,
                    elapsed,
                    len(updated.errors),
                    last_error.agent,
                    last_error.message[:120],
                )
            else:
                log.info("✓ %s done %.1fs", phase, elapsed)
            _save_phase_snapshot(updated)
            return updated.model_dump()
        except Exception as e:
            import traceback
            state.add_error(
                agent=phase,
                severity="error",
                message=str(e),
                traceback=traceback.format_exc(),
            )
            log.exception("✗ %s failed run=%s: %s", phase, state.run_id, e)
            _save_phase_snapshot(state)
            return state.model_dump()

    return node


def _save_phase_snapshot(state: PipiState) -> None:
    """Best-effort per-node snapshot for debugging stalled/degraded runs."""
    try:
        data_dir = Path(state.config.get("data_dir", "./data"))
        state.save_snapshot(data_dir)
    except Exception as e:
        log.warning("snapshot failed phase=%s run=%s: %s", state.current_phase, state.run_id, e)


def pipeline_node_sequence(config: dict | None = None) -> list[str]:
    """Return the concrete agent sequence for the active profile."""
    raw_nodes = (((config or {}).get("pipeline") or {}).get("enabled_nodes") or [])
    if isinstance(raw_nodes, (list, tuple)) and raw_nodes:
        return [str(node).strip() for node in raw_nodes if str(node).strip()]
    return list(FULL_PIPELINE_NODES)


def build_graph(config: dict | None = None):
    """构建主 pipeline 图

    简化版：取消 audience↔hook_engineer 自循环（容易 langgraph 死循环），
    改成单次走完。如果未来想多轮迭代，在 hook_engineer 内部多次调用 audience。
    """
    from langgraph.graph import END, START, StateGraph

    from agents import (
        producer, scout, trend, researcher, material_scout, asset_scout, material_indexer,
        visual_treatment, script_planner, screenwriter, duo_conversation_planner, script_editor, audience,
        hook_engineer, material_curator, material_backfill, director, quality_repair,
        motion_prompt_planner, motion_designer, editor, critic, vision_critic, publisher,
        film_asr_subtitle_extractor, film_ingestor, film_scene_vector_index,
        film_character_tracker, film_semantic_analyzer, film_story_analyzer,
        film_hook_selector, film_visual_hook_analyzer, film_teaser_hook, film_screenwriter, film_story_screenwriter_llm,
        film_clip_binder, semantic_film_clip_binder, film_director,
        film_rights_guard, film_qc_report, film_preview_review_loop,
    )
    from expression.voice.engine import voice_pipeline
    from expression.visual.engine import visual_pipeline

    graph = StateGraph(PipiState)

    registry: dict[str, Callable[[PipiState], PipiState]] = {
        "producer": producer.run,
        "scout": scout.run,
        "trend": trend.run,
        "researcher": researcher.run,
        "material_scout": material_scout.run,
        "asset_scout": asset_scout.run,
        "material_indexer": material_indexer.run,
        "visual_treatment": visual_treatment.run,
        "script_planner": script_planner.run,
        "screenwriter": screenwriter.run,
        "duo_conversation_planner": duo_conversation_planner.run,
        "script_editor": script_editor.run,
        "audience": audience.run,
        "hook_engineer": hook_engineer.run,
        "material_curator": material_curator.run,
        "material_backfill": material_backfill.run,
        "material_reindex": material_indexer.run,
        "material_recurator": material_curator.run,
        "director": director.run,
        "quality_repair": quality_repair.run,
        "motion_prompt_planner": motion_prompt_planner.run,
        "motion_designer": motion_designer.run,
        "voice": voice_pipeline,
        "visual": visual_pipeline,
        "editor": editor.run,
        "critic": critic.run,
        "vision_critic": vision_critic.run,
        "publisher": publisher.run,
        "film_asr_subtitle_extractor": film_asr_subtitle_extractor.run,
        "film_ingestor": film_ingestor.run,
        "film_scene_vector_index": film_scene_vector_index.run,
        "film_character_tracker": film_character_tracker.run,
        "film_semantic_analyzer": film_semantic_analyzer.run,
        "film_story_analyzer": film_story_analyzer.run,
        "film_hook_selector": film_hook_selector.run,
        "film_visual_hook_analyzer": film_visual_hook_analyzer.run,
        "film_teaser_hook": film_teaser_hook.run,
        "film_screenwriter": film_screenwriter.run,
        "film_story_screenwriter_llm": film_story_screenwriter_llm.run,
        "film_clip_binder": film_clip_binder.run,
        "semantic_film_clip_binder": semantic_film_clip_binder.run,
        "film_director": film_director.run,
        "film_rights_guard": film_rights_guard.run,
        "film_qc_report": film_qc_report.run,
        "film_preview_review_loop": film_preview_review_loop.run,
    }
    node_names = pipeline_node_sequence(config)
    unknown = [name for name in node_names if name not in registry]
    if unknown:
        raise ValueError(f"unknown pipeline nodes: {', '.join(unknown)}")

    for name in node_names:
        graph.add_node(name, _wrap(registry[name], name))

    previous = START
    for name in node_names:
        graph.add_edge(previous, name)
        previous = name
    graph.add_edge(previous, END)

    return graph


class Studio:
    """工作室主入口"""

    def __init__(self, project_root: Path | str = None):
        self.root = Path(project_root or Path.cwd()).resolve()
        self.config_dir = self.root / "config"
        self.data_dir = self.root / "data"
        self.runs_dir = self.data_dir / "runs"
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        self._base_studio_cfg = load_yaml(self.config_dir / "studio.yaml")
        self.studio_cfg = apply_pipeline_profile(self._base_studio_cfg)
        self.brand_cfg = load_yaml(self.config_dir / "brand.yaml")

    def set_profile(self, profile: str | None) -> dict:
        """Switch runtime profile without mutating the YAML baseline."""
        self.studio_cfg = apply_pipeline_profile(self._base_studio_cfg, profile)
        return self.studio_cfg

    def make_state(
        self,
        user_brief: str | None = None,
        platforms: list[str] | None = None,
        aspect: str | None = None,
        length: int | None = None,
        content_language: str | None = None,
        dialogue_mode: str | None = None,
    ) -> PipiState:
        language = str(content_language or "auto").lower().strip()
        if language not in {"auto", "zh", "en", "mixed"}:
            language = "auto"
        return PipiState(
            config=self.studio_cfg,
            brand=self.brand_cfg,
            user_brief=user_brief,
            target_platforms=platforms or self.studio_cfg["publishing"]["default_platforms"],
            target_aspect=aspect or self.studio_cfg["output"]["default_aspect"],
            target_length_seconds=length or self.studio_cfg["output"]["default_length_seconds"],
            content_language=language,
            dialogue_mode=dialogue_mode or self.studio_cfg["expression"]["default_mode"],
            dialogue_mode_locked=dialogue_mode is not None,
        )

    def run(self, state: PipiState | None = None, **brief_kwargs) -> PipiState:
        if state is None:
            state = self.make_state(**brief_kwargs)

        graph = build_graph(state.config).compile()
        # recursion_limit 设小一点，遇到死循环立刻报错而不是跑半天
        result_dict: dict[str, Any] = graph.invoke(
            state, config={"recursion_limit": 50},
        )
        result = PipiState.model_validate(result_dict)
        result.save_snapshot(self.data_dir)
        return result
