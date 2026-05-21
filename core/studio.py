"""LangGraph 主编排 - Pipi 工作室的"项目管理"

Pipeline:
  scout → trend → researcher → material_scout → asset_scout → material_indexer → script_planner →
  screenwriter → script_editor → audience → hook_engineer → material_curator → material_backfill →
  material_reindex → material_recurator → director → quality_repair → voice → visual → editor → critic → publisher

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


def build_graph():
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
    )
    from expression.voice.engine import voice_pipeline
    from expression.visual.engine import visual_pipeline

    graph = StateGraph(PipiState)

    graph.add_node("producer", _wrap(producer.run, "producer"))
    graph.add_node("scout", _wrap(scout.run, "scout"))
    graph.add_node("trend", _wrap(trend.run, "trend"))
    graph.add_node("researcher", _wrap(researcher.run, "researcher"))
    graph.add_node("material_scout", _wrap(material_scout.run, "material_scout"))
    graph.add_node("asset_scout", _wrap(asset_scout.run, "asset_scout"))
    graph.add_node("material_indexer", _wrap(material_indexer.run, "material_indexer"))
    graph.add_node("visual_treatment", _wrap(visual_treatment.run, "visual_treatment"))
    graph.add_node("script_planner", _wrap(script_planner.run, "script_planner"))
    graph.add_node("screenwriter", _wrap(screenwriter.run, "screenwriter"))
    graph.add_node("duo_conversation_planner", _wrap(duo_conversation_planner.run, "duo_conversation_planner"))
    graph.add_node("script_editor", _wrap(script_editor.run, "script_editor"))
    graph.add_node("audience", _wrap(audience.run, "audience"))
    graph.add_node("hook_engineer", _wrap(hook_engineer.run, "hook_engineer"))
    graph.add_node("material_curator", _wrap(material_curator.run, "material_curator"))
    graph.add_node("material_backfill", _wrap(material_backfill.run, "material_backfill"))
    graph.add_node("material_reindex", _wrap(material_indexer.run, "material_reindex"))
    graph.add_node("material_recurator", _wrap(material_curator.run, "material_recurator"))
    graph.add_node("director", _wrap(director.run, "director"))
    graph.add_node("quality_repair", _wrap(quality_repair.run, "quality_repair"))
    graph.add_node("motion_prompt_planner", _wrap(motion_prompt_planner.run, "motion_prompt_planner"))
    graph.add_node("motion_designer", _wrap(motion_designer.run, "motion_designer"))
    graph.add_node("voice", _wrap(voice_pipeline, "voice"))
    graph.add_node("visual", _wrap(visual_pipeline, "visual"))
    graph.add_node("editor", _wrap(editor.run, "editor"))
    graph.add_node("critic", _wrap(critic.run, "critic"))
    graph.add_node("vision_critic", _wrap(vision_critic.run, "vision_critic"))
    graph.add_node("publisher", _wrap(publisher.run, "publisher"))

    # 线性流（去掉死循环风险）
    graph.add_edge(START, "producer")
    graph.add_edge("producer", "scout")
    graph.add_edge("scout", "trend")
    graph.add_edge("trend", "researcher")
    graph.add_edge("researcher", "material_scout")
    graph.add_edge("material_scout", "asset_scout")
    graph.add_edge("asset_scout", "material_indexer")
    graph.add_edge("material_indexer", "visual_treatment")
    graph.add_edge("visual_treatment", "script_planner")
    graph.add_edge("script_planner", "screenwriter")
    graph.add_edge("screenwriter", "duo_conversation_planner")
    graph.add_edge("duo_conversation_planner", "script_editor")
    graph.add_edge("script_editor", "audience")
    graph.add_edge("audience", "hook_engineer")
    graph.add_edge("hook_engineer", "material_curator")
    graph.add_edge("material_curator", "material_backfill")
    graph.add_edge("material_backfill", "material_reindex")
    graph.add_edge("material_reindex", "material_recurator")
    graph.add_edge("material_recurator", "director")
    graph.add_edge("director", "quality_repair")
    graph.add_edge("quality_repair", "motion_prompt_planner")
    graph.add_edge("motion_prompt_planner", "motion_designer")
    graph.add_edge("motion_designer", "voice")
    graph.add_edge("voice", "visual")
    graph.add_edge("visual", "editor")
    graph.add_edge("editor", "critic")
    graph.add_edge("critic", "vision_critic")
    graph.add_edge("vision_critic", "publisher")
    graph.add_edge("publisher", END)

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

        graph = build_graph().compile()
        # recursion_limit 设小一点，遇到死循环立刻报错而不是跑半天
        result_dict: dict[str, Any] = graph.invoke(
            state, config={"recursion_limit": 50},
        )
        result = PipiState.model_validate(result_dict)
        result.save_snapshot(self.data_dir)
        return result
