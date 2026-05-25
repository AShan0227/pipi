#!/usr/bin/env python3
"""Stress-test PIPI motion prompt/spec and transparent overlay generation.

The test intentionally does not render complete videos. It exercises the
animation-facing contracts 300+ times with varied local scripts:

1. motion_prompt_planner: narration/material -> high-level motion prompt JSON
2. motion_designer: prompt JSON -> executable MotionSpec
3. build_motion_overlay_assets: voice clips -> transparent overlay asset specs

It then renders a small sample of overlay specs to ProRes 4444 MOV so alpha
output remains covered without spending hours rendering every generated spec.
"""
from __future__ import annotations

import argparse
import json
import random
import shutil
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agents import motion_designer, motion_prompt_planner
from core.state import PipiState, Script, Segment, Shot, Storyboard, VoiceClip
from scripts.build_motion_overlay_assets import build_specs


FORBIDDEN_CARD_TOKENS = {
    "data_card",
    "process_card",
    "transition_card",
    "material_gap_card",
    "quote_card",
    "compare_card",
    "source_card",
    "fact_grid",
}
TEXT_LAYER_TYPES = {"brand_icon", "speech_bubble", "headline", "metric_bar", "hud"}
TOPICS = [
    ("AI 大事", ["OpenAI", "Anthropic", "Google", "Qwen"], "企业入口和模型竞争同时升温"),
    ("AI 搜索", ["Perplexity", "Google", "OpenAI", "Kimi"], "搜索入口开始从网页跳到答案系统"),
    ("开源模型", ["Qwen", "Llama", "DeepSeek", "Mistral"], "开源路线把成本和部署门槛继续压低"),
    ("AI 编程", ["Cursor", "GitHub Copilot", "Claude Code", "OpenAI Codex"], "开发者工作流正在被 Agent 重新切分"),
    ("多模态模型", ["Gemini", "Veo", "Sora", "Runway"], "视频和语音能力正在进入产品层"),
    ("AI 安全", ["SynthID", "OpenAI", "Anthropic", "Google"], "水印和来源追溯变成新基础设施"),
    ("机器人", ["Figure", "Tesla", "NVIDIA", "Google DeepMind"], "模型能力开始进入真实空间"),
    ("医疗 AI", ["OncoAgent", "Mayo Clinic", "Google", "OpenAI"], "可靠性比炫技更决定落地速度"),
    ("教育 AI", ["Khanmigo", "ChatGPT", "Claude", "Gemini"], "个性化学习和监管边界一起出现"),
    ("算力基础设施", ["NVIDIA", "CoreWeave", "Microsoft", "Oracle"], "算力合同正在变成 AI 产业现金流线索"),
]
PURPOSES = ["hook", "evidence", "reveal", "main_info", "counter", "opinion"]


def _weighted_len(text: str) -> float:
    total = 0.0
    for ch in str(text or ""):
        if "\u4e00" <= ch <= "\u9fff":
            total += 1.0
        elif ch.isdigit():
            total += 0.56
        elif ch.isspace() or ch in ",.，。":
            total += 0.25
        else:
            total += 0.62
    return total


def _topic_script(index: int, rng: random.Random) -> tuple[str, list[str], str, list[str]]:
    topic, brands, angle = rng.choice(TOPICS)
    brands = rng.sample(brands, k=min(3, len(brands)))
    metrics = [
        f"{rng.randint(3, 18)}倍",
        f"{rng.randint(24, 180)}家",
        f"{rng.randint(2, 9)}亿美元",
        f"{rng.randint(40, 96)}%",
        f"{rng.randint(18, 120)}次",
    ]
    hook = f"别只盯{brands[0]}，今天真正的信号在{angle[:14]}"
    lines = [
        hook,
        f"先看真实来源，{brands[0]} 把{topic}推到了产品入口，{metrics[0]}这个数字只是表层。",
        f"另一边，{brands[1]} 的动作说明行业不是单点竞争，而是渠道、算力和客户一起动。",
        f"如果把{metrics[1]}个团队和{metrics[2]}预算放在一起看，故事更像基础设施争夺。",
        f"但风险也在这里，{brands[-1]} 这类方案一旦进入生产，可靠性会比演示更重要。",
        f"所以今天的结论是，{topic}不只是模型新闻，而是入口和信任的再分配。",
    ]
    return topic, brands, angle, lines


