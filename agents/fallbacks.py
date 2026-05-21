"""Deterministic agent fallbacks when the LLM backend is unavailable.

These are not meant to replace the creative LLM path. They keep the pipeline
observable and end-to-end testable when Claude CLI/API is slow, offline, or
misconfigured, so failures show up as degraded quality instead of a stalled run.
"""
from __future__ import annotations

from typing import Any

from core.news_filters import ai_relevance_score, item_priority, parse_target_date
from core.quality_guards import shorten_hook_text
from core.state import PipiState


def _topic_text(state: PipiState) -> tuple[str, str]:
    topic = state.selected_topic
    title = topic.title if topic else (state.user_brief or "今日 AI 大事")
    angle = topic.angle if topic else "把今日 AI 热点讲成普通人也能听懂的短视频。"
    return title, angle


def _humanize_fact(text: str) -> str:
    """Turn common English source titles into Chinese narration in fallback mode."""
    raw = (text or "").strip()
    lower = raw.lower()
    if "google chrome" in lower and "4 gb ai model" in lower:
        return "谷歌 Chrome 被指静默安装 4GB AI 模型。"
    if "agents can now create cloudflare" in lower:
        return "AI 代理已经能开 Cloudflare 账户、买域名并部署应用。"
    if "openai delivers low-latency voice ai" in lower:
        return "OpenAI 公开了低延迟语音 AI 的生产经验。"
    if "telus uses ai" in lower and "accent" in lower:
        return "Telus 被曝用 AI 调整客服口音。"
    if "financial services and insurance" in lower:
        return "金融和保险行业开始批量接入 AI 代理。"
    return raw


def _item_score(item, state: PipiState) -> dict[str, Any]:
    text = f"{item.title} {item.summary or ''}".lower()
    ai_keywords = [
        "ai", "llm", "agent", "openai", "anthropic", "claude", "gemini",
        "deepmind", "nvidia", "model", "neural", "machine learning",
    ]
    brief_terms = (state.user_brief or "").lower().split()
    relevance = sum(1 for k in ai_keywords if k in text)
    brief_bonus = sum(1 for k in brief_terms if len(k) > 2 and k in text)
    metrics = item.metrics or {}
    heat = 0.0
    for key in ("score", "comments", "stars", "points"):
        try:
            heat += min(float(metrics.get(key, 0)) / 500.0, 0.25)
        except Exception:
            pass
    source_priority = item_priority(item, parse_target_date(state.user_brief))
    if source_priority <= 0:
        total = 0.0
    else:
        total = min(0.95, 0.20 + relevance * 0.07 + brief_bonus * 0.10 + heat + source_priority * 0.45)
    category = "model_release" if any(k in text for k in ("model", "gpt", "claude", "gemini")) else "industry_news"
    return {
        "item_id": item.item_id,
        "angle": "这条新闻背后真正值得讲的，是它如何影响普通用户、开发者和企业决策。",
        "category": category,
            "why_now": f"它出现在最新信息流里，并且和 AI 产品、模型或商业化直接相关。ai_relevance={ai_relevance_score(item)}",
        "score": {
            "novelty": round(min(0.9, 0.45 + relevance * 0.08), 2),
            "impact": round(min(0.9, 0.45 + relevance * 0.07 + heat), 2),
            "controversy": 0.55,
            "info_density": 0.65,
            "fun_potential": 0.55,
            "total": round(total, 2),
        },
    }


