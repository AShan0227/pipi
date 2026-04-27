"""Trend Analyst - 给候选打分 + 选 top N"""
from __future__ import annotations

import json

from agents._helpers import call_llm_json, load_prompt, render_brand_block
from core.state import PipiState, Topic, TopicScore


def _to_brief(items: list, limit: int = 50) -> list[dict]:
    """传给 LLM 的精简列表"""
    out = []
    for it in items[:limit]:
        out.append({
            "item_id": it.item_id,
            "source": it.source,
            "title": it.title,
            "summary": (it.summary or "")[:300],
            "url": it.url,
            "published_at": it.published_at.isoformat() if it.published_at else None,
            "metrics": it.metrics,
        })
    return out


def run(state: PipiState) -> PipiState:
    if not state.raw_items:
        return state

    brief = _to_brief(state.raw_items, limit=80)
    weights = state.config.get("selection", {}).get("weights", {})
    topics_per_run = state.config.get("selection", {}).get("topics_per_run", 3)

    system = render_brand_block(state.brand) + "\n\n" + load_prompt("trend/scoring.md")
    user_msg = f"""## 评分权重 (用于计算 total)
{json.dumps(weights, ensure_ascii=False)}

## 候选项 (item_id 必须保持原值)
{json.dumps(brief, ensure_ascii=False)}

请输出 JSON 数组，与输入条数相同。
"""

    scored, _ = call_llm_json(
        prompt=user_msg, system=system,
        state=state, agent="trend", tier="primary",
        max_tokens=8192, temperature=0.3,
    )

    by_id = {it.item_id: it for it in state.raw_items}
    candidates: list[Topic] = []
    for s in scored:
        item_id = s.get("item_id")
        item = by_id.get(item_id)
        if not item:
            continue
        score_data = s.get("score", {})
        topic_score = TopicScore(**{k: float(score_data.get(k, 0.0)) for k in (
            "novelty", "impact", "controversy", "info_density", "fun_potential", "total"
        )})
        candidates.append(Topic(
            title=item.title,
            angle=s.get("angle", ""),
            category=s.get("category", ""),
            source_items=[item],
            score=topic_score,
            why_now=s.get("why_now", ""),
            keywords=item.title.split()[:5],
        ))

    candidates.sort(key=lambda t: t.score.total, reverse=True)
    top = candidates[:topics_per_run * 3]
    state.candidate_topics = top

    if top:
        state.selected_topic = top[0]
        state.add_decision(
            agent="trend",
            decision_type="select_topic",
            chosen=state.selected_topic.title,
            alternatives=[t.title for t in top[1:5]],
            rationale=state.selected_topic.why_now,
            confidence=state.selected_topic.score.total,
        )
    return state
