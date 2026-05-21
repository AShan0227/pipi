"""Podcastfy-inspired local screenwriter.

Podcastfy's useful idea for PIPI is not a hard dependency. It is the structure:
turn grounded source material into a natural spoken episode with setup,
evidence, host-style explanation, counterpoint, and takeaway. This module keeps
that idea local and deterministic so it can run when cloud LLM routes time out.
"""
from __future__ import annotations

import re
from typing import Any

from agents.rule_screenwriter import build_script_payload as build_rule_payload
from core.material_contract import material_contract
from core.quality_guards import shorten_hook_text
from core.state import PipiState


def _clean(text: object, limit: int = 120) -> str:
    out = re.sub(r"https?://\S+", "", str(text or ""))
    out = re.sub(r"<[^>]+>", "", out)
    out = re.sub(r"\b\d[\d,.\s]*\s*points?\b", "", out, flags=re.I)
    out = re.sub(r"[，,。；;\s]*(?:关键数字是|关键数据是|数据点是).*$", "", out, flags=re.I)
    out = re.sub(r"\s+", " ", out).strip(" ：:，,。.")
    return out[:limit]


def _source_name(url: str) -> str:
    host = re.sub(r"^www\.", "", re.sub(r"^https?://", "", url or "").split("/", 1)[0])
    if "youtube" in host or "youtu.be" in host:
        return "视频来源"
    if "arxiv" in host:
        return "论文"
    if "huggingface" in host:
        return "Hugging Face"
    if "latent.space" in host:
        return "Latent Space"
    if "nytimes" in host:
        return "NYT"
    if "news.ycombinator" in host:
        return "Hacker News"
    if "github" in host:
        return "GitHub"
    return host or "资料页"


def _unit_label(unit: dict[str, Any]) -> str:
    title = _unit_title(unit)
    source = _source_name(str(unit.get("source_url") or ""))
    if (source == "视频来源" or "." in source or source == "资料页") and title and title != source:
        return title
    return source


def _unit_title(unit: dict[str, Any]) -> str:
    title = _clean(unit.get("title") or unit.get("support_text") or unit.get("purpose"), 72)
    if not title:
        title = _source_name(str(unit.get("source_url") or ""))
    return title


def _unit_claim(unit: dict[str, Any]) -> str:
    text = _clean(unit.get("support_text") or unit.get("description") or unit.get("title"), 150)
    title = _unit_title(unit)
    lower = f"{title} {text}".lower()
    if "anthropic" in lower and ("10x" in lower or "10" in lower):
        return "Anthropic 的增长故事说明，真正能被企业持续使用的 AI 服务，已经开始拉开差距。"
    if "meta" in lower and ("miserable" in lower or "痛苦" in lower or "裁员" in lower):
        return "Meta 这条线索提醒我们，AI 转型不是一句口号，它会真实改变公司内部的工作压力。"
    if "oncoagent" in lower or "oncology" in lower or "clinical" in lower:
        return "OncoAgent 这类医疗 AI 项目说明，行业正在把模型放进更高风险、更重责任的真实流程。"
    if "chatbot" in lower or "carousel" in lower:
        return "开发者吐槽从轮播图变成 AI 聊天机器人，说明需求侧也在被 AI 快速重写。"
    if "benchmark" in lower or "leaderboard" in lower:
        return "基准测试争议说明，模型排名不等于真实可用，评价体系本身也在被重新审视。"
    return f"这条资料真正值得看的是：{title}。"


def _core_summary(state: PipiState) -> str:
    package = state.story_package or {}
    plan = state.script_plan or {}
    for value in (
        package.get("title"),
        package.get("takeaway"),
        package.get("core_conflict"),
        plan.get("core_conflict"),
        plan.get("recommended_angle"),
        state.selected_topic.angle if state.selected_topic else "",
    ):
        text = _clean(value, 90)
        if not text:
            continue
        if (
            ("Anthropic" in text or "Claude" in text)
            and ("Meta" in text or "裁员" in text or "痛苦" in text)
        ):
            return "AI 行业正在分裂：一边增长，一边承压"
        if "可靠性" in text and ("战场" in text or "模型大战" in text):
            return "模型大战是假象，可靠性才是真战场"
        if 8 <= len(text) <= 32:
            return text
    return "今天的 AI 新闻，重点不是热闹，而是落地"