def _fallback_script_segments(state: PipiState) -> list[dict[str, Any]]:
    title, angle = _topic_text(state)
    hook = shorten_hook_text(f"{title}，重点是{angle}")
    facts = []
    if state.research_pack:
        facts = [_humanize_fact(f if isinstance(f, str) else f.get("text", str(f))) for f in state.research_pack.facts]
    if not facts and state.selected_topic:
        facts = [_humanize_fact(it.title) for it in state.selected_topic.source_items[:4]]
    if not facts:
        facts = [title]

    return [
        {
            "order": 1,
            "purpose": "hook",
            "text": hook,
            "speaker": "narrator",
            "estimated_duration": 3.0,
            "visual_style": "image_motion",
            "visual_hint": hook,
            "caption_style": "fullscreen",
            "intensity": 0.9,
            "info_score": 0.7,
            "fun_score": 0.6,
            "opinion_score": 0.85,
            "hook_type": "curiosity",
        },
        {
            "order": 2,
            "purpose": "setup",
            "text": f"先说事实：{facts[0]}",
            "speaker": "narrator",
            "estimated_duration": 7.0,
            "visual_style": "screenshot",
            "visual_hint": facts[0],
            "caption_style": "default",
            "intensity": 0.7,
            "info_score": 0.9,
            "fun_score": 0.35,
            "opinion_score": 0.55,
        },
        {
            "order": 3,
            "purpose": "explain",
            "text": "翻译成人话：AI 公司现在拼的不是演示视频有多炫，而是谁能进入真实业务流程，谁能被企业和监管放心使用。",
            "speaker": "narrator",
            "estimated_duration": 8.0,
            "visual_style": "image_motion",
            "visual_hint": "AI 从发布会走进企业流程",
            "caption_style": "golden_quote",
            "intensity": 0.85,
            "info_score": 0.75,
            "fun_score": 0.65,
            "opinion_score": 0.9,
        },
        {
            "order": 4,
            "purpose": "evidence",
            "text": f"再看一个细节：{facts[1] if len(facts) > 1 else facts[0]}",
            "speaker": "narrator",
            "estimated_duration": 7.0,
            "visual_style": "screenshot",
            "visual_hint": "第二个证据",
            "caption_style": "default",
            "intensity": 0.7,
            "info_score": 0.85,
            "fun_score": 0.45,
            "opinion_score": 0.65,
        },
        {
            "order": 5,
            "purpose": "takeaway",
            "text": "所以这不是单条新闻，而是一个行业信号：AI 正在从炫技阶段，进入交付、合规、收入和场景争夺阶段。",
            "speaker": "narrator",
            "estimated_duration": 8.0,
            "visual_style": "image_motion",
            "visual_hint": "AI 行业从发布会转向交付、合规、收入和真实业务场景",
            "caption_style": "golden_quote",
            "intensity": 0.9,
            "info_score": 0.75,
            "fun_score": 0.6,
            "opinion_score": 0.95,
        },
        {
            "order": 6,
            "purpose": "cta",
            "text": "你觉得下一阶段最值钱的是模型能力，还是落地能力？评论区聊聊。",
            "speaker": "narrator",
            "estimated_duration": 5.0,
            "visual_style": "image_motion",
            "visual_hint": "评论区互动",
            "caption_style": "default",
            "intensity": 0.65,
            "info_score": 0.35,
            "fun_score": 0.65,
            "opinion_score": 0.75,
        },
    ]


