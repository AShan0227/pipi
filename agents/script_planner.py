"""Script Planner - turn a research pack into a short-video story spine."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from agents._helpers import call_llm_json, load_prompt, render_brand_block
from core.language import language_instruction
from core.quality_guards import shorten_hook_text
from core.material_contract import material_contract
from core.state import PipiState


_VAGUE_HOOKS = {
    "你猜怎么着",
    "你猜怎么着！",
    "今天AI圈炸了",
    "AI圈炸了",
    "信息量炸了",
    "三条AI新闻，一个信号！",
    "三条AI新闻一个信号",
    "别被标题骗了！",
}


def _text_from_row(row: Any) -> str:
    if isinstance(row, dict):
        return str(row.get("text") or row.get("title") or row.get("claim") or row.get("summary") or row)
    return str(row or "")


def _source_from_row(row: Any) -> str:
    if isinstance(row, dict):
        return str(row.get("url") or row.get("source_url") or "")
    return ""


def _number_text(row: Any) -> str:
    if isinstance(row, dict):
        label = str(row.get("label") or row.get("name") or row.get("title") or "数字")
        value = str(row.get("value") or row.get("target") or "")
        unit = str(row.get("unit") or "")
        return f"{label}: {value}{unit}".strip()
    return str(row or "")


def _clean_plan(plan: dict[str, Any], state: PipiState) -> dict[str, Any]:
    topic = state.selected_topic
    pack = state.research_pack
    facts = [_text_from_row(row) for row in (pack.facts if pack else []) if _text_from_row(row)]
    numbers = [_number_text(row) for row in (pack.numbers if pack else []) if _number_text(row)]
    title = topic.title if topic else (state.user_brief or "AI 今日大事")
    angle = topic.angle if topic else "把 AI 新闻讲成一条有观点的短视频"
    primary_fact = facts[0] if facts else title
    number_signal = numbers[0] if numbers else ""

    core_conflict = str(plan.get("core_conflict") or "").strip()
    if not core_conflict or core_conflict in _VAGUE_HOOKS:
        core_conflict = f"表面是{title}，真正要讲的是{angle}"
    if number_signal and number_signal not in core_conflict:
        core_conflict = f"{core_conflict}，关键数字是{number_signal}"

    viewer_promise = str(plan.get("viewer_promise") or "").strip()
    if not viewer_promise:
        viewer_promise = "看完你能分清今天 AI 热点里，哪一个是真信号，哪一个只是热闹。"

    storyline = plan.get("storyline") or plan.get("beats") or []
    if not isinstance(storyline, list):
        storyline = []
    storyline = [str(item).strip() for item in storyline if str(item).strip()]
    if len(storyline) < 5:
        storyline = [
            f"用一句反常识开头：{core_conflict}",
            f"先给事实：{primary_fact}",
            "翻译成人话：它到底影响谁",
            "给反方或质疑：这件事可能被高估在哪里",
            "落到判断：普通观众、开发者或团队该怎么用这个信息",
        ]

    must_use_facts = plan.get("must_use_facts") or []
    if not isinstance(must_use_facts, list):
        must_use_facts = []
    if not must_use_facts:
        must_use_facts = [f"fact_{i + 1}" for i in range(min(3, len(facts)))]

    avoid = plan.get("avoid") or []
    if not isinstance(avoid, list):
        avoid = []
    avoid.extend(["不要流水账", "不要用'你猜怎么着'这类空钩子", "不要说'哦不对'或'反正差不多'"])

    hook_candidates = plan.get("hook_candidates") or []
    if not isinstance(hook_candidates, list):
        hook_candidates = []
    hook_candidates = [str(h).strip() for h in hook_candidates if str(h).strip()]
    if not hook_candidates:
        hook_candidates = [
            re.sub(r"^表面是", "", core_conflict).split("，", 1)[0][:22],
            "今天 AI 圈真正炸的不是发布会！",
        ]
    hook_candidates = [shorten_hook_text(hook, max_chars=18) for hook in [core_conflict, *hook_candidates]]
    hook_candidates = [
        hook for hook in dict.fromkeys(hook_candidates)
        if hook not in _VAGUE_HOOKS and len(hook.strip("！!?？。 ")) >= 5
    ]

    contract = material_contract(state)
    plan = {
        "core_conflict": core_conflict,
        "viewer_promise": viewer_promise,
        "storyline": storyline[:7],
        "must_use_facts": must_use_facts[:6],
        "hook_candidates": hook_candidates[:5],
        "avoid": list(dict.fromkeys(str(item).strip() for item in avoid if str(item).strip()))[:8],
        "recommended_angle": str(plan.get("recommended_angle") or angle),
        "source_map": [
            {
                "fact_id": f"fact_{i + 1}",
                "text": fact[:180],
                "url": _source_from_row(row),
            }
            for i, (row, fact) in enumerate(zip(pack.facts if pack else [], facts))
        ][:8],
        "material_contract": contract,
    }
    return plan


def run(state: PipiState) -> PipiState:
    if not state.selected_topic or not state.research_pack:
        return state

    topic = state.selected_topic
    pack = state.research_pack
    facts = [
        {"fact_id": f"fact_{i + 1}", "text": _text_from_row(row), "url": _source_from_row(row)}
        for i, row in enumerate(pack.facts[:10])
    ]
    numbers = [_number_text(row) for row in pack.numbers[:8]]
    sources = [
        {"title": item.title, "url": item.url, "summary": item.summary}
        for item in topic.source_items[:8]
    ]
    contract = material_contract(state)

    sys_prompt = render_brand_block(state.brand) + "\n\n" + load_prompt("script_planner/main.md")
    user_msg = f"""## 选题
标题: {topic.title}
角度: {topic.angle}
为什么现在讲: {topic.why_now}

## 事实候选
{json.dumps(facts, ensure_ascii=False, indent=2)}

## 数字候选
{json.dumps(numbers, ensure_ascii=False, indent=2)}

## 背景和反方
背景: {pack.backstory}
反方: {json.dumps(pack.counter_views, ensure_ascii=False)}
八卦/争议: {json.dumps(pack.related_drama, ensure_ascii=False)}

## 原始来源
{json.dumps(sources, ensure_ascii=False, indent=2)}

## 可写素材单元（文案必须围绕这些素材写）
{json.dumps(contract, ensure_ascii=False, indent=2)}

## 输出要求
目标时长: {state.target_length_seconds}s
{language_instruction(state)}
请输出严格 JSON。
要求：事实段只能写“可写素材单元”能支撑的内容；如果某个热点没有素材，不要写进字幕，改成已有素材能承接的表达。
"""

    data, _ = call_llm_json(
        prompt=user_msg,
        system=sys_prompt,
        state=state,
        agent="script_planner",
        tier="primary",
        max_tokens=4096,
        temperature=0.35,
    )
    if not isinstance(data, dict):
        data = {}
    plan = _clean_plan(data, state)
    state.script_plan = plan

    run_dir = state.to_run_dir(Path(state.config.get("data_dir", "./data")))
    (run_dir / "script_plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

    state.add_decision(
        agent="script_planner",
        decision_type="story_spine",
        chosen={
            "core_conflict": plan["core_conflict"],
            "viewer_promise": plan["viewer_promise"],
            "beats": len(plan["storyline"]),
            "must_use_facts": len(plan["must_use_facts"]),
            "material_units": plan.get("material_contract", {}).get("unit_count", 0),
        },
        rationale="先定短视频主线，再交给 screenwriter 写稿，避免新闻串烧。",
        confidence=0.78,
    )
    return state
