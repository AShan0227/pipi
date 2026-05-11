"""Trend Analyst - 给候选打分 + 选 top N

升级：用 KB 的 is_topic_recent 过滤近期讲过的话题
"""
from __future__ import annotations

import json
import re
from typing import Any

from agents._helpers import call_llm_json, load_prompt, render_brand_block
from agents.fallbacks import fallback_json
from core.news_filters import authority_score, domain_for_url, item_priority, parse_target_date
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


def _wants_daily_digest(text: str | None) -> bool:
    if not text:
        return False
    return bool(re.search(r"(大事|汇总|盘点|当日|当天|昨日|昨天|\b\d{4}[-/.]\d{1,2}[-/.]\d{1,2}\b|(?<!\d)\d{4}(?!\d))", text))


def _topic_keywords_from_items(items) -> list[str]:
    words: list[str] = []
    for item in items:
        for token in re.findall(r"[A-Za-z][A-Za-z0-9+.-]{2,}|[\u4e00-\u9fff]{2,}", f"{item.title} {item.summary or ''}"):
            if token not in words:
                words.append(token)
            if len(words) >= 12:
                return words
    return words


def _daily_digest_topic(state: PipiState) -> Topic | None:
    if not _wants_daily_digest(state.user_brief) or len(state.raw_items) < 3:
        return None
    target = parse_target_date(state.user_brief)
    ranked = sorted(state.raw_items, key=lambda item: item_priority(item, target), reverse=True)
    picked = []
    seen_domains: set[str] = set()
    seen_titles: set[str] = set()
    for item in ranked:
        if item_priority(item, target) <= 0:
            continue
        domain = domain_for_url(item.url) or item.source
        title_key = re.sub(r"\W+", "", item.title.lower())[:80]
        if title_key in seen_titles:
            continue
        # 汇总片需要多源，不让 GitHub repo 一把梭。
        if item.source == "github_trending" and sum(1 for it in picked if it.source == "github_trending") >= 2:
            continue
        if domain in seen_domains and len(picked) < 4:
            continue
        picked.append(item)
        seen_domains.add(domain)
        seen_titles.add(title_key)
        if len(picked) >= 6:
            break
    if len(picked) < 3:
        return None

    target_label = target.isoformat() if target else "今日"
    lead = "、".join(item.title.split(":")[0][:18] for item in picked[:3])
    score = TopicScore(
        novelty=0.9,
        impact=0.88,
        controversy=0.72,
        info_density=0.92,
        fun_potential=0.7,
        total=0.995,
    )
    return Topic(
        title=f"{target_label} AI 大事汇总：{lead}",
        angle="不是单点仓库热度，而是把当天最有信号量的模型、Agent、监管、基础设施和社区事件放在一起讲清楚。",
        category="daily_digest",
        source_items=picked,
        score=score,
        why_now=f"用户明确要求 {target_label} AI 大事，需要多源汇总而不是单条项目新闻。",
        keywords=_topic_keywords_from_items(picked),
    )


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


def _coerce_scored_items(data: Any) -> list[dict]:
    if isinstance(data, dict):
        for key in ("scores", "items", "scored", "results", "topics", "data", "rankings", "scored_items", "item_scores"):
            value = data.get(key)
            if isinstance(value, list):
                data = value
                break
        else:
            keyed_items: list[dict] = []
            for item_id, value in data.items():
                if isinstance(value, dict):
                    item = dict(value)
                    item.setdefault("item_id", str(item_id))
                    keyed_items.append(item)
            if keyed_items:
                data = keyed_items
    if not isinstance(data, list):
        return []

    out: list[dict] = []
    for item in data:
        if isinstance(item, str):
            try:
                item = json.loads(item, strict=False)
            except json.JSONDecodeError:
                continue
        if isinstance(item, dict):
            out.append(item)
    return out