def fallback_json(agent: str, state: PipiState | None, error: Exception) -> Any | None:
    if state is None:
        return None
    base_agent = agent.split(":", 1)[0]

    if base_agent == "producer":
        return {
            "north_star": state.user_brief or "今天从 AI 热点里挑一条最有信息密度、也最适合普通人听懂的选题。",
            "format": {
                "aspect": state.target_aspect,
                "length_seconds": state.target_length_seconds,
                "dialogue_mode": state.dialogue_mode,
            },
            "rationale": f"LLM 不可用，保留用户 brief 和默认输出配置继续跑。error={error}",
        }

    if base_agent == "trend":
        scored = [_item_score(item, state) for item in state.raw_items]
        return [row for row in scored if row.get("score", {}).get("total", 0) > 0]

    if base_agent == "researcher":
        topic = state.selected_topic
        items = topic.source_items if topic else state.raw_items[:3]
        facts = [it.title for it in items[:5]]
        return {
            "facts": facts,
            "quotes": [],
            "numbers": [],
            "backstory": "LLM 不可用，使用信息源标题和摘要组成最小研究包。",
            "related_drama": [],
            "counter_views": ["当前是降级研究包，缺少深挖反方和历史脉络。"],
            "screenshots_needed": [],
            "screenshot_targets": [{"url": it.url, "purpose": it.title[:40]} for it in items[:3]],
            "clip_search_queries": [],
            "animation_data": [
                {
                    "chart": "bar",
                    "title": "核心来源热度",
                    "data": {it.source or f"来源{i+1}": i + 1 for i, it in enumerate(items[:4])},
                    "unit": "",
                }
            ],
            "video_clip_suggestions": [],
        }

    if base_agent == "visual_treatment":
        title, _ = _topic_text(state)
        return {
            "tone": "高密度科技新闻 + 综艺字幕 + 深色信息卡",
            "color_palette": ["#0A0A0A", "#FFD60A", "#FF3B30", "#2DD4BF"],
            "scenes": [
                {
                    "id": "newsroom_dark",
                    "description": "深色 AI 新闻演播室，屏幕上有数据流和科技公司关键词",
                    "style_keywords": "dark AI newsroom, data screens, cinematic tech lighting",
                    "image_motion_prompt": f"{title}, dark AI newsroom, cinematic",
                    "use_cases": ["hook", "setup", "takeaway"],
                }
            ],
            "motif": {"name": "入场券", "description": "用通行证/闸门隐喻 AI 进入现实业务"},
            "key_protagonist": {"name": title, "youtube_query": title},
            "rules": ["优先真实来源截图、数据动画和 image_motion，code_video 只做少量爆点卡。"],
        }

    if base_agent == "script_planner":
        title, angle = _topic_text(state)
        facts = []
        if state.research_pack:
            facts = [_humanize_fact(f if isinstance(f, str) else f.get("text", str(f))) for f in state.research_pack.facts]
        core = f"表面是{title}，真正要讲的是{angle}"
        return {
            "core_conflict": core,
            "viewer_promise": "看完你能分清今天 AI 热点里，哪一个是真信号，哪一个只是热闹。",
            "storyline": [
                f"反常识开头：{core}",
                f"关键事实：{facts[0] if facts else title}",
                "翻译成人话：它影响谁",
                "给反方：这事可能被高估在哪里",
                "落到判断：观众下一步该看什么",
            ],
            "must_use_facts": [f"fact_{i + 1}" for i in range(min(3, len(facts)))],
            "hook_candidates": [f"{title[:14]}不只是新闻", "今天AI真正变的是落地"],
            "avoid": ["不要流水账", "不要空钩子", "不要说哦不对或反正差不多"],
            "recommended_angle": angle,
        }

    if base_agent == "screenwriter":
        from agents.podcastfy_screenwriter import build_script_payload

        return build_script_payload(state, error)

    if base_agent == "script_editor":
        script = state.final_script
        if not script:
            return {}
        return {
            "title": script.title,
            "hook": script.hook,
            "segments": [
                {
                    "seg_id": seg.seg_id,
                    "order": seg.order,
                    "purpose": seg.purpose,
                    "text": seg.text,
                    "speaker": seg.speaker.value,
                    "estimated_duration": seg.estimated_duration,
                    "visual_style": seg.visual_style,
                    "visual_hint": seg.visual_hint,
                    "expected_comments": seg.expected_comments,
                }
                for seg in script.segments
            ],
            "outro": script.outro,
            "summary": f"LLM fallback editor. error={error}",
        }

    if base_agent == "audience":
        persona_id = agent.split(":", 1)[1] if ":" in agent else "viewer"
        first_seg = state.final_script.segments[0].seg_id if state.final_script and state.final_script.segments else None
        return [
            {
                "persona_id": persona_id,
                "segment_id": first_seg,
                "comment_text": "这个角度可以，别只讲发布会，多讲讲真实落地。",
                "sentiment": "positive",
                "likelihood": 0.65,
                "discussion_potential": 0.7,
            },
            {
                "persona_id": persona_id,
                "segment_id": None,
                "comment_text": "有数据源吗？想看原文。",
                "sentiment": "neutral",
                "likelihood": 0.55,
                "discussion_potential": 0.6,
            },
        ]

    if base_agent == "hook_engineer":
        return []

    if base_agent == "director":
        if not state.final_script:
            return {"shots": []}
        shots = []
        for seg in state.final_script.segments:
            if seg.purpose == "hook":
                overlay = shorten_hook_text(seg.text)
            else:
                overlay = seg.visual_hint or seg.purpose or seg.text[:12]
            engine = seg.visual_style if seg.visual_style in {
                "code_video", "ai_gen", "broll", "clip_search", "screen_capture",
                "reaction", "freeze_frame", "image_motion", "screenshot", "animation", "html_anim",
            } else "image_motion"
            shots.append({
                "segment_id": seg.seg_id,
                "order": seg.order,
                "duration": seg.estimated_duration or 5.0,
                "visual_engine": engine,
                "visual_prompt": overlay,
                "caption_overlay": overlay[:14],
                "scene_anchor_id": "newsroom_dark",
                "scene_position": "continue",
                "transition_in": "cut",
                "transition_out": "whoosh",
            })
        res = state.config.get("output", {}).get("default_resolution", {}).get(state.target_aspect, [1080, 1920])
        return {"aspect": state.target_aspect, "resolution": res, "fps": 30, "shots": shots}

    if base_agent == "critic":
        return {
            "verdict": "pass",
            "scores": {"hook_3s": 0.65, "pacing": 0.65, "consistency": 0.7},
            "issues": [{"severity": "warn", "where": "llm", "what": "使用了 LLM fallback 质检，建议人工复看。"}],
            "should_regenerate": [],
        }

    if base_agent == "publisher":
        title = state.final_script.title if state.final_script else "AI 今日大事"
        return {
            "title": title,
            "description": f"{title}\n\n#AI #人工智能 #科技新闻 #Pipi",
            "hashtags": ["AI", "人工智能", "科技新闻", "Pipi"],
            "cover_text": [title[:18], "Pipi 判断"],
        }

    return None
