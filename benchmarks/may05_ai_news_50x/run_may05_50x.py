"""Run 50 lightweight data regressions for the 2026-05-05 AI-news theme.

This benchmark deliberately avoids rendering 50 full videos. It stress-tests the
core planning data path and attaches metrics from the already-rendered May 5
Pipi sample, so iteration stays fast enough to rerun after each feature change.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


BENCH_DIR = Path(__file__).resolve().parent
ROOT = BENCH_DIR.parents[1]
RESULTS_DIR = BENCH_DIR / "results"
REAL_RUN_DIR = ROOT / "data" / "runs" / "run_20260505_pipi_pipeline"
REAL_VIDEO = REAL_RUN_DIR / "final.mp4"
REAL_TRACE = REAL_RUN_DIR / "decision_trace.json"
REAL_STATE = REAL_RUN_DIR / "state_vision_critic.json"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.state import (  # noqa: E402
    PipiState,
    ResearchPack,
    Script,
    Segment,
    Shot,
    SourceItem,
    Storyboard,
    Topic,
    TopicScore,
)
from core.studio import Studio  # noqa: E402
from core.quality_guards import (  # noqa: E402
    clean_source_items,
    enforce_script_guards,
    enforce_storyboard_guards,
    ensure_audience_predictions,
    ensure_hook_edits,
    ensure_research_visual_assets,
)


VALID_VISUAL_ENGINES = {
    "code_video",
    "ai_gen",
    "broll",
    "clip_search",
    "screen_capture",
    "reaction",
    "freeze_frame",
    "image_motion",
    "screenshot",
    "animation",
}


@dataclass(frozen=True)
class Finding:
    severity: str
    area: str
    code: str
    message: str

    def as_dict(self) -> dict[str, str]:
        return {
            "severity": self.severity,
            "area": self.area,
            "code": self.code,
            "message": self.message,
        }


def base_sources() -> list[dict[str, Any]]:
    return [
        {
            "source": "nist",
            "source_category": "government",
            "title": "CAISI signs agreements with Google DeepMind, Microsoft, and xAI for frontier AI national security testing",
            "url": "https://www.nist.gov/news-events/news/2026/05/caisi-signs-agreements-regarding-frontier-ai-national-security-testing",
            "summary": "美国 CAISI 与三家前沿 AI 公司签署协议，允许发布前安全测试模型；官方称已完成 40 多次相关评估。",
            "published_at": "2026-05-05",
            "metrics": {"importance": "national_security", "evaluations": "40+"},
        },
        {
            "source": "anthropic",
            "source_category": "enterprise",
            "title": "Anthropic launches Claude agents for financial services",
            "url": "https://www.anthropic.com/news/finance-agents",
            "summary": "Anthropic 推出面向金融服务的 10 个智能体模板，覆盖融资材料、KYC、月结、估值、审计等任务。",
            "published_at": "2026-05-05",
            "metrics": {"agent_templates": 10, "benchmark": "64.37%"},
        },
        {
            "source": "reuters",
            "source_category": "enterprise_services",
            "title": "OpenAI and Anthropic ventures in talks to buy AI services firms",
            "url": "https://www.investing.com/news/stock-market-news/openai-anthropic-ventures-in-talks-to-buy-ai-services-firms-sources-say-4659837",
            "summary": "OpenAI 和 Anthropic 相关企业服务公司被报道在谈收购 AI 服务公司，说明模型公司正在补齐落地交付能力。",
            "published_at": "2026-05-05",
            "metrics": {"theme": "services_delivery"},
        },
        {
            "source": "elevenlabs",
            "source_category": "startup",
            "title": "ElevenLabs passes $500M annualized revenue and adds D round investors",
            "url": "https://elevenlabs.io/blog/500m-arr-and-new-investors",
            "summary": "ElevenLabs 宣布年化收入超过 5 亿美元，D 轮估值约 110 亿美元，声音 AI 进入企业基础设施阶段。",
            "published_at": "2026-05-05",
            "metrics": {"arr_usd": 500_000_000, "valuation_usd": 11_000_000_000},
        },
    ]


def mutate_sources(index: int) -> list[SourceItem]:
    rows = [dict(item) for item in base_sources()]
    if index % 7 == 0:
        rows = rows[1:] + rows[:1]
    if index % 10 == 0:
        rows.append(dict(rows[0]))
    if index % 13 == 0 and len(rows) > 1:
        rows[1]["summary"] = ""
    if index % 17 == 0 and len(rows) > 2:
        rows[2]["url"] = ""

    items = []
    for row in rows:
        published = datetime.fromisoformat(row["published_at"]).replace(tzinfo=timezone.utc)
        items.append(
            SourceItem(
                source=row["source"],
                source_category=row["source_category"],
                title=row["title"],
                url=row["url"],
                summary=row.get("summary"),
                published_at=published,
                metrics=row.get("metrics", {}),
                raw=row,
            )
        )
    return clean_source_items(items)


def build_topic(items: list[SourceItem]) -> Topic:
    return Topic(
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


def build_research(topic: Topic) -> ResearchPack:
    urls = [item.url for item in topic.source_items]
    pack = ResearchPack(
        topic_id=topic.topic_id,
        facts=[
            {"text": "CAISI 与 Google DeepMind、Microsoft、xAI 签署前沿 AI 国家安全测试相关协议。", "url": urls[0] if len(urls) > 0 else None},
            {"text": "Anthropic 推出面向金融场景的 10 个 Claude 智能体，覆盖投行、审计、估值等任务。", "url": urls[1] if len(urls) > 1 else None},
            {"text": "OpenAI 和 Anthropic 相关企业服务合资公司被报道在谈收购 AI 服务公司。", "url": urls[2] if len(urls) > 2 else None},
            {"text": "ElevenLabs 宣布年化收入超过 5 亿美元，D 轮估值约 110 亿美元。", "url": urls[3] if len(urls) > 3 else None},
        ],
        numbers=[
            {"label": "CAISI frontier-model evaluations", "value": "40+", "url": urls[0] if len(urls) > 0 else None},
            {"label": "Anthropic finance agents", "value": "10", "url": urls[1] if len(urls) > 1 else None},
            {"label": "ElevenLabs 年化收入", "value": "$500M+", "url": urls[3] if len(urls) > 3 else None},
            {"label": "ElevenLabs D 轮估值", "value": "$11B", "url": urls[3] if len(urls) > 3 else None},
        ],
        backstory="模型能力本身仍重要，但企业客户和监管机构更关心安全、交付、合规和实际 ROI。",
        counter_views=["这些新闻还不能证明模型能力竞争结束，只说明商业化链条正在补齐。"],
    )
    return ensure_research_visual_assets(pack, topic)


def build_script(topic_id: str, target_length: int) -> Script:
    base = [
        ("hook", "AI 抢现实入场券了！", 2.8, "昨天关键词：入场券", "contradiction", "freeze_frame"),
        ("setup", "第一件事，美国 CAISI 和 Google DeepMind、微软、xAI 签了新协议。前沿模型发布前，可以先交给政府做国家安全测试。", 8.0, "CAISI × 三大模型公司", None, "screenshot"),
        ("explain", "注意，这不是发布后补票，是提前验车。以后顶级模型想上路，监管可能先坐进副驾驶。", 7.0, "发布前安全测试", None, "image_motion"),
        ("reveal", "第二件事，Anthropic 把 Claude 往华尔街深处推，推出十个金融智能体，做融资材料、财务模型、审计和估值。", 8.0, "Claude 进华尔街", None, "screenshot"),
        ("punchline", "以前 AI 是帮你写邮件，现在它盯上的，是投行新人的 Excel 夜班。", 6.0, "Excel 夜班危险了", None, "reaction"),
        ("reveal", "第三件事，OpenAI 和 Anthropic 相关企业服务公司，被报道在谈收购 AI 服务公司。潜台词很直白：卖 API 不够，得把落地团队一起买来。", 9.0, "卖 API 不够了", None, "screenshot"),
        ("data", "第四件事，ElevenLabs 说年化收入已经超过五亿美元，D 轮估值到一百一十亿美元。声音 AI 也从玩具，变成企业基础设施。", 9.0, "年化收入 $500M+", None, "animation"),
        ("takeaway", "所以今天的结论是：AI 正在从炫技阶段，进入部署、监管、交付和赚钱阶段。真正的战场，不在发布会，而在银行、政府和企业流程里。", 10.0, "战场转向流程", None, "image_motion"),
    ]
    scale = target_length / sum(item[2] for item in base)
    segments = []
    for order, (purpose, text, duration, overlay, hook_type, visual_style) in enumerate(base, start=1):
        segments.append(
            Segment(
                order=order,
                purpose=purpose,
                text=text,
                estimated_duration=round(duration * scale, 2),
                visual_style=visual_style,
                visual_hint=overlay,
                caption_style="golden_quote" if purpose in {"hook", "punchline", "takeaway"} else "default",
                intensity=0.9 if purpose in {"hook", "takeaway"} else 0.75,
                info_score=0.85,
                fun_score=0.65,
                opinion_score=0.85,
                hook_type=hook_type,
            )
        )
    script = Script(
        topic_id=topic_id,
        title="昨天 AI 圈：模型公司开始抢现实世界的入场券",
        hook=segments[0].text,
        segments=segments,
        outro="你更看好模型能力，还是落地能力？评论区聊聊。",
        estimated_duration=sum(s.estimated_duration for s in segments),
        dialogue_mode="single",
        notes="May 5 fixed-theme 50x data regression.",
    )
    return enforce_script_guards(script, "single")


def build_storyboard(script: Script, resolution: tuple[int, int]) -> Storyboard:
    shots = []
    for segment in script.segments:
        overlay = segment.visual_hint or segment.purpose
        shots.append(
            Shot(
                segment_id=segment.seg_id,
                order=segment.order,
                duration=segment.estimated_duration,
                visual_engine=segment.visual_style,
                visual_prompt=overlay,
                caption_overlay=overlay,
                transition_in="cut",
                transition_out="whoosh",
            )
        )
    return Storyboard(
        script_id=script.script_id,
        aspect="portrait",
        resolution=resolution,
        fps=30,
        shots=shots,
        bgm_track=None,
    )


def load_real_video_metrics() -> dict[str, Any]:
    if not REAL_VIDEO.exists():
        return {"exists": False}
    raw = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(REAL_VIDEO),
        ],
        text=True,
    )
    payload = json.loads(raw)
    video = next((s for s in payload["streams"] if s["codec_type"] == "video"), {})
    audio = next((s for s in payload["streams"] if s["codec_type"] == "audio"), {})
    return {
        "exists": True,
        "path": str(REAL_VIDEO),
        "duration_seconds": round(float(payload["format"]["duration"]), 2),
        "size_mb": round(int(payload["format"]["size"]) / 1_048_576, 2),
        "bit_rate": int(payload["format"].get("bit_rate", 0)),
        "resolution": f"{video.get('width', 0)}x{video.get('height', 0)}",
        "has_audio": bool(audio),
        "audio_codec": audio.get("codec_name"),
        "video_codec": video.get("codec_name"),
    }


def load_real_state_summary() -> dict[str, Any]:
    out = {
        "state_exists": REAL_STATE.exists(),
        "trace_exists": REAL_TRACE.exists(),
        "render_has_subtitles": None,
        "trace_predictions": 0,
        "trace_hook_edits": 0,
        "trace_errors": 0,
    }
    if REAL_STATE.exists():
        state = json.loads(REAL_STATE.read_text(encoding="utf-8"))
        render = state.get("render_output") or {}
        out["render_has_subtitles"] = render.get("has_subtitles")
        out["state_errors"] = len(state.get("errors") or [])
        out["state_decisions"] = len(state.get("decisions") or [])
    if REAL_TRACE.exists():
        trace = json.loads(REAL_TRACE.read_text(encoding="utf-8"))
        out["trace_predictions"] = len(trace.get("predictions") or [])
        out["trace_hook_edits"] = len(trace.get("hook_edits") or [])
        out["trace_errors"] = len(trace.get("errors") or [])
    return out


def add(condition: bool, findings: list[Finding], severity: str, area: str, code: str, message: str) -> None:
    if condition:
        findings.append(Finding(severity, area, code, message))


def validate_state(state: PipiState, config_resolution: tuple[int, int], real_metrics: dict[str, Any], real_state: dict[str, Any]) -> list[Finding]:
    findings: list[Finding] = []
    sources = state.raw_items
    urls = [item.url for item in sources if item.url]

    add(len(sources) < 4, findings, "P0", "source", "source_count_low", "5.5 主题至少需要 4 条核心来源。")
    add(any(not item.url for item in sources), findings, "P1", "source", "source_missing_url", "存在 source URL 为空，后续溯源/截图会断。")
    add(any(not (item.summary or "").strip() for item in sources), findings, "P2", "source", "source_missing_summary", "存在 source summary 为空，研究包质量会下降。")
    add(len(urls) != len(set(urls)), findings, "P2", "source", "source_duplicate_url", "存在重复 URL，需要去重逻辑。")

    topic = state.selected_topic
    add(topic is None, findings, "P0", "topic", "topic_missing", "没有 selected_topic。")
    if topic:
        add(not (0 <= topic.score.total <= 1), findings, "P0", "topic", "topic_score_invalid", "TopicScore.total 不在 0-1。")
        add(len(topic.source_items) < 4, findings, "P1", "topic", "topic_sources_low", "选题没有挂够来源，可信度不足。")

    pack = state.research_pack
    add(pack is None, findings, "P0", "research", "research_missing", "没有 research_pack。")
    if pack:
        fact_text = "\n".join(str(f) for f in pack.facts)
        add(len(pack.facts) < 4, findings, "P1", "research", "facts_low", "facts 少于 4 条，信息密度不够。")
        add(len(pack.numbers) < 3, findings, "P1", "research", "numbers_low", "numbers 少于 3 条，数据卡素材不足。")
        add(not pack.counter_views, findings, "P2", "research", "counter_views_missing", "缺少反方观点，内容会显得单薄。")
        for entity in ["CAISI", "Anthropic", "OpenAI", "ElevenLabs"]:
            add(entity.lower() not in fact_text.lower(), findings, "P1", "research", f"entity_missing_{entity.lower()}", f"research facts 未覆盖 {entity}。")
        add(not pack.screenshot_targets, findings, "P2", "research", "visual_evidence_targets_missing", "研究包没有 screenshot_targets，视觉取证素材不足。")
        add(not pack.animation_data, findings, "P2", "research", "animation_data_missing", "研究包没有 animation_data，数据新闻难转成数据卡。")

    script = state.final_script
    add(script is None, findings, "P0", "script", "script_missing", "没有 final_script。")
    if script:
        add(len(script.segments) < 6, findings, "P1", "script", "segments_low", "脚本段落少于 6 段，结构容易过薄。")
        add(len(script.hook) > 42, findings, "P1", "script", "hook_too_long", "hook 超过 42 字，3 秒钩子偏长。")
        add(not script.outro.strip(), findings, "P2", "script", "outro_missing", "缺少结尾 CTA。")
        add(not (45 <= script.estimated_duration <= 90), findings, "P1", "script", "duration_out_of_range", "5.5 测试视频应控制在 45-90 秒。")
        script_text = "\n".join([script.title, script.hook, script.outro] + [s.text for s in script.segments])
        for entity in ["CAISI", "Anthropic", "OpenAI", "ElevenLabs"]:
            add(entity.lower() not in script_text.lower(), findings, "P1", "script", f"script_entity_missing_{entity.lower()}", f"脚本未覆盖 {entity}。")
        long_segments = [s.order for s in script.segments if len(s.text) > 92]
        add(bool(long_segments), findings, "P1", "script", "segment_too_long", f"段落 {long_segments} 单段文字过长，字幕和口播压力大。")
        add(state.dialogue_mode == "duo" and len({s.speaker for s in script.segments}) < 2, findings, "P1", "script", "duo_not_exercised", "duo 模式下仍只有 narrator，双人表达未被测试覆盖。")

    storyboard = state.storyboard
    add(storyboard is None, findings, "P0", "storyboard", "storyboard_missing", "没有 storyboard。")
    if storyboard and script:
        add(len(storyboard.shots) != len(script.segments), findings, "P1", "storyboard", "shot_segment_mismatch", "镜头数和脚本段落数不一致。")
        add(tuple(storyboard.resolution) != config_resolution, findings, "P1", "storyboard", "resolution_mismatch", f"storyboard 分辨率 {storyboard.resolution} 不等于配置默认 {config_resolution}。")
        engines = [shot.visual_engine for shot in storyboard.shots]
        invalid = sorted(set(engines) - VALID_VISUAL_ENGINES)
        add(bool(invalid), findings, "P0", "storyboard", "invalid_visual_engine", f"存在非法 visual_engine: {invalid}")
        add(len(set(engines)) < 3, findings, "P1", "visual", "visual_diversity_low", "视觉引擎少于 3 类，画面变化不足。")
        add(pack is not None and pack.numbers and "animation" not in engines, findings, "P1", "visual", "numbers_not_visualized", "研究包有 numbers，但 storyboard 没有 animation/data-card 类镜头。")
        overlays_too_long = [shot.order for shot in storyboard.shots if shot.caption_overlay and len(shot.caption_overlay) > 14]
        add(bool(overlays_too_long), findings, "P2", "visual", "overlay_too_long", f"镜头 {overlays_too_long} overlay 超过 14 字。")

    add(not real_metrics.get("exists"), findings, "P0", "render", "real_video_missing", "5.5 已渲染样片不存在。")
    if real_metrics.get("exists"):
        add(real_metrics.get("resolution") != "1080x1920", findings, "P1", "render", "render_resolution_low", f"真实样片为 {real_metrics.get('resolution')}，未达 1080x1920。")
        add(not real_metrics.get("has_audio"), findings, "P0", "render", "audio_missing", "真实样片没有音频流。")
        add(real_metrics.get("bit_rate", 0) < 1_500_000, findings, "P2", "render", "bitrate_low", "真实样片码率低于 1.5Mbps，可能影响平台观感。")
    add(real_state.get("render_has_subtitles") is not True, findings, "P1", "render", "subtitle_flag_missing", "state.render_output 没有标记 has_subtitles=true。")
    add(real_state.get("trace_predictions", 0) == 0, findings, "P1", "audience", "audience_predictions_missing_in_real_trace", "5.5 出片 trace 中没有观众预测结果，差异化模块未被覆盖。")
    add(real_state.get("trace_hook_edits", 0) == 0, findings, "P1", "hook", "hook_edits_missing_in_real_trace", "5.5 出片 trace 中没有 hook edits，埋点改稿未被覆盖。")
    add(real_state.get("trace_errors", 0) > 0, findings, "P1", "state", "trace_errors_present", "真实出片 trace 中存在 errors，需要逐项清理。")

    return findings


def make_state(index: int, studio: Studio, real_metrics: dict[str, Any], real_state: dict[str, Any]) -> dict[str, Any]:
    target_length = [55, 65, 75, 85, 90][index % 5]
    dialogue_mode = "duo" if index % 2 else "single"
    state = studio.make_state(
        user_brief="2026-05-05 AI 大事：监管、金融、企业服务、声音 AI 变现",
        aspect="portrait",
        length=target_length,
        dialogue_mode=dialogue_mode,
    )
    state.config["data_dir"] = str((ROOT / state.config.get("data_dir", "./data")).resolve())
    state.run_id = f"may05_50x_{index:02d}"
    state.transition("producer")

    items = mutate_sources(index)
    state.raw_items = items
    topic = build_topic(items)
    state.selected_topic = topic
    state.candidate_topics = [topic]
    state.add_decision(agent="trend", decision_type="fixed_topic", chosen=topic.title, confidence=topic.score.total)

    pack = build_research(topic)
    state.research_pack = pack
    state.add_decision(agent="researcher", decision_type="fixed_research_pack", chosen={"facts": len(pack.facts), "numbers": len(pack.numbers)})

    script = build_script(topic.topic_id, target_length)
    script.dialogue_mode = dialogue_mode
    script = enforce_script_guards(script, dialogue_mode)
    state.draft_script = script
    state.final_script = script
    state.add_decision(agent="screenwriter", decision_type="fixed_script", chosen={"segments": len(script.segments), "duration": script.estimated_duration, "mode": dialogue_mode, "speakers": sorted({s.speaker.value for s in script.segments})})
    ensure_audience_predictions(state)
    ensure_hook_edits(state)

    config_res = tuple(state.config.get("output", {}).get("default_resolution", {}).get("portrait", [1080, 1920]))
    storyboard = enforce_storyboard_guards(
        build_storyboard(state.final_script, config_res),
        state.final_script,
        state.research_pack,
        config_res,
    )
    state.storyboard = storyboard
    state.add_decision(agent="director", decision_type="fixed_storyboard", chosen={"shots": len(storyboard.shots), "resolution": storyboard.resolution, "engines": sorted({shot.visual_engine for shot in storyboard.shots})})

    findings = validate_state(state, config_res, real_metrics, real_state)
    return {
        "index": index,
        "target_length": target_length,
        "dialogue_mode": dialogue_mode,
        "source_count": len(state.raw_items),
        "script_segments": len(state.final_script.segments),
        "script_duration": round(state.final_script.estimated_duration, 2),
        "storyboard_shots": len(state.storyboard.shots),
        "storyboard_resolution": list(state.storyboard.resolution),
        "findings": [finding.as_dict() for finding in findings],
    }


def summarize(results: list[dict[str, Any]], real_metrics: dict[str, Any], real_state: dict[str, Any]) -> dict[str, Any]:
    by_code = Counter()
    by_area = Counter()
    by_severity = Counter()
    for result in results:
        seen_codes = set()
        for finding in result["findings"]:
            by_area[finding["area"]] += 1
            by_severity[finding["severity"]] += 1
            key = (finding["severity"], finding["area"], finding["code"], finding["message"])
            if key not in seen_codes:
                by_code[key] += 1
                seen_codes.add(key)
    return {
        "runs": len(results),
        "real_video_metrics": real_metrics,
        "real_state_summary": real_state,
        "finding_totals": {
            "by_severity": dict(sorted(by_severity.items())),
            "by_area": dict(sorted(by_area.items())),
        },
        "findings_by_code": [
            {
                "severity": severity,
                "area": area,
                "code": code,
                "count": count,
                "message": message,
            }
            for (severity, area, code, message), count in by_code.most_common()
        ],
    }


def write_report(summary: dict[str, Any], path: Path) -> None:
    lines = [
        "# 2026-05-05 AI 新闻 50 次数据回归报告",
        "",
        "本轮是轻量数据回归：固定 5.5 AI 新闻主题，跑 50 次 source/topic/research/script/storyboard/state/render-metrics 检查；不重复渲染 50 条视频。",
        "",
        "## 真实样片指标",
        "",
        f"- 文件：`{summary['real_video_metrics'].get('path', 'missing')}`",
        f"- 时长：{summary['real_video_metrics'].get('duration_seconds')}s",
        f"- 分辨率：{summary['real_video_metrics'].get('resolution')}",
        f"- 大小：{summary['real_video_metrics'].get('size_mb')} MB",
        f"- 音频：{summary['real_video_metrics'].get('has_audio')} / {summary['real_video_metrics'].get('audio_codec')}",
        f"- 字幕标记：{summary['real_state_summary'].get('render_has_subtitles')}",
        "",
        "## 问题汇总",
        "",
        "| 严重级别 | 模块 | 问题 | 命中次数 | 说明 |",
        "| --- | --- | --- | ---: | --- |",
    ]
    for item in summary["findings_by_code"]:
        lines.append(
            f"| {item['severity']} | {item['area']} | `{item['code']}` | {item['count']} | {item['message']} |"
        )
    lines.extend(
        [
            "",
            "## 结论",
            "",
            "- 可行且相对稳定：PipiState 状态结构、5.5 固定资料包、脚本主线、分镜基本映射、真实样片音频/字幕/成片链路。",
            "- 当前最该优化：输出规格 1080x1920、视觉多样性、数据卡/动画化、观众预测与埋点改稿在 benchmark/出片链路里的覆盖。",
            "- 暂不优先：大规模多主题泛化。先把同主题 50x 中高频 P1 问题降下来，再扩大主题集。",
            "",
        ]
    )
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run May 5 AI-news 50x data regressions.")
    parser.add_argument("--runs", type=int, default=50)
    args = parser.parse_args()

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    studio = Studio(ROOT)
    real_metrics = load_real_video_metrics()
    real_state = load_real_state_summary()
    results = [make_state(i, studio, real_metrics, real_state) for i in range(args.runs)]
    summary = summarize(results, real_metrics, real_state)

    results_path = RESULTS_DIR / "results.json"
    summary_path = RESULTS_DIR / "summary.json"
    report_path = RESULTS_DIR / "REPORT.md"
    results_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    write_report(summary, report_path)

    print(report_path)
    print(json.dumps(summary["finding_totals"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
