"""Pipi 核心编排层.

Keep lightweight state imports available without importing the full LangGraph
runtime. Studio orchestration is loaded lazily so schema-only utilities and
tests do not require every pipeline dependency to be installed first.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from core.checkpoint import Checkpoint, CheckpointAction
from core.state import Decision, PipiState, Script, Storyboard, Topic

if TYPE_CHECKING:
    from core.studio import Studio, build_graph

__all__ = [
    "PipiState",
    "Topic",
    "Script",
    "Storyboard",
    "Decision",
    "Studio",
    "build_graph",
    "Checkpoint",
    "CheckpointAction",
]


def __getattr__(name: str):
    if name in {"Studio", "build_graph"}:
        from core.studio import Studio, build_graph

        return {"Studio": Studio, "build_graph": build_graph}[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
