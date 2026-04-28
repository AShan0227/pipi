"""Researcher - 给编剧准备信息包

升级：从 KB 拉历史脉络 + 实体关系网，给编剧"老司机感"
"""
from __future__ import annotations

import json

from agents._helpers import call_llm_json, load_prompt, render_brand_block
from core.state import PipiState, ResearchPack
from kb.search import KBSearch


def run(state: PipiState) -> PipiState:
    if not state.selected_topic:
        return state

    topic = state.selected_topic
    sys_prompt = render_brand_block(state.brand) + "\n\n" + load_prompt("researcher/main.md")

    # 当前选题的原始素材
    primary_items = list(topic.source_items)[:3]
    related = [it for it in state.raw_items
               if any(k.lower() in (it.title or "").lower() for k in topic.keywords)
               and it.item_id not in {x.item_id for x in primary_items}][:5]
    items_json = [{
        "title": it.title, "url": it.url, "summary": (it.summary or "")[:600],
        "source": it.source, "metrics": it.metrics,
    } for it in (primary_items + related)]

    # KB 历史上下文
    kb_block = ""
    try:
        kb = KBSearch()
        kb_ctx = kb.for_topic(topic.title, topic.keywords or [topic.title])
        historical = kb_ctx["historical_items"][:8]
        used = kb_ctx["already_used_topics"][:5]
        entities = kb_ctx["entity_contexts"][:3]
        narratives = kb_ctx["active_narratives"][:5]

        if historical or used or entities or narratives:
            kb_block = "\n\n## 来自 KB 的历史脉络\n"
            if historical:
                kb_block += "\n### 相关旧闻 (近期)\n"
                for h in historical:
                    kb_block += f"- [{h.get('source')}] {h.get('title', '')}: {(h.get('summary') or '')[:200]}\n"
            if used:
                kb_block += "\n### ⚠️ 我们最近讲过的相关话题（避免重复）\n"
                for u in used:
                    kb_block += f"- {u.get('used_at')}: {u.get('topic_title')}\n"
            if entities:
                kb_block += "\n### 主角的关系网\n"
                for ec in entities:
                    e = ec.get("entity", {})
                    nbrs = ec.get("neighbors", [])
                    kb_block += f"- **{e.get('canonical_name')}** ({e.get('kind')}): {e.get('description', '')}\n"
                    for n in nbrs[:5]:
                        kb_block += f"  - {n.get('relation_type')} → {n.get('dst_name', '?')}: {n.get('note', '')}\n"
            if narratives:
                kb_block += "\n### 当前活跃故事线\n"
                for n in narratives:
                    kb_block += f"- **{n.get('name')}**: {n.get('summary', '')}\n"
    except Exception as e:
        state.add_error(agent="researcher", severity="warning",
                        message=f"KB 查询失败 (跳过): {e}")

    user_msg = f"""## 选题
{topic.title}

## 切入角度
{topic.angle}

## 相关原始信息
{json.dumps(items_json, ensure_ascii=False, indent=2)}
{kb_block}

请整理信息包（JSON 格式）。**特别注意**：
- 如果 KB 给了历史脉络，把"来龙去脉"写得有连续性
- 关联八卦多挖几条
- 反方观点必须有
"""

    pack_data, _ = call_llm_json(
        prompt=user_msg, system=sys_prompt,
        state=state, agent="researcher", tier="primary",
        max_tokens=4096, temperature=0.3,
    )

    pack = ResearchPack(
        topic_id=topic.topic_id,
        facts=pack_data.get("facts", []),
        quotes=pack_data.get("quotes", []),
        numbers=pack_data.get("numbers", []),
        backstory=pack_data.get("backstory", ""),
        related_drama=pack_data.get("related_drama", []),
        counter_views=pack_data.get("counter_views", []),
        screenshots=pack_data.get("screenshots_needed", []),
        screenshot_targets=pack_data.get("screenshot_targets", []),
        clip_search_queries=pack_data.get("clip_search_queries", []),
        animation_data=pack_data.get("animation_data", []),
    )
    state.research_pack = pack

    state.add_decision(
        agent="researcher",
        decision_type="research_pack",
        chosen={
            "facts_count": len(pack.facts),
            "drama_count": len(pack.related_drama),
            "kb_used": bool(kb_block),
            "video_suggestions": pack_data.get("video_clip_suggestions", []),
        },
    )
    return state