def _hook(state: PipiState, summary: str) -> str:
    if "分裂" in summary or "承压" in summary:
        return "AI行业分裂了！"
    if "可靠性" in summary:
        return "AI真正难的是信任！"
    for hook in (state.script_plan or {}).get("hook_candidates") or []:
        hook = shorten_hook_text(_clean(hook, 32))
        if 6 <= len(hook.strip("！!?？。 ")) <= 20 and "你猜" not in hook:
            return hook
    return "别被标题骗了！"


def _speaker(order: int, state: PipiState) -> str:
    if state.dialogue_mode != "duo":
        return "narrator"
    return "old_p" if order % 2 else "xiao_pi"


def _duration_plan(count: int, target: int) -> list[float]:
    base = [3.0, 6.0, 7.0, 7.5, 6.8, 7.4, 7.2, 7.0, 7.2, 7.0, 7.2, 7.0, 6.6, 5.2][:count]
    while len(base) < count:
        base.append(7.0)
    desired = max(42.0, min(float(target or 60), 150.0))
    factor = desired / max(sum(base), 1)
    return [round(max(2.4, min(value * factor, 12.5)), 2) for value in base]


def _unit_count_for_target(target: int, available: int) -> int:
    if target >= 130:
        return min(8, available)
    if target >= 95:
        return min(6, available)
    return min(4, available)


def _analysis_sentence(unit: dict[str, Any], idx: int) -> str:
    claim = _unit_claim(unit)
    title = _unit_title(unit)
    if idx == 1:
        return f"这条的重点不是标题有多热闹，而是它给了一个可验证的方向：{claim} 这类信息要和后面的信号放在一起看。"
    if idx == 2:
        return f"第二层意思是，{title} 背后其实在回答同一个问题：AI 现在不只拼模型参数，也在拼谁能进入真实场景。"
    if idx == 3:
        return f"到这里就能看出节奏变化了：单条新闻可能只是更新，但多条消息连在一起，就会变成行业压力测试。"
    return f"这条材料更像补充证据：{claim} 它让前面的判断不只停留在观点，而是落到了具体事件上。"


def _visual_for_unit(unit: dict[str, Any]) -> str:
    style = str(unit.get("visual_style") or "")
    if style in {"screenshot", "broll", "animation", "html_anim"}:
        return style
    kind = str(unit.get("kind") or "")
    if kind == "open_video":
        return "broll"
    if kind == "animation_data":
        return "animation"
    return "screenshot"


