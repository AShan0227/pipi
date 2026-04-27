"""Researcher - 给编剧准备信息包"""
from __future__ import annotations

import json

from agents._helpers import call_llm_json, load_prompt, render_brand_block
from core.state import PipiState, ResearchPack


def run(state: PipiState) -> PipiState:
    if not state.selected_topic:
        return state

    topic = state.selected_topic
    sys_prompt = render_brand_block(state.brand) + "\n\n" + load_prompt("researcher/main.md")

    primary_items = [it for it in topic.source_items][:3]
    related = [it for it in state.raw_items
               if any(k.lower() in (it.title or "").lower() for k in topic.keywords)
               and it.item_id not in {x.item_id for x in primary_items}][:5]

    items_json = [{
        "title": it.title, "url": it.url, "summary": (it.summary or "")[:600],
        "source": it.source, "metrics": it.metrics,
    } for it in (primary_items + related)]

    user_msg = f"""## 选题
{topic.title}

## 切入角度
{topic.angle}

## 相关原始信息
{json.dumps(items_json, ensure_ascii=False, indent=2)}

请整理信息包（JSON 格式）。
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
    )
    state.research_pack = pack

    # 视频片段建议先存 raw - 后面 visual 阶段去 yt-dlp 实际抓
    state.add_decision(
        agent="researcher",
        decision_type="research_pack",
        chosen={
            "facts_count": len(pack.facts),
            "drama_count": len(pack.related_drama),
            "video_suggestions": pack_data.get("video_clip_suggestions", []),
        },
    )
    return state
