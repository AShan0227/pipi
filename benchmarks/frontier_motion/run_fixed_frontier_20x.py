"""Run a deterministic 20x frontier-editorial motion render benchmark.

The live full-chain benchmark is useful for pipeline reliability, but it is too
dependent on changing topics/materials to optimize a specific motion language.
This runner fixes the story spine and exercises the production render chain:

PipiState -> motion_prompt_planner -> motion_designer -> voice -> visual -> editor

Every run writes a video, contact sheet, state, and frontier motion score.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT_DIR = ROOT / "benchmarks" / "frontier_motion" / "results"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agents import editor, motion_designer, motion_prompt_planner, vision_critic
from benchmarks.frontier_motion.run_frontier_motion_iterations import (
    _contact_sheet,
    _frontier_motion_score,
    _safe_copy,
    _write_summary,
)
from core.decision_trace import export_trace
from core.state import ResearchPack, Script, Segment, Shot, SourceItem, Storyboard, Topic, TopicScore
from core.studio import Studio
from expression.visual.engine import visual_pipeline
from expression.voice.engine import voice_pipeline
from quality.scorecard import score_state, write_scorecard


def _segment(order: int, purpose: str, text: str, visual_hint: str, duration: float) -> Segment:
    return Segment(
        seg_id=f"seg_frontier_{order}",
        order=order,
        purpose=purpose,
        text=text,
        visual_hint=visual_hint,
        estimated_duration=duration,
        visual_style="image_motion",
        caption_style="golden_quote" if purpose in {"hook", "takeaway", "punchline"} else "default",
        intensity=0.85,
        info_score=0.85,
        fun_score=0.78,
        opinion_score=0.88,
    )


def _build_state(studio: Studio, run_id: str, *, length: int, motion_provider: str) -> Any:
    state = studio.make_state(
        user_brief="固定前沿部式 AI 产品评论动效压力测试：DeepSeek、Claude Code、OpenAI 对比。",
        aspect="portrait",
        length=length,
        dialogue_mode=None,
    )
    state.run_id = run_id
    state.config.setdefault("output", {}).setdefault("motion_renderer", {})["enabled"] = True
    state.config.setdefault("output", {}).setdefault("motion_renderer", {})["provider"] = motion_provider
    state.config.setdefault("output", {}).setdefault("motion_renderer", {})["apply_to_existing_material"] = True
    state.config.setdefault("output", {}).setdefault("motion_renderer", {})["fallback_provider"] = "native"
    state.config.setdefault("output", {}).setdefault("motion_renderer", {})["timeout_seconds"] = 360
    state.config.setdefault("motion_prompt_planner", {})["enabled"] = True
    state.config.setdefault("motion_designer", {})["enabled"] = True
    state.config.setdefault("audience_simulation", {})["enabled"] = False

    sources = [
        SourceItem(
            source="official",
            title="DeepSeek GitHub organization",
            url="https://github.com/deepseek-ai",
            summary="DeepSeek open-source model and tooling repositories.",
        ),
        SourceItem(
            source="official",
            title="Anthropic Claude Code",
            url="https://www.anthropic.com/claude-code",
            summary="Claude Code product page.",
        ),
        SourceItem(
            source="official",
            title="OpenAI platform",
            url="https://platform.openai.com/",
            summary="OpenAI developer platform.",
        ),
    ]
    topic = Topic(
        title="DeepSeek、Claude Code、OpenAI 工具对比",
        angle="同样是 AI 编程工具，差距不只在模型名，而在上下文、缓存、工作流和本地部署门槛。",
        category="ai_tools",
        source_items=sources,
        score=TopicScore(novelty=0.8, impact=0.85, controversy=0.75, info_density=0.85, fun_potential=0.8, total=0.82),
        keywords=["DeepSeek", "Claude Code", "OpenAI", "AI coding", "local deploy"],
    )
    state.raw_items = sources
    state.candidate_topics = [topic]
    state.selected_topic = topic
    state.research_pack = ResearchPack(
        topic_id=topic.topic_id,
        facts=[
            "DeepSeek has public GitHub repositories and an open-source ecosystem.",
            "Claude Code is positioned as an agentic coding tool.",
            "OpenAI platform remains a broad API and product ecosystem.",
        ],
        numbers=[
            {"label": "context", "value": "百万上下文"},
            {"label": "cache", "value": "命中率低"},
        ],
        screenshot_targets=[
            {"url": "https://github.com/deepseek-ai", "purpose": "DeepSeek GitHub evidence"},
            {"url": "https://www.anthropic.com/claude-code", "purpose": "Claude Code product evidence"},
            {"url": "https://platform.openai.com/", "purpose": "OpenAI platform evidence"},
        ],
        counter_views=["不能只用模型名判断工具体验，真实 workflow 才是关键。"],
    )

    segments = [
        _segment(1, "hook", "DeepSeek 这次像是把 AI 编程工具，直接扔进了百万上下文的竞技场。", "DeepSeek、Claude Code、OpenAI 图标舞台", 2.8),
        _segment(2, "evidence", "先看来源，不是营销图，是 DeepSeek 自己的开源入口和仓库生态。", "DeepSeek GitHub 来源截图", 4.0),
        _segment(3, "setup", "一边是 DeepSeek 本地和开源路线，另一边是 Claude Code 的产品化路线。", "DeepSeek vs Claude Code 对比", 4.0),
        _segment(4, "data", "真正刺眼的是这个指标：上下文很大，但缓存命中率低，体验会被直接拖慢。", "百万上下文 缓存命中率低", 4.2),
        _segment(5, "reveal", "但问题是，大学生要的不是发布会参数，而是能不能稳定、省钱、本地跑起来。", "观点反转 本地部署", 4.4),
        _segment(6, "evidence", "再把 OpenAI 放进来，你会发现它强在生态，但本地可控性不是同一套逻辑。", "OpenAI 平台来源截图", 4.0),
        _segment(7, "takeaway", "所以结论很简单：别只看谁更顶流，要看谁更适合你的工作流。", "结论 工作流", 4.0),
    ]
    script = Script(
        script_id="scr_frontier_fixed",
        topic_id=topic.topic_id,
        title="DeepSeek、Claude Code 和 OpenAI，谁更适合本地工作流？",
        hook=segments[0].text,
        segments=segments,
        outro="你会选开源可控，还是产品体验？评论区聊聊。",
        estimated_duration=sum(s.estimated_duration for s in segments),
    )
    state.draft_script = script
    state.final_script = script

    shots = [
        Shot(shot_id="shot_hook", segment_id=segments[0].seg_id, order=1, duration=2.8, visual_engine="image_motion", visual_prompt="DeepSeek Claude Code OpenAI app icons on a dark blue tech stage, no official logo recreation, editorial product comparison"),
        Shot(shot_id="shot_source_deepseek", segment_id=segments[1].seg_id, order=2, duration=4.0, visual_engine="screenshot", visual_prompt='{"kind":"web_screenshot","url":"https://github.com/deepseek-ai","title":"DeepSeek GitHub"}'),
        Shot(shot_id="shot_compare", segment_id=segments[2].seg_id, order=3, duration=4.0, visual_engine="code_video", visual_prompt='{"visual_spec":"pipi.v1","component":"compare_card","title":"DeepSeek vs Claude Code","items":["开源路线","产品化路线"]}'),
        Shot(shot_id="shot_metric", segment_id=segments[3].seg_id, order=4, duration=4.2, visual_engine="code_video", visual_prompt='{"visual_spec":"pipi.v1","component":"data_card","title":"百万上下文 / 缓存命中率低","metrics":{"context":"百万","cache":"低"}}'),
        Shot(shot_id="shot_turn", segment_id=segments[4].seg_id, order=5, duration=4.4, visual_engine="image_motion", visual_prompt="AI coding workflow laptop terminal local deployment, dark blue editorial style, no text"),
        Shot(shot_id="shot_source_openai", segment_id=segments[5].seg_id, order=6, duration=4.0, visual_engine="screenshot", visual_prompt='{"kind":"web_screenshot","url":"https://platform.openai.com/","title":"OpenAI Platform"}'),
        Shot(shot_id="shot_takeaway", segment_id=segments[6].seg_id, order=7, duration=4.0, visual_engine="reaction", visual_prompt="final editorial takeaway, stacked product cards, no text"),
    ]
    state.storyboard = Storyboard(script_id=script.script_id, aspect="portrait", resolution=(1080, 1920), fps=30, shots=shots)
    return state


def _row_from_state(state: Any, elapsed: float, out_dir: Path) -> dict[str, Any]:
    artifacts_dir = out_dir / "artifacts" / state.run_id
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    scorecard_path = write_scorecard(state, artifacts_dir / "scorecard.json")
    trace_path = export_trace(state, artifacts_dir)
    state_path = artifacts_dir / "state_final.json"
    state_path.write_text(state.model_dump_json(indent=2), encoding="utf-8")
    copied_video = _safe_copy(state.render_output.video_path if state.render_output else None, artifacts_dir)
    contact_path = _contact_sheet(copied_video, artifacts_dir / "contact_sheet.jpg")
    card = score_state(state)
    frontier = _frontier_motion_score(state)
    severe_errors = [
        err for err in state.errors
        if str(getattr(err, "severity", "")).lower() == "error"
    ]
    motion_ok = (
        bool(copied_video)
        and not severe_errors
        and frontier["frontier_motion_score"] >= 85
        and not frontier.get("gaps")
    )
    return {
        "run_id": state.run_id,
        "ok": motion_ok,
        "elapsed_seconds": round(elapsed, 2),
        "video_path": copied_video,
        "contact_sheet": contact_path,
        "state_path": str(state_path),
        "trace_path": str(trace_path),
        "scorecard_path": str(scorecard_path),
        "score": card.get("score", 0),
        "grade": card.get("grade"),
        "issues": card.get("issues", []),
        "errors": [err.model_dump(mode="json") for err in state.errors[:8]],
        "frontier_motion": frontier,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run deterministic frontier motion 20x render benchmark.")
    parser.add_argument("--count", type=int, default=20)
    parser.add_argument("--length", type=int, default=35)
    parser.add_argument("--profile", default="experimental")
    parser.add_argument("--motion-provider", default="revideo")
    parser.add_argument("--out-dir", type=Path, default=None)
    parser.add_argument("--prefix", default="frontier_fixed")
    args = parser.parse_args()

    os.environ.setdefault("PIPI_WHISPER_LOCAL_ONLY", "1")
    os.environ["PIPI_PIPELINE_PROFILE"] = args.profile
    os.environ["PIPI_MOTION_RENDERER_PROVIDER"] = args.motion_provider
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = (args.out_dir or DEFAULT_OUT_DIR / f"fixed20_{stamp}").resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = out_dir / "runs.jsonl"
    summary_path = out_dir / "summary.json"

    studio = Studio(ROOT)
    studio.set_profile(args.profile)
    rows: list[dict[str, Any]] = []
    for index in range(1, args.count + 1):
        run_id = f"{args.prefix}_{stamp}_{index:02d}"
        started = time.time()
        try:
            state = _build_state(studio, run_id, length=args.length, motion_provider=args.motion_provider)
            for phase, fn in [
                ("motion_prompt_planner", motion_prompt_planner.run),
                ("motion_designer", motion_designer.run),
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
            row = _row_from_state(state, time.time() - started, out_dir)
        except Exception as exc:  # noqa: BLE001
            row = {
                "run_id": run_id,
                "ok": False,
                "elapsed_seconds": round(time.time() - started, 2),
                "score": 0,
                "grade": "F",
                "issues": [f"{type(exc).__name__}: {exc}"],
                "errors": [],
                "frontier_motion": {"frontier_motion_score": 0, "gaps": ["deterministic render failed"]},
            }
        rows.append(row)
        with jsonl_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
        _write_summary(rows, summary_path)
        fm = row.get("frontier_motion") or {}
        print(
            f"[{index}/{args.count}] score={row.get('score')} "
            f"frontier={fm.get('frontier_motion_score')} "
            f"motion_layered={fm.get('motion_layered')} ok={row.get('ok')} run_id={run_id}",
            flush=True,
        )
        if fm.get("gaps"):
            print(f"  gaps: {fm.get('gaps')[:3]}", flush=True)

    _write_summary(rows, summary_path)
    print(summary_path)
    return 0 if all(row.get("ok") for row in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
