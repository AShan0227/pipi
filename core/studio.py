"""LangGraph 主编排 - Pipi 工作室的"项目管理"

Pipeline:
  scout → trend → researcher → screenwriter →
  audience → hook_engineer → director →
  voice → visual → editor → critic → publisher

每个节点是一个 agent。状态在节点之间流动 (PipiState)。
关键节点支持 checkpoint，可暂停等用户输入。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

import yaml
from langgraph.graph import END, START, StateGraph

from core.state import PipiState, utcnow


def load_yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def load_config(config_dir: Path) -> tuple[dict, dict]:
    studio = load_yaml(config_dir / "studio.yaml")
    brand = load_yaml(config_dir / "brand.yaml")
    return studio, brand


def _wrap(agent_callable: Callable[[PipiState], PipiState], phase: str):
    def node(state: PipiState) -> dict:
        state.transition(phase)
        try:
            updated = agent_callable(state)
            if updated is None:
                updated = state
            return updated.model_dump()
        except Exception as e:
            import traceback
            state.add_error(
                agent=phase,
                severity="error",
                message=str(e),
                traceback=traceback.format_exc(),
            )
            return state.model_dump()

    return node


def build_graph() -> StateGraph:
    """构建主 pipeline 图

    简化版：取消 audience↔hook_engineer 自循环（容易 langgraph 死循环），
    改成单次走完。如果未来想多轮迭代，在 hook_engineer 内部多次调用 audience。
    """
    from agents import (
        producer, scout, trend, researcher, visual_treatment, screenwriter,
        audience, hook_engineer, director, editor, critic, vision_critic, publisher,
    )
    from expression.voice.engine import voice_pipeline
    from expression.visual.engine import visual_pipeline

    graph = StateGraph(PipiState)

    graph.add_node("producer", _wrap(producer.run, "producer"))
    graph.add_node("scout", _wrap(scout.run, "scout"))
    graph.add_node("trend", _wrap(trend.run, "trend"))
    graph.add_node("researcher", _wrap(researcher.run, "researcher"))
    graph.add_node("visual_treatment", _wrap(visual_treatment.run, "visual_treatment"))
    graph.add_node("screenwriter", _wrap(screenwriter.run, "screenwriter"))
    graph.add_node("audience", _wrap(audience.run, "audience"))
    graph.add_node("hook_engineer", _wrap(hook_engineer.run, "hook_engineer"))
    graph.add_node("director", _wrap(director.run, "director"))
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
    graph.add_edge("researcher", "visual_treatment")
    graph.add_edge("visual_treatment", "screenwriter")
    graph.add_edge("screenwriter", "audience")
    graph.add_edge("audience", "hook_engineer")
    graph.add_edge("hook_engineer", "director")
    graph.add_edge("director", "voice")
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
        self.studio_cfg, self.brand_cfg = load_config(self.config_dir)

    def make_state(
        self,
        user_brief: str | None = None,
        platforms: list[str] | None = None,
        aspect: str | None = None,
        length: int | None = None,
        dialogue_mode: str | None = None,
    ) -> PipiState:
        return PipiState(
            config=self.studio_cfg,
            brand=self.brand_cfg,
            user_brief=user_brief,
            target_platforms=platforms or self.studio_cfg["publishing"]["default_platforms"],
            target_aspect=aspect or self.studio_cfg["output"]["default_aspect"],
            target_length_seconds=length or self.studio_cfg["output"]["default_length_seconds"],
            dialogue_mode=dialogue_mode or self.studio_cfg["expression"]["default_mode"],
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