def _state_for(index: int, out_dir: Path, rng: random.Random) -> PipiState:
    topic, brands, angle, lines = _topic_script(index, rng)
    segments: list[Segment] = []
    shots: list[Shot] = []
    voice_clips: list[VoiceClip] = []
    for order, text in enumerate(lines, start=1):
        purpose = PURPOSES[min(order - 1, len(PURPOSES) - 1)]
        seg = Segment(
            seg_id=f"seg_{index:03d}_{order}",
            order=order,
            purpose=purpose,
            text=text,
            visual_hint=f"{brands[(order - 1) % len(brands)]} {topic} 真实素材",
            estimated_duration=max(2.2, min(5.0, _weighted_len(text) / 7.5)),
            visual_style="source_bound",
        )
        segments.append(seg)
        engine = "screenshot" if order % 2 else "broll"
        if engine == "screenshot":
            prompt = {
                "kind": "web_screenshot",
                "local_path": f"/tmp/pipi_stress/source_{index}_{order}.png",
                "url": f"https://example.com/{topic.replace(' ', '-')}/{index}/{order}",
                "title": f"{brands[(order - 1) % len(brands)]} source page",
                "purpose": seg.visual_hint,
            }
        else:
            prompt = {
                "kind": "open_video",
                "local_path": f"/tmp/pipi_stress/video_{index}_{order}.mp4",
                "source_url": f"https://example.com/media/{index}/{order}.mp4",
                "title": f"{brands[(order - 1) % len(brands)]} demo clip",
                "purpose": seg.visual_hint,
            }
        shots.append(
            Shot(
                shot_id=f"shot_{index:03d}_{order}",
                segment_id=seg.seg_id,
                order=order,
                duration=seg.estimated_duration,
                visual_engine=engine,
                visual_prompt=json.dumps(prompt, ensure_ascii=False),
                caption_overlay=seg.visual_hint[:12],
            )
        )
        voice_clips.append(
            VoiceClip(
                voice_id=f"vc_{index:03d}_{order}",
                segment_id=seg.seg_id,
                speaker="narrator",
                text=text,
                display_text=text,
                subtitle_text=text,
                tts_text=text,
                audio_path="",
                duration=seg.estimated_duration,
            )
        )
    return PipiState(
        run_id=f"stress_motion_{index:03d}",
        config={
            "data_dir": str(out_dir / "data"),
            "motion_prompt_planner": {
                "enabled": True,
                "apply_to_engines": ["screenshot", "broll", "clip_search", "screen_capture"],
                "max_screen_text_chars": 8,
                "max_callouts": 2,
                "write_report": False,
            },
            "motion_designer": {
                "enabled": True,
                "apply_to_engines": ["screenshot", "broll", "clip_search", "screen_capture"],
                "max_screen_text_chars": 8,
                "subtitle_safe": True,
                "write_report": False,
            },
        },
        final_script=Script(
            script_id=f"scr_{index:03d}",
            topic_id=f"topic_{index:03d}",
            title=f"{topic} 压测 {index:03d}",
            hook=lines[0],
            segments=segments,
            outro=lines[-1],
            estimated_duration=sum(seg.estimated_duration for seg in segments),
        ),
        storyboard=Storyboard(
            script_id=f"scr_{index:03d}",
            shots=shots,
            bgm_beat_map=[round(i * 0.8, 2) for i in range(30)],
        ),
        voice_clips=voice_clips,
    )


def _public_spec_text(payload: Any) -> str:
    text = json.dumps(payload, ensure_ascii=False)
    for token in [
        "forbidden",
        "full sentence on screen",
        "subtitle duplication",
        "decorative text card",
        "source_text_is_not_screen_text",
    ]:
        text = text.replace(token, "")
    return text


