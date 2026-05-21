"""Rule-based fallback screenwriter.

This is the no-LLM baseline: turn the selected topic + research pack into a
usable short-video script with deterministic templates. It is intentionally less
creative than DeepSeek/Claude, but it should be watchable and Chinese-first.
"""
from __future__ import annotations

import re
from typing import Any

from core.quality_guards import shorten_hook_text
from core.state import PipiState


_VAGUE_HOOKS = {
    "你猜怎么着",
    "你猜怎么着！",
    "AI圈炸了",
    "今天AI圈炸了",
    "信息量炸了",
    "三条AI新闻一个信号",
    "别被标题骗了",
}


def _clean(text: object, limit: int = 120) -> str:
    out = re.sub(r"\s+", " ", str(text or "")).strip()
    out = re.sub(r"([a-z])([A-Z])", r"\1 \2", out)
    return out[:limit]


def _row_text(row: Any) -> str:
    if isinstance(row, dict):
        return _clean(row.get("text") or row.get("title") or row.get("claim") or row.get("summary") or row)
    return _clean(row)


def _source_label(url: str) -> str:
    host = re.sub(r"^www\.", "", re.sub(r"^https?://", "", url or "").split("/", 1)[0])
    if "arxiv" in host:
        return "论文"
    if "openai" in host:
        return "OpenAI"
    if "deepmind" in host or "google" in host:
        return "Google DeepMind"
    if "anthropic" in host:
        return "Anthropic"
    if "github" in host:
        return "GitHub"
    if host:
        return host
    return "来源"


def _humanize_fact(text: str, url: str = "") -> str:
    raw = _clean(text, 220)
    lower = raw.lower()
    source = _source_label(url)
    if "actcam" in lower or ("camera" in lower and "motion" in lower and "video generation" in lower):
        return "一篇视频生成论文在解决相机运动和 3D 动作控制，说明视频模型开始补真实镜头语言。"
    if "trusted access" in lower and "cyber" in lower:
        return "OpenAI 把模型能力放进网络安全的可信访问场景，重点是安全、权限和可审计。"
    if "alphaevolve" in lower:
        return "Google DeepMind 的 AlphaEvolve 继续把 AI 用到科研和工程搜索里，拼的是真实问题求解。"
    if "natural language autoencoder" in lower or "autoencoders" in lower:
        return "Anthropic 在研究如何把模型内部想法翻成文字，核心是可解释和可观察。"
    if "agents need control flow" in lower:
        return "开发者社区在讨论一个朴素问题：Agent 需要流程控制，不只是更多提示词。"
    if "ai slop" in lower:
        return "有人开始反思低质 AI 内容正在污染社区讨论，AI 普及后的副作用也冒出来了。"
    if re.search(r"[A-Za-z]{18,}", raw) or len(re.findall(r"[A-Za-z][A-Za-z0-9_-]+", raw)) > 8:
        return f"{source} 有一条 AI 新进展，重点要看它能不能进入真实业务，而不只是标题很热闹。"
    return raw.rstrip("。") + "。"


def _fact_rows(state: PipiState) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    if state.research_pack:
        for row in state.research_pack.facts[:6]:
            url = str(row.get("url") or row.get("source_url") or "") if isinstance(row, dict) else ""
            rows.append({"text": _humanize_fact(_row_text(row), url), "url": url})
    if state.selected_topic:
        for item in state.selected_topic.source_items[:6]:
            rows.append({"text": _humanize_fact(item.title or item.summary, item.url), "url": item.url})

    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in rows:
        key = row["text"]
        if key and key not in seen:
            seen.add(key)
            out.append(row)
    return out or [{"text": "今天 AI 圈有几条消息都指向同一个方向：从炫技转向落地。", "url": ""}]


def _good_hook(text: str) -> bool:
    cleaned = text.strip(" ！!？?。")
    normalized = re.sub(r"[\s，。！？!?;；:：、]+", "", cleaned)
    if not cleaned or cleaned in _VAGUE_HOOKS or normalized in _VAGUE_HOOKS:
        return False
    if re.fullmatch(r"\d{4}", cleaned):
        return False
    return 6 <= len(cleaned) <= 20


def _hook_from_state(state: PipiState) -> str:
    plan = state.script_plan or {}
    for hook in plan.get("hook_candidates") or []:
        hook = shorten_hook_text(_clean(hook, 40))
        if _good_hook(hook):
            return hook
    core = _clean(plan.get("core_conflict"), 80)
    if "落地" in core and ("可信" in core or "信任" in core):
        return "AI落地开始拼信任！"
    if "落地" in core:
        return "AI开始抢现实订单！"
    if "可信" in core or "安全" in core:
        return "AI真正变难的是信任！"
    signal_hook = shorten_hook_text(core)
    if _good_hook(signal_hook):
        return signal_hook
    return "别被标题骗了！"


def _speaker_for(order: int, state: PipiState) -> str:
    if state.dialogue_mode != "duo":
        return "narrator"
    return "old_p" if order % 2 else "xiao_pi"


def _scaled_durations(base: list[float], target: int) -> list[float]:
    desired = max(38.0, min(float(target or 60), 60.0))
    total = sum(base) or desired
    factor = desired / total
    caps = [3.5, 7.2, 7.2, 7.2, 7.2, 7.2, 7.2, 5.5]
    return [
        round(max(2.0, min(value * factor, caps[idx] if idx < len(caps) else 7.2)), 2)
        for idx, value in enumerate(base)
    ]