def build_script_payload(state: PipiState, error: Exception | None = None) -> dict[str, Any]:
    contract = material_contract(state)
    units = [unit for unit in contract.get("units", []) if isinstance(unit, dict)]
    if len(units) < 2:
        payload = build_rule_payload(state, error)
        payload["notes"] = f"podcastfy_screenwriter delegated_to_rule. error={error}" if error else "podcastfy_screenwriter delegated_to_rule."
        return payload

    summary = _core_summary(state)
    hook = _hook(state, summary)
    target = int(state.target_length_seconds or 60)
    chosen_units = units[:_unit_count_for_target(target, len(units))]
    rows: list[dict[str, Any]] = [
        {
            "purpose": "hook",
            "text": hook,
            "visual_style": _visual_for_unit(chosen_units[0]),
            "visual_hint": f"material_id={chosen_units[0].get('material_id')}; {_unit_title(chosen_units[0])}",
            "caption_style": "fullscreen",
            "intensity": 0.92,
            "info_score": 0.55,
            "fun_score": 0.7,
            "opinion_score": 0.9,
            "expected_comments": ["哪里分裂？", "今天发生了什么？"],
        },
        {
            "purpose": "setup",
            "text": f"今天这组 AI 新闻要连起来看：{summary}。",
            "visual_style": _visual_for_unit(chosen_units[0]),
            "visual_hint": f"material_id={chosen_units[0].get('material_id')}; {_unit_title(chosen_units[0])}",
            "caption_style": "default",
            "intensity": 0.78,
            "info_score": 0.78,
            "fun_score": 0.52,
            "opinion_score": 0.86,
        },
    ]

    if target >= 105:
        rows.append(
            {
                "purpose": "setup",
                "text": "先给一个判断框架：今天这些消息不要一条一条孤立看，而要看它们分别落在模型能力、真实业务、监管信任和开发者生态哪一边。",
                "visual_style": _visual_for_unit(chosen_units[0]),
                "visual_hint": f"material_id={chosen_units[0].get('material_id')}; {_unit_title(chosen_units[0])}; 用真实来源素材做判断框架承接",
                "caption_style": "default",
                "intensity": 0.76,
                "info_score": 0.76,
                "fun_score": 0.5,
                "opinion_score": 0.86,
            }
        )

    purposes = ["evidence", "evidence", "main_info", "counter", "evidence", "utility", "counter", "main_info"]
    for idx, unit in enumerate(chosen_units, start=1):
        claim = _unit_claim(unit)
        label = _unit_label(unit)
        prefix = "先看" if idx == 1 else "再看" if idx == 2 else "第三个信号来自" if idx == 3 else "反过来看"
        rows.append(
            {
                "purpose": purposes[min(idx - 1, len(purposes) - 1)],
                "text": f"{prefix}{label}：{claim}",
                "visual_style": _visual_for_unit(unit),
                "visual_hint": f"material_id={unit.get('material_id')}; {label}; {_unit_title(unit)}",
                "caption_style": "default",
                "intensity": 0.74 + min(idx * 0.03, 0.12),
                "info_score": 0.9,
                "fun_score": 0.5,
                "opinion_score": 0.74,
            }
        )
        if target >= 95 and idx <= 4:
            rows.append(
                {
                    "purpose": "opinion" if idx < 4 else "takeaway",
                    "text": _analysis_sentence(unit, idx),
                    "visual_style": _visual_for_unit(unit),
                    "visual_hint": f"material_id={unit.get('material_id')}; {label}; 用同一来源素材补充这一条为什么重要",
                    "caption_style": "default",
                    "intensity": 0.72,
                    "info_score": 0.74,
                    "fun_score": 0.48,
                    "opinion_score": 0.9,
                }
            )

    takeaway_text = (
        "所以这不是普通新闻串烧。它更像一个提醒：AI 的下一轮竞争，会从模型发布会转向谁能稳定进入真实流程。"
    )
    if target >= 105:
        takeaway_text = (
            "所以这不是普通新闻串烧。我的判断是：今天真正的变量，不是某一家公司又发了什么，而是 AI 行业正在从演示阶段进入交付阶段。"
            "能不能把模型能力变成稳定产品、合规流程和真实收入，会比单次发布会更重要。"
        )
    rows.extend(
        [
            {
                "purpose": "takeaway",
                "text": takeaway_text,
                "visual_style": "animation",
                "visual_hint": "AI 竞争从发布会转向真实流程，做成三段式判断动画",
                "caption_style": "golden_quote",
                "intensity": 0.88,
                "info_score": 0.78,
                "fun_score": 0.6,
                "opinion_score": 0.96,
            },
            {
                "purpose": "cta",
                "text": "你更看好模型能力，还是落地能力？评论区聊聊。",
                "visual_style": "reaction",
                "visual_hint": "评论区互动，观众选择模型能力还是落地能力",
                "caption_style": "default",
                "intensity": 0.66,
                "info_score": 0.45,
                "fun_score": 0.72,
                "opinion_score": 0.8,
            },
        ]
    )

    durations = _duration_plan(len(rows), state.target_length_seconds)
    segments = []
    for order, (row, duration) in enumerate(zip(rows, durations), start=1):
        segments.append(
            {
                "order": order,
                "purpose": row["purpose"],
                "text": row["text"],
                "speaker": _speaker(order, state),
                "estimated_duration": duration,
                "visual_style": row["visual_style"],
                "visual_hint": row["visual_hint"],
                "caption_style": row["caption_style"],
                "intensity": row["intensity"],
                "info_score": row["info_score"],
                "fun_score": row["fun_score"],
                "opinion_score": row["opinion_score"],
                "expected_comments": row.get("expected_comments", []),
            }
        )

    return {
        "title": summary,
        "hook": hook,
        "segments": segments,
        "outro": "你更看好模型能力，还是落地能力？评论区聊聊。",
        "estimated_duration": sum(seg["estimated_duration"] for seg in segments),
        "notes": f"podcastfy_screenwriter fallback. error={error}" if error else "podcastfy_screenwriter fallback.",
        "source_project": "podcastfy-inspired",
    }