def _validate_state(state: PipiState) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    segment_by_id = {seg.seg_id: seg for seg in (state.final_script.segments if state.final_script else [])}
    for shot in state.storyboard.shots if state.storyboard else []:
        seg = segment_by_id.get(shot.segment_id)
        if not shot.motion_prompt_plan:
            issues.append({"kind": "missing_motion_prompt_plan", "shot_id": shot.shot_id})
        if not shot.motion_spec:
            issues.append({"kind": "missing_motion_spec", "shot_id": shot.shot_id})
            continue
        if shot.caption_overlay:
            issues.append({"kind": "caption_overlay_not_cleared", "shot_id": shot.shot_id, "caption": shot.caption_overlay})
        spec_text = _public_spec_text(shot.motion_spec)
        plan_text = _public_spec_text(shot.motion_prompt_plan)
        if any(token in spec_text for token in FORBIDDEN_CARD_TOKENS):
            issues.append({"kind": "forbidden_card_token_in_motion_spec", "shot_id": shot.shot_id})
        if any(token in plan_text for token in FORBIDDEN_CARD_TOKENS):
            issues.append({"kind": "forbidden_card_token_in_motion_plan", "shot_id": shot.shot_id})
        if seg and seg.text and seg.text in spec_text:
            issues.append({"kind": "full_narration_copied_to_motion_spec", "shot_id": shot.shot_id})
        if seg and seg.text and seg.text in plan_text:
            issues.append({"kind": "full_narration_copied_to_motion_plan", "shot_id": shot.shot_id})
        if shot.motion_spec.get("source_asset", {}).get("kind") in {"none", ""}:
            issues.append({"kind": "motion_spec_missing_source_asset", "shot_id": shot.shot_id})
        focus = shot.motion_spec.get("focus_rect") or {}
        if not all(k in focus for k in ("x", "y", "w", "h")):
            issues.append({"kind": "motion_spec_missing_focus_rect", "shot_id": shot.shot_id})
        text_layers = [
            layer.get("type")
            for layer in (shot.motion_spec.get("asset_layers") or [])
            if isinstance(layer, dict) and layer.get("type") in TEXT_LAYER_TYPES
        ]
        if text_layers:
            issues.append({"kind": "text_asset_layers_present", "shot_id": shot.shot_id, "layers": text_layers})
    return issues


def _validate_overlay_specs(specs: list[dict[str, Any]], state: PipiState) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    script_texts = [seg.text for seg in (state.final_script.segments if state.final_script else [])]
    for spec in specs:
        template = spec.get("template")
        public_text = _public_spec_text(spec)
        if spec.get("schema") != "pipi.overlay_asset.v1":
            issues.append({"kind": "bad_overlay_schema", "template": template})
        if not spec.get("transparent") or spec.get("alpha_format") != "prores_4444_mov":
            issues.append({"kind": "overlay_not_alpha_contract", "template": template})
        usage = spec.get("usage") or {}
        if usage.get("needs_subtitle_layer") is not False:
            issues.append({"kind": "overlay_claims_subtitle_layer", "template": template})
        if any(token in public_text for token in FORBIDDEN_CARD_TOKENS):
            issues.append({"kind": "forbidden_card_token_in_overlay_spec", "template": template})
        for line in script_texts:
            if line and line in public_text:
                issues.append({"kind": "full_narration_copied_to_overlay_spec", "template": template})
                break
        if template == "network_flow" and not spec.get("preferred_regions"):
            issues.append({"kind": "network_flow_missing_preferred_regions", "template": template})
        if template == "evidence_glow" and not spec.get("focus_rect"):
            issues.append({"kind": "evidence_glow_missing_focus_rect", "template": template})
        if template == "beam_transition" and "intensity" not in spec:
            issues.append({"kind": "beam_transition_missing_intensity", "template": template})
    return issues


