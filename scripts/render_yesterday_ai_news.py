"""Render a Pipi pipeline test video from a curated yesterday AI news brief.

This is an offline integration path for testing Pipi's production stack without
waiting on the LLM/scout stages:

PipiState -> voice_pipeline -> visual_pipeline -> editor -> vision_critic

It still uses the project's native state schema, visual engines, subtitles,
timeline composition, snapshots, and decision trace.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agents import editor, vision_critic
from core.decision_trace import export_trace
from core.quality_guards import (
    clean_source_items,
    enforce_script_guards,
    enforce_storyboard_guards,
    ensure_audience_predictions,
    ensure_hook_edits,
    ensure_research_visual_assets,
)
from core.state import (
    ResearchPack,
    Script,
    Segment,
    Shot,
    SourceItem,
    Storyboard,
    Topic,
    TopicScore,
)
from core.studio import Studio
from expression.visual.engine import visual_pipeline
from expression.voice.engine import voice_pipeline


def _source_items() -> list[SourceItem]:
    published = datetime(2026, 5, 5, tzinfo=timezone.utc)
    return [
        SourceItem(
            source="nist",
            source_category="government",
            title="CAISI signs agreements with Google DeepMind, Microsoft, and xAI for frontier AI national security testing",
            url="https://www.nist.gov/news-events/news/2026/05/caisi-signs-agreements-regarding-frontier-ai-national-security-testing",
            summary="美国 CAISI 与三家前沿 AI 公司签署协议，允许发布前安全测试模型。",
            published_at=published,
            metrics={"importance": "national_security"},
        ),
        SourceItem(
            source="businessinsider",
            source_category="enterprise",
            title="Anthropic pushes Claude deeper into finance with dedicated AI agents",
            url="https://www.businessinsider.com/anthropic-ai-agent-tool-wall-street-finance-bank-2026-5",
            summary="Anthropic 推出面向金融工作的智能体，覆盖融资材料、估值、审计等任务。",
            published_at=published,
            metrics={"sector": "financial_services"},
        ),
        SourceItem(
            source="reuters",
            source_category="enterprise_services",
            title="OpenAI and Anthropic ventures in talks to buy AI services firms",
            url="https://www.investing.com/news/stock-market-news/openai-anthropic-ventures-in-talks-to-buy-ai-services-firms-sources-say-4659837",
            summary="模型公司相关企业服务合资公司被报道在谈收购 AI 服务公司。",
            published_at=published,
            metrics={"theme": "services_delivery"},
        ),
        SourceItem(
            source="elevenlabs",
            source_category="startup",
            title="ElevenLabs passes $500M annualized revenue and adds D round investors",
            url="https://elevenlabs.io/blog/500m-arr-and-new-investors",
            summary="ElevenLabs 宣布年化收入超过 5 亿美元，D 轮估值约 110 亿美元。",
            published_at=published,
            metrics={"arr_usd": 500_000_000, "valuation_usd": 11_000_000_000},
        ),
    ]


def _build_script(topic_id: str) -> Script:
    segments = [
        Segment(
            order=1,
            purpose="hook",
            text="AI 抢现实入场券了！",
            estimated_duration=2.8,
            visual_style="freeze_frame",
            caption_style="default",
            intensity=0.95,
            info_score=0.7,
            fun_score=0.7,
            opinion_score=0.9,
            hook_type="contradiction",
        ),
        Segment(
            order=2,
            purpose="setup",
            text="第一件事，美国 CAISI 和 Google DeepMind、微软、xAI 签了新协议。前沿模型发布前，可以先交给政府做国家安全测试。",
            estimated_duration=8.0,
            visual_style="screenshot",
            intensity=0.75,
            info_score=0.9,
            fun_score=0.45,
            opinion_score=0.7,
        ),
        Segment(
            order=3,
            purpose="explain",
            text="注意，这不是发布后补票，是提前验车。以后顶级模型想上路，监管可能先坐进副驾驶。",
            estimated_duration=7.0,
            visual_style="image_motion",
            intensity=0.8,
            info_score=0.8,
            fun_score=0.8,
            opinion_score=0.85,
        ),
        Segment(
            order=4,
            purpose="reveal",
            text="第二件事，Anthropic 把 Claude 往华尔街深处推，推出十个金融智能体，做融资材料、财务模型、审计和估值。",
            estimated_duration=8.0,
            visual_style="screenshot",
            intensity=0.8,
            info_score=0.9,
            fun_score=0.55,
            opinion_score=0.75,
        ),
        Segment(
            order=5,
            purpose="punchline",
            text="以前 AI 是帮你写邮件，现在它盯上的，是投行新人的 Excel 夜班。",
            estimated_duration=6.0,
            visual_style="reaction",
            caption_style="default",
            intensity=0.9,
            info_score=0.65,
            fun_score=0.9,
            opinion_score=0.85,
        ),
        Segment(
            order=6,
            purpose="reveal",
            text="第三件事，OpenAI 和 Anthropic 相关企业服务公司，被报道在谈收购 AI 服务公司。潜台词很直白：卖 API 不够，得把落地团队一起买来。",
            estimated_duration=9.0,
            visual_style="screenshot",
            intensity=0.8,
            info_score=0.9,
            fun_score=0.6,
            opinion_score=0.8,
        ),
        Segment(
            order=7,
            purpose="data",
            text="第四件事，ElevenLabs 说年化收入已经超过五亿美元，D 轮估值到一百一十亿美元。声音 AI 也从玩具，变成企业基础设施。",
            estimated_duration=9.0,
            visual_style="animation",
            intensity=0.8,
            info_score=0.9,
            fun_score=0.5,
            opinion_score=0.75,
        ),
        Segment(
            order=8,
            purpose="takeaway",
            text="所以今天的结论是：AI 正在从炫技阶段，进入部署、监管、交付和赚钱阶段。真正的战场，不在发布会，而在银行、政府和企业流程里。",
            estimated_duration=10.0,
            visual_style="image_motion",
            caption_style="golden_quote",
            intensity=0.9,
            info_score=0.75,
            fun_score=0.65,
            opinion_score=0.95,
        ),
    ]
    return Script(
        topic_id=topic_id,
        title="昨天 AI 圈：模型公司开始抢现实世界的入场券",
        hook="AI 抢现实入场券了！",
        segments=segments,
        outro="你更看好模型能力，还是落地能力？评论区聊聊。",
        estimated_duration=sum(s.estimated_duration for s in segments),
        dialogue_mode="single",
        notes="Offline integration script: curated May 5, 2026 AI news, rendered by Pipi modules.",
    )


def _build_storyboard(script: Script) -> Storyboard:
    overlays = [
        "AI 抢现实入场券",
        "CAISI 官方来源",
        "发布前安全测试",
        "Claude 金融智能体",
        "Excel 夜班危险",
        "企业服务并购",
        "年化收入 $500M+",
        "战场转向流程",
    ]
    shots = []
    engines = [
        "freeze_frame",
        "screenshot",
        "image_motion",
        "screenshot",
        "reaction",
        "screenshot",
        "animation",
        "image_motion",
    ]
    prompts = [
        "AI 抢现实入场券了",
        "https://www.nist.gov/news-events/news/2026/05/caisi-signs-agreements-regarding-frontier-ai-national-security-testing CAISI official announcement",
        "frontier AI model safety testing, government checkpoint, cinematic tech checkpoint",
        "https://www.businessinsider.com/anthropic-ai-agent-tool-wall-street-finance-bank-2026-5 Anthropic finance agents report",
        "Excel 夜班危险",
        "https://www.investing.com/news/stock-market-news/openai-anthropic-ventures-in-talks-to-buy-ai-services-firms-sources-say-4659837 AI services acquisition report",
        '{"chart":"counter","target":500,"label":"ElevenLabs 年化收入","prefix":"$","unit":"M+"}',
        "AI industry moving from demos to regulated enterprise workflows, cinematic newsroom",
    ]
    for segment, overlay, engine, prompt in zip(script.segments, overlays, engines, prompts, strict=True):
        shots.append(
            Shot(
                segment_id=segment.seg_id,
                order=segment.order,
                duration=segment.estimated_duration,
                visual_engine=engine,
                visual_prompt=prompt,
                caption_overlay=overlay,
                transition_in="cut",
                transition_out="whoosh",
            )
        )
    return Storyboard(
        script_id=script.script_id,
        aspect="portrait",
        resolution=(1080, 1920),
        fps=30,
        shots=shots,
        bgm_track=None,
    )


def main() -> None:
    studio = Studio()
    state = studio.make_state(
        user_brief="昨日 AI 大事：从监管、金融、企业服务、声音 AI 变现看行业转向",
        aspect="portrait",
        length=75,
        dialogue_mode="single",
    )
    state.run_id = "run_20260505_pipi_pipeline"
    state.transition("producer")

    items = clean_source_items(_source_items())
    state.raw_items = items
    topic = Topic(
        title="AI 公司开始争夺现实世界的入场券",
        angle="把 2026-05-05 的 AI 大事串成一个判断：行业从模型炫技转向监管准入、企业交付和收入兑现。",
        category="industry_shift",
        source_items=items,
        score=TopicScore(
            novelty=0.8,
            impact=0.9,
            controversy=0.7,
            info_density=0.85,
            fun_potential=0.7,
            total=0.82,
        ),
        why_now="四条新闻同一天指向同一个趋势：AI 的竞争焦点正在从发布会转向真实组织里的部署。",
        keywords=["CAISI", "Anthropic", "OpenAI", "ElevenLabs", "AI services", "finance"],
    )
    state.candidate_topics = [topic]
    state.selected_topic = topic
    state.add_decision(
        agent="trend",
        decision_type="offline_topic_selection",
        chosen=topic.title,
        rationale=topic.why_now,
        confidence=topic.score.total,
    )

    state.research_pack = ResearchPack(
        topic_id=topic.topic_id,
        facts=[
            {"text": "CAISI 与 Google DeepMind、Microsoft、xAI 签署前沿 AI 国家安全测试相关协议。", "url": items[0].url},
            {"text": "Anthropic 推出面向金融场景的 Claude 智能体，覆盖投行、审计、估值等任务。", "url": items[1].url},
            {"text": "OpenAI 和 Anthropic 相关企业服务合资公司被报道在谈收购 AI 服务公司。", "url": items[2].url},
            {"text": "ElevenLabs 宣布年化收入超过 5 亿美元，D 轮估值约 110 亿美元。", "url": items[3].url},
        ],
        numbers=[
            {"label": "CAISI evaluations", "value": "40+", "url": items[0].url},
            {"label": "Anthropic finance agents", "value": "10", "url": items[1].url},
            {"label": "ElevenLabs 年化收入", "value": "$500M+", "url": items[3].url},
            {"label": "ElevenLabs D 轮估值", "value": "$11B", "url": items[3].url},
        ],
        backstory="模型能力本身仍重要，但企业客户和监管机构更关心安全、交付、合规和实际 ROI。",
        counter_views=["这些新闻还不能证明模型能力竞争结束，只说明商业化链条正在补齐。"],
    )
    state.research_pack = ensure_research_visual_assets(state.research_pack, topic)
    state.add_decision(
        agent="researcher",
        decision_type="offline_research_pack",
        chosen={"facts": len(state.research_pack.facts), "numbers": len(state.research_pack.numbers)},
        confidence=0.8,
    )

    script = enforce_script_guards(_build_script(topic.topic_id), state.dialogue_mode)
    state.draft_script = script
    state.final_script = script
    state.add_decision(
        agent="screenwriter",
        decision_type="offline_script",
        chosen={"title": script.title, "segments": len(script.segments)},
        confidence=0.75,
    )

    ensure_audience_predictions(state)
    ensure_hook_edits(state)

    state.storyboard = enforce_storyboard_guards(
        _build_storyboard(state.final_script),
        state.final_script,
        state.research_pack,
        (1080, 1920),
    )
    state.add_decision(
        agent="director",
        decision_type="offline_storyboard",
        chosen={
            "shots": len(state.storyboard.shots),
            "engines": sorted({sh.visual_engine for sh in state.storyboard.shots}),
            "resolution": list(state.storyboard.resolution),
        },
        confidence=0.8,
    )

    for phase, fn in [
        ("voice", voice_pipeline),
        ("visual", visual_pipeline),
        ("editor", editor.run),
        ("vision_critic", vision_critic.run),
    ]:
        state.transition(phase)
        state = fn(state)

    run_dir = Path(state.config.get("data_dir", "./data")) / "runs" / state.run_id
    state.save_snapshot(Path(state.config.get("data_dir", "./data")))
    export_trace(state, run_dir)
    print(state.render_output.video_path if state.render_output else "")
    print(f"errors={len(state.errors)} decisions={len(state.decisions)}")


if __name__ == "__main__":
    main()
