"""Render the shared AI-news AB prompt through Pipi's native pipeline.

This runner intentionally keeps the upstream Pipi path intact:

shared prompt JSON -> PipiState -> voice_pipeline -> visual_pipeline -> editor -> critic

It bypasses only the live scouting/LLM writing stages so every benchmarked
project receives the same facts and narrative spine.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


BENCH_DIR = Path(__file__).resolve().parent
ROOT = BENCH_DIR.parents[1]
DEFAULT_PROMPT = BENCH_DIR / "prompts" / "ai_news_20260506.json"
RESULTS_DIR = BENCH_DIR / "results" / "pipi"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agents import critic, editor, vision_critic
from core.decision_trace import export_trace
from core.quality_guards import enforce_storyboard_guards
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
from quality.scorecard import write_scorecard


def _load_prompt(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _published_at(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value).replace(tzinfo=timezone.utc)


def _source_items(payload: dict[str, Any]) -> list[SourceItem]:
    items = []
    for source in payload["sources"]:
        items.append(
            SourceItem(
                source=source["source"].lower(),
                source_category=source.get("category"),
                title=source["title"],
                url=source["url"],
                summary=source.get("summary_cn"),
                published_at=_published_at(source.get("published_at")),
                metrics=source.get("metrics", {}),
                raw=source,
            )
        )
    return items


def _build_script(payload: dict[str, Any], topic_id: str) -> Script:
    segments = []
    for item in payload["segments_cn"]:
        segments.append(
            Segment(
                order=item["order"],
                purpose=item["purpose"],
                text=item["text"],
                estimated_duration=float(item["duration"]),
                visual_style="code_video",
                visual_hint=item["overlay"],
                caption_style="golden_quote" if item["purpose"] in {"hook", "takeaway", "punchline"} else "default",
                intensity=0.9 if item["purpose"] in {"hook", "takeaway"} else 0.75,
                info_score=0.9,
                fun_score=0.65,
                opinion_score=0.85,
                hook_type="industry_shift" if item["purpose"] == "hook" else None,
            )
        )
    return Script(
        topic_id=topic_id,
        title=payload["title_cn"],
        hook=segments[0].text,
        segments=segments,
        outro="你觉得 AI 的护城河是在模型能力，还是在真实流程里？评论区聊聊。",
        estimated_duration=sum(s.estimated_duration for s in segments),
        dialogue_mode="single",
        notes=f"AB benchmark fixed prompt: {payload['id']}",
    )


def _build_storyboard(script: Script, payload: dict[str, Any]) -> Storyboard:
    shots = []
    by_order = {segment.order: segment for segment in script.segments}
    source_by_key = {
        "nist": payload["sources"][0],
        "anthropic": payload["sources"][1],
        "google": payload["sources"][2],
        "openai": payload["sources"][3],
    }

    def add(order: int, duration: float, engine: str, prompt: str, overlay: str = "") -> None:
        segment = by_order[order]
        shots.append(
            Shot(
                segment_id=segment.seg_id,
                order=len(shots) + 1,
                duration=duration,
                visual_engine=engine,
                visual_prompt=prompt,
                caption_overlay=overlay,
                transition_in="cut",
                transition_out="cut",
            )
        )

    add(1, 2.8, "freeze_frame", "模型进真实世界闸口", "AI 进入闸口")
    add(2, 4.2, "screenshot", f"{source_by_key['nist']['url']} {source_by_key['nist']['title']}", "CAISI 安全测试")
    add(2, 3.8, "animation", json.dumps({"chart": "counter", "target": 40, "label": "CAISI 已完成评估", "unit": "+"}, ensure_ascii=False), "40+ 次评估")
    add(3, 7.0, "code_video", "顶级模型从发布会产品，变成关键基础设施验收对象", "从发布会到验收")
    add(4, 4.4, "screenshot", f"{source_by_key['anthropic']['url']} {source_by_key['anthropic']['title']}", "Claude 进金融")
    add(4, 3.6, "animation", json.dumps({"chart": "counter", "target": 10, "label": "金融智能体模板", "unit": "个"}, ensure_ascii=False), "10 个金融智能体")
    add(5, 6.0, "code_video", "AI 真正盯上的不是邮件，是银行和基金里最耗人的流程", "入口是流程")
    add(6, 4.2, "screenshot", f"{source_by_key['google']['url']} {source_by_key['google']['title']}", "Google AI 教育基金")
    add(6, 4.8, "animation", json.dumps({"chart": "bar", "title": "Google AI 教育扩展", "unit": "", "data": {"资金 $10M": 10, "覆盖 19 国": 19, "人群 4.7M": 4.7}}, ensure_ascii=False), "$10M / 19 国")
    add(7, 4.2, "screenshot", f"{source_by_key['openai']['url']} {source_by_key['openai']['title']}", "语音 AI 拼延迟")
    add(7, 3.8, "image_motion", "low latency voice AI product experience, waveform interface, realistic product demo, stable still frame", "")
    add(8, 10.0, "code_video", "准入、场景、普及和体验，决定 AI 的下一条护城河", "护城河在流程里")

    return Storyboard(
        script_id=script.script_id,
        aspect="portrait",
        resolution=(1080, 1920),
        fps=30,
        shots=shots,
        bgm_track=None,
    )


def render(prompt_path: Path, run_id: str) -> Path:
    payload = _load_prompt(prompt_path)
    studio = Studio(ROOT)
    state = studio.make_state(
        user_brief=payload["angle_cn"],
        aspect="portrait",
        length=int(sum(item["duration"] for item in payload["segments_cn"])),
        dialogue_mode="single",
    )
    state.config["data_dir"] = str((ROOT / state.config.get("data_dir", "./data")).resolve())
    state.run_id = run_id
    state.transition("producer")

    items = _source_items(payload)
    state.raw_items = items
    topic = Topic(
        title=payload["title_cn"],
        angle=payload["angle_cn"],
        category="daily_ai_news",
        source_items=items,
        score=TopicScore(
            novelty=0.8,
            impact=0.85,
            controversy=0.55,
            info_density=0.9,
            fun_potential=0.65,
            total=0.8,
        ),
        why_now=payload["coverage_window"],
        keywords=["CAISI", "Anthropic", "Google", "OpenAI", "AI agents", "voice AI"],
    )
    state.candidate_topics = [topic]
    state.selected_topic = topic
    state.add_decision(
        agent="trend",
        decision_type="ab_fixed_topic",
        chosen=topic.title,
        rationale=payload["coverage_window"],
        confidence=topic.score.total,
    )

    state.research_pack = ResearchPack(
        topic_id=topic.topic_id,
        facts=[source.get("summary_cn", source["title"]) for source in payload["sources"]],
        numbers=[
            {"label": "CAISI evaluations", "value": "40+"},
            {"label": "Anthropic finance agents", "value": "10"},
            {"label": "Google AI education fund", "value": "$10M"},
            {"label": "Google AI education reach", "value": "4.7M"},
        ],
        backstory=payload["angle_cn"],
        counter_views=["今日样本仍偏企业和官方发布，不代表消费端 AI 没有变化。"],
        screenshot_targets=[
            {"url": source["url"], "purpose": source["title"]}
            for source in payload["sources"]
        ],
        animation_data=[
            {"chart": "counter", "target": 40, "label": "CAISI 已完成评估", "unit": "+"},
            {"chart": "counter", "target": 10, "label": "金融智能体模板", "unit": "个"},
            {"chart": "bar", "title": "Google AI 教育扩展", "unit": "", "data": {"资金 $10M": 10, "覆盖 19 国": 19, "人群 4.7M": 4.7}},
        ],
    )
    state.add_decision(
        agent="researcher",
        decision_type="ab_fixed_research_pack",
        chosen={"facts": len(state.research_pack.facts), "numbers": len(state.research_pack.numbers)},
        confidence=0.85,
    )

    script = _build_script(payload, topic.topic_id)
    state.draft_script = script
    state.final_script = script
    state.add_decision(
        agent="screenwriter",
        decision_type="ab_fixed_script",
        chosen={"title": script.title, "segments": len(script.segments)},
        confidence=0.8,
    )

    state.storyboard = enforce_storyboard_guards(
        _build_storyboard(script, payload),
        script,
        state.research_pack,
        (1080, 1920),
    )
    state.add_decision(
        agent="director",
        decision_type="ab_fixed_storyboard",
        chosen={"shots": len(state.storyboard.shots), "engine": "code_video"},
        confidence=0.8,
    )

    for phase, fn in [
        ("voice", voice_pipeline),
        ("visual", visual_pipeline),
        ("editor", editor.run),
        ("critic", critic.run),
        ("vision_critic", vision_critic.run),
    ]:
        state.transition(phase)
        state = fn(state)

    run_dir = Path(state.config.get("data_dir", "./data")) / "runs" / state.run_id
    state.save_snapshot(Path(state.config.get("data_dir", "./data")))
    export_trace(state, run_dir)
    scorecard_path = write_scorecard(state, run_dir / "scorecard.json")

    if not state.render_output:
        raise SystemExit(f"Pipi did not produce render_output; errors={len(state.errors)}")

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    result_path = RESULTS_DIR / f"{payload['id']}.mp4"
    shutil.copy2(state.render_output.video_path, result_path)
    shutil.copy2(scorecard_path, result_path.with_suffix(".scorecard.json"))
    print(result_path)
    print(f"errors={len(state.errors)} decisions={len(state.decisions)}")
    return result_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Render the shared AI-news AB prompt with Pipi.")
    parser.add_argument("--prompt", type=Path, default=DEFAULT_PROMPT)
    parser.add_argument("--run-id", default="run_20260506_ab_pipi")
    args = parser.parse_args()
    render(args.prompt, args.run_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