def _render_sample(spec_path: Path, out_dir: Path) -> dict[str, Any]:
    base = out_dir / f"{spec_path.parent.name}_{spec_path.stem}"
    mov = base.with_suffix(".mov")
    preview = base.with_suffix(".preview.mp4")
    cmd = [
        "node",
        str(ROOT / "style/motion_renderer/render_overlay_asset.mjs"),
        "--spec",
        str(spec_path),
        "--out",
        str(mov),
        "--preview-out",
        str(preview),
    ]
    start = time.perf_counter()
    proc = subprocess.run(cmd, cwd=ROOT, text=True, capture_output=True, timeout=240)
    elapsed = time.perf_counter() - start
    result: dict[str, Any] = {
        "spec_path": str(spec_path),
        "mov": str(mov),
        "preview": str(preview),
        "elapsed_seconds": round(elapsed, 3),
        "ok": proc.returncode == 0 and mov.exists() and preview.exists(),
        "stderr_tail": proc.stderr[-1200:],
    }
    if result["ok"]:
        probe = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=codec_name,pix_fmt,width,height,duration",
                "-of",
                "json",
                str(mov),
            ],
            text=True,
            capture_output=True,
        )
        result["ffprobe"] = json.loads(probe.stdout or "{}") if probe.returncode == 0 else {"error": probe.stderr[-500:]}
        stream = (result.get("ffprobe", {}).get("streams") or [{}])[0]
        if stream.get("codec_name") != "prores" or "yuva" not in str(stream.get("pix_fmt") or ""):
            result["ok"] = False
            result["alpha_error"] = stream
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--iterations", type=int, default=300)
    parser.add_argument("--seed", type=int, default=20260521)
    parser.add_argument("--out-dir", type=Path, default=ROOT / "data/tmp/motion_generation_stress")
    parser.add_argument("--render-samples", type=int, default=10)
    parser.add_argument("--keep-specs", type=int, default=30)
    args = parser.parse_args()

    rng = random.Random(args.seed)
    if args.out_dir.exists():
        shutil.rmtree(args.out_dir)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    specs_dir = args.out_dir / "specs"
    render_dir = args.out_dir / "rendered_samples"
    specs_dir.mkdir(parents=True, exist_ok=True)
    render_dir.mkdir(parents=True, exist_ok=True)

    all_issues: list[dict[str, Any]] = []
    motion_spec_records: list[dict[str, Any]] = []
    template_counts: Counter[str] = Counter()
    plan_template_counts: Counter[str] = Counter()
    motion_component_counts: Counter[str] = Counter()
    rendered_candidates: list[Path] = []
    per_iteration: list[dict[str, Any]] = []

    start = time.perf_counter()
    for index in range(1, args.iterations + 1):
        state = _state_for(index, args.out_dir, rng)
        state = motion_prompt_planner.run(state)
        state = motion_designer.run(state)

        state_issues = _validate_state(state)
        overlay_specs = build_specs(state.model_dump(mode="json"), count=5)
        overlay_issues = _validate_overlay_specs(overlay_specs, state)
        issues = state_issues + overlay_issues
        for issue in issues:
            issue["iteration"] = index
        all_issues.extend(issues)

        for shot in state.storyboard.shots if state.storyboard else []:
            if shot.motion_prompt_plan:
                plan_template_counts[str(shot.motion_prompt_plan.get("template") or "")] += 1
            if shot.motion_spec:
                motion_component_counts[str(shot.motion_spec.get("component") or "")] += 1
                motion_spec_records.append(
                    {
                        "iteration": index,
                        "shot_id": shot.shot_id,
                        "segment_id": shot.segment_id,
                        "visual_engine": shot.visual_engine,
                        "motion_prompt_plan": shot.motion_prompt_plan,
                        "motion_spec": shot.motion_spec,
                    }
                )
        for spec in overlay_specs:
            template_counts[str(spec.get("template") or "")] += 1

        if index <= args.keep_specs:
            iteration_dir = specs_dir / f"iter_{index:03d}"
            iteration_dir.mkdir(parents=True, exist_ok=True)
            for spec_num, spec in enumerate(overlay_specs, start=1):
                spec_path = iteration_dir / f"{spec_num:02d}_{spec['template']}.json"
                spec_path.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
                if len(rendered_candidates) < args.render_samples:
                    rendered_candidates.append(spec_path)
        per_iteration.append(
            {
                "iteration": index,
                "topic": state.final_script.title if state.final_script else "",
                "state_issues": len(state_issues),
                "overlay_issues": len(overlay_issues),
                "motion_specs": sum(1 for shot in (state.storyboard.shots if state.storyboard else []) if shot.motion_spec),
                "overlay_specs": len(overlay_specs),
            }
        )

    render_results = [_render_sample(path, render_dir) for path in rendered_candidates[: args.render_samples]]
    issue_counts = Counter(issue["kind"] for issue in all_issues)
    elapsed = time.perf_counter() - start
    summary = {
        "schema": "pipi.motion_generation_stress.v1",
        "iterations": args.iterations,
        "script_variants": args.iterations,
        "motion_specs_generated": sum(item["motion_specs"] for item in per_iteration),
        "overlay_specs_generated": sum(item["overlay_specs"] for item in per_iteration),
        "render_samples_requested": args.render_samples,
        "render_samples_ok": sum(1 for item in render_results if item.get("ok")),
        "elapsed_seconds": round(elapsed, 3),
        "issue_counts": dict(issue_counts),
        "issue_total": len(all_issues),
        "plan_template_counts": dict(plan_template_counts),
        "motion_component_counts": dict(motion_component_counts),
        "overlay_template_counts": dict(template_counts),
        "top_issues": all_issues[:50],
        "render_results": render_results,
        "per_iteration_sample": per_iteration[:20],
    }
    (args.out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    (args.out_dir / "issues.jsonl").write_text(
        "\n".join(json.dumps(issue, ensure_ascii=False) for issue in all_issues) + ("\n" if all_issues else ""),
        encoding="utf-8",
    )
    (args.out_dir / "motion_specs.jsonl").write_text(
        "\n".join(json.dumps(record, ensure_ascii=False) for record in motion_spec_records) + ("\n" if motion_spec_records else ""),
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
