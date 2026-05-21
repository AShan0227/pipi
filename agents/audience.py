"""Audience Simulator - 多人格预测评论"""
from __future__ import annotations

import json
import os
from concurrent.futures import ThreadPoolExecutor, TimeoutError, as_completed
from pathlib import Path

import yaml

from agents._helpers import call_llm_json, load_prompt, render_brand_block
from core.quality_guards import ensure_audience_predictions
from core.state import CommentPrediction, PipiState


def _load_personas() -> list[dict]:
    p = Path("./config/personas.yaml")
    if not p.exists():
        return []
    return yaml.safe_load(p.read_text(encoding="utf-8")).get("personas", [])


def _format_script(state: PipiState) -> str:
    if not state.final_script:
        return ""
    lines = [f"标题: {state.final_script.title}", f"钩子: {state.final_script.hook}"]
    for s in state.final_script.segments:
        speaker = f"[{s.speaker.value}] " if state.dialogue_mode == "duo" else ""
        lines.append(f"({s.seg_id}) {speaker}{s.text}")
    return "\n".join(lines)


def _simulate_one(persona: dict, script_text: str, state: PipiState) -> list[CommentPrediction]:
    persona_block = f"""- id: {persona['id']}
- name: {persona['name']}
- background: {persona['background']}
- cares about: {persona.get('cares_about', [])}
- triggers: {persona.get('triggers', [])}
- comment style: {persona.get('comment_style', '')}
- examples:
{chr(10).join('  - ' + e for e in persona.get('examples', []))}
"""
    sys_prompt = (
        render_brand_block(state.brand)
        + "\n\n"
        + load_prompt("audience/simulate.md").replace(
            "{persona_block}", persona_block
        ).replace(
            "{script_text}", script_text
        )
    )
    data, _ = call_llm_json(
        prompt="请输出 JSON 数组（你最可能写的 3-5 条评论）。",
        system=sys_prompt,
        state=state, agent=f"audience:{persona['id']}", tier="fast",
        max_tokens=2048, temperature=0.9,
    )
    if isinstance(data, dict):
        data = data.get("predictions") or data.get("comments") or []
    out: list[CommentPrediction] = []
    valid_sentiments = {"positive", "negative", "neutral", "controversial"}
    for c in data:
        if not isinstance(c, dict):
            continue
        sentiment = c.get("sentiment", "neutral")
        if sentiment not in valid_sentiments:
            sentiment = "neutral"
        out.append(CommentPrediction(
            persona_id=persona["id"],
            segment_id=c.get("segment_id"),
            comment_text=c.get("comment_text", ""),
            sentiment=sentiment,
            likelihood=float(c.get("likelihood", 0.5)),
            discussion_potential=float(c.get("discussion_potential", 0.5)),
        ))
    return out


def run(state: PipiState) -> PipiState:
    if not state.final_script:
        return state
    cfg = ((state.config or {}).get("audience_simulation", {}) or {})
    if cfg.get("enabled") is False:
        state.add_decision(
            agent="audience",
            decision_type="audience_simulation_skipped",
            chosen={"reason": "disabled"},
            confidence=0.8,
        )
        return state

    personas = _load_personas()
    if not personas:
        return state

    script_text = _format_script(state)
    all_predictions: list[CommentPrediction] = []
    timeout_seconds = float(os.getenv("PIPI_AUDIENCE_TIMEOUT_SECONDS", "45"))
    with ThreadPoolExecutor(max_workers=min(5, len(personas))) as pool:
        futures = {
            pool.submit(_simulate_one, p, script_text, state): p["id"] for p in personas
        }
        try:
            completed = as_completed(futures, timeout=timeout_seconds)
            for fut in completed:
                try:
                    all_predictions.extend(fut.result())
                except Exception as e:
                    state.add_error(
                        agent="audience",
                        message=f"persona {futures[fut]} 失败: {e}",
                        severity="warning",
                    )
        except TimeoutError:
            pending = [pid for fut, pid in futures.items() if not fut.done()]
            for fut in futures:
                fut.cancel()
            state.add_error(
                agent="audience",
                message=f"评论预测超时 {timeout_seconds:.0f}s，跳过未完成 persona: {pending[:5]}",
                severity="warning",
            )

    state.audience_predictions = all_predictions
    ensure_audience_predictions(state)
    if all_predictions:
        state.add_decision(
            agent="audience",
            decision_type="comment_predictions",
            chosen={
                "total_predictions": len(state.audience_predictions),
                "high_potential": sum(1 for p in state.audience_predictions if p.discussion_potential > 0.7),
            },
        )
    return state
