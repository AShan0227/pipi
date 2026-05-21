"""Quality repair agent - deterministic fixes before rendering."""
from __future__ import annotations

import json
from pathlib import Path

from core.state import PipiState
from quality.repair_loop import repair_state


def run(state: PipiState) -> PipiState:
    state, report = repair_state(state)
    data_dir = state.config.get("data_dir", "./data") if isinstance(state.config, dict) else "./data"
    try:
        run_dir = state.to_run_dir(Path(data_dir))
        (run_dir / "quality_repair_report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception:
        pass
    state.add_decision(
        agent="quality_repair",
        decision_type="pre_render_repair",
        chosen=report,
        rationale="在 voice/visual 渲染前根据 scorecard 做保守修复，减少丑卡片、过长镜头和素材主线缺失。",
        confidence=0.78 if report.get("actions") else 0.55,
    )
    return state