def build_script_payload(state: PipiState, error: Exception | None = None) -> dict[str, Any]:
    topic = state.selected_topic
    title = "今日 AI 大事：不是热闹，是落地信号"
    if topic and topic.category == "daily_digest":
        title = "今日 AI 大事：三条消息，一个行业信号"
    elif topic:
        title = f"{_clean(topic.title, 18)}：真正要看落地"

    facts = _fact_rows(state)
    f1 = facts[0]["text"]
    f2 = facts[1]["text"] if len(facts) > 1 else "第二条线索也类似：AI 公司开始比拼谁能进入真实流程。"
    f3 = facts[2]["text"] if len(facts) > 2 else "第三条线索是，社区和企业都在重新讨论可信、成本和效果。"
    hook = _hook_from_state(state)

    base_durations = [3.0, 6.5, 6.0, 6.5, 6.0, 6.5, 6.0, 4.5]
    durations = _scaled_durations(base_durations, state.target_length_seconds)
    rows = [
        {
            "purpose": "hook",
            "text": hook,
            "visual_style": "image_motion",
            "visual_hint": hook,
            "caption_style": "fullscreen",
            "intensity": 0.92,
            "info_score": 0.55,
            "fun_score": 0.7,
            "opinion_score": 0.9,
            "hook_type": "contradiction",
            "expected_comments": ["哪三条？", "这个信号是什么？"],
        },
        {
            "purpose": "setup",
            "text": f"第一条先看事实：{f1}",
            "visual_style": "screenshot",
            "visual_hint": f1,
            "caption_style": "default",
            "intensity": 0.72,
            "info_score": 0.9,
            "fun_score": 0.5,
            "opinion_score": 0.65,
        },
        {
            "purpose": "explain",
            "text": "翻译成人话：AI 公司现在拼的不是演示视频多炫，而是谁能进入真实工作流。",
            "visual_style": "broll",
            "visual_hint": "AI 工具进入真实工作流，开发者和企业场景",
            "caption_style": "golden_quote",
            "intensity": 0.86,
            "info_score": 0.75,
            "fun_score": 0.65,
            "opinion_score": 0.92,
        },
        {
            "purpose": "evidence",
            "text": f"第二条再补一刀：{f2}",
            "visual_style": "screenshot",
            "visual_hint": f2,
            "caption_style": "default",
            "intensity": 0.76,
            "info_score": 0.88,
            "fun_score": 0.52,
            "opinion_score": 0.72,
        },
        {
            "purpose": "data",
            "text": f"把第三条放进来：{f3}",
            "visual_style": "animation",
            "visual_hint": "三条 AI 新闻指向落地、可信、真实流程",
            "caption_style": "default",
            "intensity": 0.78,
            "info_score": 0.82,
            "fun_score": 0.55,
            "opinion_score": 0.75,
        },
        {
            "purpose": "counter",
            "text": "但别急着喊革命。现在很多 AI 演示还缺长期数据，真正难的是稳定、成本和责任边界。",
            "visual_style": "image_motion",
            "visual_hint": "AI 落地的三道门槛：稳定、成本、责任边界",
            "caption_style": "golden_quote",
            "intensity": 0.82,
            "info_score": 0.72,
            "fun_score": 0.62,
            "opinion_score": 0.93,
        },
        {
            "purpose": "takeaway",
            "text": "所以我的判断是：下一阶段 AI 的分水岭，不是谁参数更大，而是谁能被业务持续使用。",
            "visual_style": "image_motion",
            "visual_hint": "判断：参数大战转向落地能力大战",
            "caption_style": "golden_quote",
            "intensity": 0.9,
            "info_score": 0.76,
            "fun_score": 0.64,
            "opinion_score": 0.96,
        },
        {
            "purpose": "cta",
            "text": "你觉得今年最值钱的是模型能力，还是落地能力？评论区聊聊。",
            "visual_style": "reaction",
            "visual_hint": "评论区互动",
            "caption_style": "default",
            "intensity": 0.65,
            "info_score": 0.45,
            "fun_score": 0.7,
            "opinion_score": 0.8,
        },
    ]

    segments = []
    for idx, (row, duration) in enumerate(zip(rows, durations), start=1):
        segments.append(
            {
                "order": idx,
                "purpose": row["purpose"],
                "text": row["text"],
                "speaker": _speaker_for(idx, state),
                "estimated_duration": duration,
                "visual_style": row["visual_style"],
                "visual_hint": row["visual_hint"],
                "caption_style": row["caption_style"],
                "intensity": row["intensity"],
                "info_score": row["info_score"],
                "fun_score": row["fun_score"],
                "opinion_score": row["opinion_score"],
                "hook_type": row.get("hook_type"),
                "expected_comments": row.get("expected_comments", []),
            }
        )

    return {
        "title": title,
        "hook": hook,
        "segments": segments,
        "outro": "你更看好模型能力，还是落地能力？评论区聊聊。",
        "estimated_duration": sum(seg["estimated_duration"] for seg in segments),
        "notes": f"rule_screenwriter fallback. error={error}" if error else "rule_screenwriter fallback.",
    }
