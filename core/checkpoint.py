"""人在回路检查点 - 让用户在关键节点介入"""
from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel


class CheckpointAction(str, Enum):
    APPROVE = "approve"            # 通过，继续
    EDIT = "edit"                  # 修改后继续
    REGENERATE = "regenerate"      # 重新生成
    SKIP = "skip"                  # 跳过此阶段
    ABORT = "abort"                # 终止整个 run


CHECKPOINTS = [
    "topic_selected",      # 选题确定后
    "script_draft",        # 编剧出初稿后
    "hook_engineered",     # 埋点修订后
    "storyboard_ready",    # 导演分镜后
    "voice_ready",         # 配音完成后
    "render_ready",        # 成片后，发布前
]


class Checkpoint(BaseModel):
    """单次 checkpoint 请求"""
    name: str
    description: str
    payload: dict[str, Any]              # 要让用户审视的数据
    suggested_actions: list[CheckpointAction] = [
        CheckpointAction.APPROVE,
        CheckpointAction.EDIT,
        CheckpointAction.REGENERATE,
    ]


class CheckpointResponse(BaseModel):
    name: str
    action: CheckpointAction
    edits: dict[str, Any] | None = None
    note: str = ""


def is_enabled(checkpoint_name: str, config: dict) -> bool:
    """根据 studio.yaml 配置决定该 checkpoint 是否启用"""
    if not config.get("pipeline", {}).get("human_in_loop", False):
        return False
    enabled = config.get("pipeline", {}).get("checkpoints", [])
    return checkpoint_name in enabled
