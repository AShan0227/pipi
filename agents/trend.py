"""Trend Analyst - 给候选打分 + 选 top N

升级：用 KB 的 is_topic_recent 过滤近期讲过的话题
"""
from __future__ import annotations

import json

from agents._helpers import call_llm_json, load_prompt, render_brand_block
from core.state import PipiState, Topic, TopicScore


def _to_brief(items: list, limit: int = 50) -> list[dict]:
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


def _filter_recent_dups(candidates: list[Topic]) -> list[Topic]:
    """从 KB 查最近讲过的，过滤掉相似话题"""
    try:
        from kb.store import get_store
        store = get_store()
        kept: list[Topic] = []
        for t in candidates:
            keys = t.keywords or [t.title]
            if store.is_topic_recent(keys, days=7):
                continue
            kept.append(t)
        return kept
    except Exception:
        return candidates


def run(state: PipiState) -> PipiState:
    if not state.raw_items:
        return state

    brief = _to_brief(state.raw_items, limit=80)
    weights = state.config.get("selection", {}).get("weights", {})
    topics_per_run = state.config.get("selection", {}).get("topics_per_run", 3)

    system = render_brand_block(state.brand) + "\n\n" + load_prompt("trend/scoring.md")
    user_brief_block = ""
    if state.user_brief:
        user_brief_block = f"\n## 用户今日 brief（强约束）\n{state.user_brief}\n\n→ 不符合 brief 的 item，total 一律降到 0.3 以下；符合的可放大 1.5x。\n"

    user_msg = f"""## 评分权重 (用于计算 total)
{json.dumps(weights, ensure_ascii=False)}
{user_brief_block}
## 候选项 (item_id 必须保持原值)
{json.dumps(brief, ensure_ascii=False)}

⚠️ 必须只挑 AI 圈相关 item（人物/公司/产品/事件/争议/融资），过滤所有非 AI 内容。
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
        # 关键词从标题 + summary 抽
        kws = item.title.split()[:5]
        for w in (item.summary or "").split()[:5]:
            if w not in kws:
                kws.append(w)
        candidates.append(Topic(
            title=item.title,
            angle=s.get("angle", ""),
            category=s.get("category", ""),
            source_items=[item],
            score=topic_score,
            why_now=s.get("why_now", ""),
            keywords=kws,
        ))

    # 过滤已讲过的
    pre_count = len(candidates)
    candidates = _filter_recent_dups(candidates)
    if pre_count != len(candidates):
        state.add_decision(
            agent="trend",
            decision_type="filter_recent_dups",
            chosen={"before": pre_count, "after": len(candidates)},
        )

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