def run(state: PipiState) -> PipiState:
    if not state.raw_items:
        return state

    trend_limit = int(state.config.get("selection", {}).get("trend_candidate_limit", 32))
    target_date = parse_target_date(state.user_brief)
    sorted_items = sorted(state.raw_items, key=lambda item: item_priority(item, target_date), reverse=True)
    selection_cfg = state.config.get("selection", {}) or {}
    digest = _daily_digest_topic(state)
    if digest and bool(selection_cfg.get("daily_digest_skip_llm", True)):
        state.candidate_topics = [digest]
        state.selected_topic = digest
        state.add_decision(
            agent="trend",
            decision_type="daily_digest_select",
            chosen={
                "title": digest.title,
                "sources": [it.title for it in digest.source_items],
                "skip_llm": True,
            },
            rationale="用户明确要求大事/汇总，直接用多源确定性选题，避免 LLM 打分超时影响正式跑片。",
            confidence=digest.score.total,
        )
        return state
    brief = _to_brief(sorted_items, limit=trend_limit)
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
请输出严格 JSON 对象，不要解释，不要 markdown：
{{"scores": [{{"item_id": "...", "score": {{"novelty": 0.1, "impact": 0.1, "controversy": 0.1, "info_density": 0.1, "fun_potential": 0.1, "total": 0.1}}, "why_now": "...", "angle": "...", "category": "paper"}}]}}
scores 与输入候选同顺序、同 item_id。
"""

    scored, _ = call_llm_json(
        prompt=user_msg, system=system,
        state=state, agent="trend", tier="primary",
        max_tokens=4096, temperature=0.3,
    )
    scored_items = _coerce_scored_items(scored)
    if not scored_items:
        state.add_decision(
            agent="trend",
            decision_type="trend_recovered",
            chosen={"reason": "invalid_llm_score_payload", "fallback": "deterministic"},
            confidence=0.55,
        )
        scored_items = fallback_json(
            "trend",
            state,
            ValueError(f"invalid scored payload: {type(scored).__name__}"),
        ) or []

    by_id = {it.item_id: it for it in state.raw_items}
    candidates: list[Topic] = []
    for s in scored_items:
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
        adjusted_total = float(topic_score.total)
        source_priority = item_priority(item, target_date)
        adjusted_total = max(adjusted_total, source_priority)
        if _wants_daily_digest(state.user_brief) and item.source == "github_trending":
            adjusted_total = min(adjusted_total, 0.76)
        if authority_score(item) > 0.7:
            adjusted_total = min(0.96, adjusted_total + 0.08)
        topic_score.total = round(min(0.98, adjusted_total), 3)
        candidates.append(Topic(
            title=item.title,
            angle=s.get("angle", ""),
            category=s.get("category", ""),
            source_items=[item],
            score=topic_score,
            why_now=s.get("why_now", ""),
            keywords=kws,
        ))

    if not candidates:
        state.add_decision(
            agent="trend",
            decision_type="trend_recovered",
            chosen={"reason": "no_llm_item_id_matched_raw_items", "fallback": "deterministic"},
            confidence=0.55,
        )
        for s in fallback_json(
            "trend",
            state,
            ValueError("no scored item matched raw_items"),
        ) or []:
            item = by_id.get(s.get("item_id"))
            if not item:
                continue
            score_data = s.get("score", {})
            topic_score = TopicScore(**{k: float(score_data.get(k, 0.0)) for k in (
                "novelty", "impact", "controversy", "info_density", "fun_potential", "total"
            )})
            kws = item.title.split()[:5]
            for w in (item.summary or "").split()[:5]:
                if w not in kws:
                    kws.append(w)
            adjusted_total = max(float(topic_score.total), item_priority(item, target_date))
            if _wants_daily_digest(state.user_brief) and item.source == "github_trending":
                adjusted_total = min(adjusted_total, 0.76)
            topic_score.total = round(min(0.98, adjusted_total), 3)
            candidates.append(Topic(
                title=item.title,
                angle=s.get("angle", ""),
                category=s.get("category", ""),
                source_items=[item],
                score=topic_score,
                why_now=s.get("why_now", ""),
                keywords=kws,
            ))

    digest = digest or _daily_digest_topic(state)
    if digest:
        candidates.append(digest)
        state.add_decision(
            agent="trend",
            decision_type="daily_digest_candidate",
            chosen={
                "title": digest.title,
                "sources": [it.title for it in digest.source_items],
            },
            rationale="用户 brief 要求大事/汇总，加入多源汇总选题，避免单仓库热度劫持。",
            confidence=digest.score.total,
        )

    # 过滤已讲过的；但不能把整条链路过滤到无选题。
    pre_filter_candidates = list(candidates)
    pre_count = len(pre_filter_candidates)
    candidates = _filter_recent_dups(pre_filter_candidates)
    if pre_count != len(candidates):
        state.add_decision(
            agent="trend",
            decision_type="filter_recent_dups",
            chosen={"before": pre_count, "after": len(candidates)},
        )
    if pre_filter_candidates and not candidates:
        candidates = pre_filter_candidates
        state.add_decision(
            agent="trend",
            decision_type="restore_all_filtered_candidates",
            chosen={"restored": len(candidates)},
            rationale="近期去重过滤掉了所有候选，保留原候选以保证完整产片链路可继续。",
            confidence=0.45,
        )
    if digest and all(t.topic_id != digest.topic_id for t in candidates):
        candidates.append(digest)
        state.add_decision(
            agent="trend",
            decision_type="restore_daily_digest",
            chosen=digest.title,
            rationale="用户明确要求大事/汇总，daily_digest 不应被近期去重误伤。",
            confidence=digest.score.total,
        )

    candidates.sort(key=lambda t: t.score.total, reverse=True)
    if digest:
        top_pool = [digest] + [
            topic for topic in candidates
            if topic.topic_id != digest.topic_id and topic.category != "daily_digest"
        ]
    else:
        top_pool = candidates
    top = top_pool[:topics_per_run * 3]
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
