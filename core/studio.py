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


# ============== 节点函数（agent 调用包装）==============
# 实际逻辑在 agents/ 包里，这里只做 import + 包装成 LangGraph 节点

def _wrap(agent_callable: Callable[[PipiState], PipiState], phase: str):
    """把 agent 调用包装成 LangGraph 节点函数

    LangGraph 期望节点接收 state dict 并返回 state 更新（dict）。
    我们用 PipiState 作为 schema，节点函数返回完整或部分状态。
    """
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
    """构建主 pipeline 图"""
    # 延迟导入，避免循环依赖
    from agents import (
        producer, scout, trend, researcher, screenwriter,
        audience, hook_engineer, director, editor, critic, publisher,
    )
    from expression.voice.engine import voice_pipeline
    from expression.visual.engine import visual_pipeline

    graph = StateGraph(PipiState)

    # 节点
    graph.add_node("producer", _wrap(producer.run, "producer"))
    graph.add_node("scout", _wrap(scout.run, "scout"))
    graph.add_node("trend", _wrap(trend.run, "trend"))
    graph.add_node("researcher", _wrap(researcher.run, "researcher"))
    graph.add_node("screenwriter", _wrap(screenwriter.run, "screenwriter"))
    graph.add_node("audience", _wrap(audience.run, "audience"))
    graph.add_node("hook_engineer", _wrap(hook_engineer.run, "hook_engineer"))
    graph.add_node("director", _wrap(director.run, "director"))
    graph.add_node("voice", _wrap(voice_pipeline, "voice"))
    graph.add_node("visual", _wrap(visual_pipeline, "visual"))
    graph.add_node("editor", _wrap(editor.run, "editor"))
    graph.add_node("critic", _wrap(critic.run, "critic"))
    graph.add_node("publisher", _wrap(publisher.run, "publisher"))

    # 边
    graph.add_edge(START, "producer")
    graph.add_edge("producer", "scout")
    graph.add_edge("scout", "trend")
    graph.add_edge("trend", "researcher")
    graph.add_edge("researcher", "screenwriter")
    graph.add_edge("screenwriter", "audience")
    graph.add_edge("audience", "hook_engineer")

    # 埋点-观众迭代回路（可选条件分支）
    def needs_more_iteration(state: PipiState) -> str:
        max_iter = state.config.get("audience_simulation", {}).get("iterations", 2)
        # 简单：以 hook_edits 数量近似迭代次数
        if len(state.hook_edits) < max_iter * 3:
            return "audience"
        return "director"

    graph.add_conditional_edges(
        "hook_engineer",
        needs_more_iteration,
        {"audience": "audience", "director": "director"},
    )

    graph.add_edge("director", "voice")
    graph.add_edge("voice", "visual")
    graph.add_edge("visual", "editor")
    graph.add_edge("editor", "critic")

    # critic 可以打回重剪
    def critic_decision(state: PipiState) -> str:
        if state.render_output is None:
            return END
        # 简化：critic 不通过则 abort（实际可加重剪逻辑）
        return "publisher"

    graph.add_conditional_edges(
        "critic",
        critic_decision,
        {"publisher": "publisher", END: END},
    )
    graph.add_edge("publisher", END)

    return graph


# ============== Studio 高层 API ==============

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
        """跑一次完整 pipeline"""
        if state is None:
            state = self.make_state(**brief_kwargs)

        graph = build_graph().compile()
        result_dict: dict[str, Any] = graph.invoke(state)
        result = PipiState.model_validate(result_dict)

        # 落地最终快照
        result.save_snapshot(self.data_dir)
        return result
