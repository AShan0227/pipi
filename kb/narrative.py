"""故事线追踪 - 把分散事件串成连续叙事"""
from __future__ import annotations

import json
from datetime import datetime

from apis.llm import get_llm
from kb.store import get_store


SUMMARY_PROMPT = """你是 AI 圈资深编辑。根据最近几天的新闻+实体动态，归纳出**3-7 条正在演进的故事线**。

每条故事线：
- name: 用一个吸引眼球的短标题（≤ 12 字）
- summary: 100-200 字概述这条线的来龙去脉
- key_entities: 主要参与方
- recent_events: 关键事件按时间倒序
- narrative_arc: 叙事张力点（冲突/悬念/可讨论度）

只输出值得做视频的故事线（其他过滤掉）。
"""


def build_briefing(days: int = 3, max_items: int = 50) -> dict:
    """每日上午跑一次 - 总结当下故事线"""
    store = get_store()
    hot_people = store.hot_entities("person", days=days, limit=15)
    hot_co = store.hot_entities("company", days=days, limit=15)
    hot_prod = store.hot_entities("product", days=days, limit=15)
    recent = store.recent_items(hours=days * 24, limit=max_items)

    if not recent:
        return {"narratives": [], "hot_entities": {}, "items_count": 0}

    payload = {
        "hot_entities": {
            "people": [{"name": e["canonical_name"], "mentions": e["mentions_count"]} for e in hot_people],
            "companies": [{"name": e["canonical_name"], "mentions": e["mentions_count"]} for e in hot_co],
            "products": [{"name": e["canonical_name"], "mentions": e["mentions_count"]} for e in hot_prod],
        },
        "items": [
            {
                "title": r["title"],
                "url": r["url"],
                "summary": (r["summary"] or "")[:300],
                "source": r["source"],
                "published": r["published_at"],
            }
            for r in recent[:max_items]
        ],
    }

    llm = get_llm("primary")
    try:
        data, _ = llm.chat_json(
            messages=json.dumps(payload, ensure_ascii=False),
            system=SUMMARY_PROMPT,
            temperature=0.4,
            max_tokens=4096,
        )
    except Exception as e:
        return {"narratives": [], "error": str(e)}

    narratives = data.get("narratives") if isinstance(data, dict) else []
    if isinstance(data, list):
        narratives = data

    # 写入 narratives 表
    for n in narratives or []:
        if not n.get("name"):
            continue
        store.upsert_narrative(
            name=n["name"],
            summary=n.get("summary", ""),
            started_at=n.get("started_at"),
        )

    # 写一份 markdown briefing
    out_path = _write_markdown(narratives or [], payload["hot_entities"])

    return {
        "narratives": narratives,
        "hot_entities": payload["hot_entities"],
        "items_count": len(recent),
        "briefing_path": out_path,
    }


def _write_markdown(narratives: list, hot: dict) -> str:
    from pathlib import Path
    out_dir = Path("./data/knowledge/briefings")
    out_dir.mkdir(parents=True, exist_ok=True)
    today = datetime.now().strftime("%Y-%m-%d")
    p = out_dir / f"{today}.md"

    lines = [f"# Pipi 每日故事线 - {today}\n"]
    lines.append("## 🔥 热度榜")
    lines.append(f"\n**人物**: {', '.join(e['name'] for e in hot.get('people', [])[:10])}")
    lines.append(f"\n**公司**: {', '.join(e['name'] for e in hot.get('companies', [])[:10])}")
    lines.append(f"\n**产品**: {', '.join(e['name'] for e in hot.get('products', [])[:10])}\n")

    lines.append("\n## 📺 待出片故事线")
    for i, n in enumerate(narratives, 1):
        lines.append(f"\n### {i}. {n.get('name', '?')}")
        lines.append(f"\n{n.get('summary', '')}\n")
        if n.get("key_entities"):
            lines.append(f"**主角**: {', '.join(n['key_entities'])}")
        if n.get("recent_events"):
            lines.append("\n**最近事件**:")
            for ev in n["recent_events"]:
                if isinstance(ev, dict):
                    lines.append(f"- {ev.get('date', '')}: {ev.get('what', '')}")
                else:
                    lines.append(f"- {ev}")
        if n.get("narrative_arc"):
            lines.append(f"\n**张力点**: {n['narrative_arc']}\n")

    p.write_text("\n".join(lines), encoding="utf-8")
    return str(p)
