"""决策追溯 - 反馈层基础

每条视频发布后，从抖音抓真实指标 (3s 完播/总完播/点赞/评论/分享/收藏)，
对照 state.decisions，可定位到"哪个 agent 的哪个决策导致了哪个指标偏差"，
为下条视频自动调整权重。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core.state import Decision, PipiState


def export_trace(state: PipiState, out_dir: Path) -> Path:
    """导出整条决策链 + 关联到的产物路径，供后续反馈分析"""
    out_dir.mkdir(parents=True, exist_ok=True)
    trace_path = out_dir / "decision_trace.json"

    by_agent: dict[str, list[dict]] = {}
    for d in state.decisions:
        by_agent.setdefault(d.agent, []).append(d.model_dump(mode="json"))

    payload: dict[str, Any] = {
        "run_id": state.run_id,
        "started_at": state.started_at.isoformat(),
        "phase_history": state.phase_history,
        "decisions_by_agent": by_agent,
        "topic": state.selected_topic.model_dump(mode="json") if state.selected_topic else None,
        "script_id": state.final_script.script_id if state.final_script else None,
        "storyboard_id": state.storyboard.storyboard_id if state.storyboard else None,
        "render": state.render_output.model_dump(mode="json") if state.render_output else None,
        "publish": [r.model_dump(mode="json") for r in state.publish_records],
        "costs": [c.model_dump(mode="json") for c in state.costs],
        "errors": [e.model_dump(mode="json") for e in state.errors],
        "predictions": [p.model_dump(mode="json") for p in state.audience_predictions],
        "hook_edits": [h.model_dump(mode="json") for h in state.hook_edits],
    }

    trace_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2))
    return trace_path


def load_trace(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def find_decision(trace: dict, agent: str, decision_type: str) -> Decision | None:
    """根据 agent + 类型查决策（反馈层用）"""
    for d in trace.get("decisions_by_agent", {}).get(agent, []):
        if d.get("decision_type") == decision_type:
            return Decision.model_validate(d)
    return None
