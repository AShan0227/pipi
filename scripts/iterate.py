"""自动迭代脚本：跑一条 → 自验证 → 打分 → 输出诊断

用法：
  python scripts/iterate.py             # 跑一条
  python scripts/iterate.py --rounds 10 # 跑 10 条

每条都打分：
- visual_real_ratio: image_motion + clip_search + broll 占比 / 总
- caption_overlap: caption_overlay 与段落文本相似度（越低越好）
- avg_asset_size_kb: 视觉素材平均大小（>200KB = 真画面）
- english_term_count: 脚本里残留的英文术语数（越少越好）
- final_video_size_mb: 最终视频大小
- has_subtitles: bool
- duration: 秒
- errors_count: 错误数

记录到 data/iterations.jsonl，让 agent 自己看历史改进。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ.setdefault("PIPI_LLM_BACKEND", "cli")

ITERATIONS_LOG = ROOT / "data" / "iterations.jsonl"

# 多个 brief 让选题不重复
BRIEFS = [
    "聚焦最近 3 天 AI 圈最有爆点的事，带争议感",
    "AI 创业圈的钱在哪 - 最新一轮融资/估值/退出",
    "OpenAI / Anthropic / Google 三家最近的暗战",
    "开源 AI 圈这周值得讲的：新模型/新工具/新争议",
    "海外 AI 大佬这周的暴论 - X / 播客上的金句",
    "今天最炸的 AI 论文/技术突破，用类比讲明白",
    "AI 翻车合集：最近真发生的失败案例",
    "中美日韩 AI 公司最近一周的对比/竞合",
    "AI 行业里这周被遗忘但很重要的事",
    "AI 安全 / 监管 / 道德 这周的关键事件",
]


def evaluate(state_path: Path) -> dict:
    """打分一次 run"""
    s = json.loads(state_path.read_text(encoding="utf-8"))

    sb = s.get("storyboard") or {}
    shots = sb.get("shots", [])
    total_shots = len(shots)

    # 1) 真实画面占比 - 真实/动态都算
    real_engines = {"image_motion", "clip_search", "broll", "ai_gen",
                    "screenshot", "animation"}
    real_count = sum(1 for sh in shots if sh.get("visual_engine") in real_engines)
    real_ratio = real_count / max(total_shots, 1)

    # 2) caption_overlay vs 段落文本 - 重叠度（越低越好）
    seg_text_map = {}
    for seg in s.get("final_script", {}).get("segments", []):
        seg_text_map[seg["seg_id"]] = seg["text"]
    overlap_count = 0
    for sh in shots:
        cap = (sh.get("caption_overlay") or "").strip()
        seg_text = seg_text_map.get(sh.get("segment_id"), "")
        if cap and seg_text and len(cap) > 8:
            # 严格判断：完整 caption 出现在段落里才算重叠
            if cap in seg_text:
                overlap_count += 1
    overlap_ratio = overlap_count / max(total_shots, 1)

    # 3) 视觉素材平均大小
    sizes = []
    for sh in shots:
        p = sh.get("asset_path")
        if p and Path(p).exists():
            sizes.append(Path(p).stat().st_size / 1024)
    avg_kb = sum(sizes) / max(len(sizes), 1)

    # 4) 英文术语残留 - 用 TTS 预处理后再检查（这是 TTS 实际听到的）
    import re
    from expression.voice.preprocess import for_tts
    script_text = " ".join(seg.get("text", "") for seg in s.get("final_script", {}).get("segments", []))
    after_preprocess = for_tts(script_text)
    raw_english = re.findall(r"\b[A-Za-z][A-Za-z0-9\-]{2,}\b", after_preprocess)
    # 允许品牌词保留为英文（这些念出来观众能懂）
    allowed = {"AI", "GPT", "OpenAI", "Anthropic", "Claude", "Google", "Gemini", "Meta",
               "Sora", "Veo", "Kling", "Vidu", "DeepSeek", "Llama", "API", "X",
               "Mistral", "Sakana", "Cohere", "ChatGPT", "Cursor", "Copilot",
               "GitHub", "Twitter", "TikTok", "YouTube", "Reddit", "ELO",
               "Azure", "AWS", "GCP", "Oracle", "CoreWeave"}
    english_terms = [t for t in raw_english if t not in allowed]

    # 5) 视频
    ro = s.get("render_output") or {}
    video_path = ro.get("video_path")
    video_size_mb = 0
    if video_path and Path(video_path).exists():
        video_size_mb = Path(video_path).stat().st_size / 1024 / 1024

    # 6) 错误
    errors = s.get("errors", [])
    errors_count = len(errors)
    error_msgs = [e.get("message", "")[:80] for e in errors[:5]]

    # 7) Critic
    crit_decision = next(
        (d for d in s.get("decisions", []) if d.get("decision_type") == "quality_verdict"),
        None,
    )
    crit_verdict = crit_decision.get("chosen", {}).get("verdict") if crit_decision else None
    crit_scores = crit_decision.get("chosen", {}).get("scores") if crit_decision else {}

    # 7b) Vision Critic - 视觉连贯性
    vc_decision = next(
        (d for d in s.get("decisions", []) if d.get("decision_type") == "visual_coherence"),
        None,
    )
    coherence_score = (vc_decision or {}).get("chosen", {}).get("metric_score", 0)
    breaks_count = (vc_decision or {}).get("chosen", {}).get("breaks_count", 0)

    # 7c) 场景锚点统计
    scene_ids = set()
    for sh in shots:
        sid = sh.get("scene_anchor_id")
        if sid:
            scene_ids.add(sid)
    scene_anchors_used = len(scene_ids)

    # 8) 综合分（0-10）- 加入视觉连贯性
    score = 0.0
    score += min(real_ratio / 0.7, 1.0) * 3              # 真画面占比 3 分
    score += (1 - overlap_ratio) * 1                     # 字幕不重复 1 分
    score += min(avg_kb / 200, 1.0) * 1                  # 平均素材大小 1 分
    score += max(0, 1 - len(english_terms) / 10) * 1     # 英文残留 1 分
    score += (1 if ro.get("has_subtitles") else 0) * 1   # 字幕烧入 1 分
    score += max(0, 1 - errors_count / 10) * 1           # 错误少 1 分
    score += (coherence_score / 10) * 2                  # 视觉连贯 2 分
    score += min(scene_anchors_used / 4, 1.0) * 0.5      # 场景锚点 0.5 分

    return {
        "run_id": s.get("run_id"),
        "topic": (s.get("selected_topic") or {}).get("title"),
        "video_path": video_path,
        "video_size_mb": round(video_size_mb, 2),
        "duration_seconds": ro.get("duration", 0),
        "has_subtitles": ro.get("has_subtitles", False),
        "shots_total": total_shots,
        "real_ratio": round(real_ratio, 3),
        "overlap_ratio": round(overlap_ratio, 3),
        "avg_asset_kb": round(avg_kb, 1),
        "english_terms_residual": len(english_terms),
        "english_terms_sample": english_terms[:5],
        "errors_count": errors_count,
        "errors_sample": error_msgs,
        "critic_verdict": crit_verdict,
        "critic_scores": crit_scores,
        "coherence_score": coherence_score,
        "visual_breaks": breaks_count,
        "scene_anchors_used": scene_anchors_used,
        "engines_used": _engine_dist(shots),
        "score_total": round(score, 2),
    }


def _engine_dist(shots: list) -> dict:
    out = {}
    for sh in shots:
        e = sh.get("visual_engine")
        out[e] = out.get(e, 0) + 1
    return out


def run_one(brief: str, length: int = 90) -> dict:
    """跑一次完整 pipeline，返回评估"""
    out = subprocess.run(
        [str(ROOT / ".venv/bin/python"), "cli.py", "run",
         "--brief", brief, "--aspect", "portrait", "--length", str(length)],
        capture_output=True, text=True, cwd=str(ROOT),
        timeout=1800, env={**os.environ, "PIPI_LLM_BACKEND": "cli"},
    )
    last_lines = out.stdout.strip().split("\n")[-15:]
    # 找最新的 run_id
    runs_dir = ROOT / "data" / "runs"
    if not runs_dir.exists():
        return {"error": "no runs dir", "stdout_tail": last_lines}
    latest_run = max(runs_dir.iterdir(), key=lambda p: p.stat().st_mtime)
    state_files = sorted(latest_run.glob("state_*.json"), key=lambda p: p.stat().st_mtime)
    if not state_files:
        return {"error": "no state file", "stdout_tail": last_lines, "run_dir": str(latest_run)}
    eval_data = evaluate(state_files[-1])
    eval_data["timestamp"] = datetime.now().isoformat()
    eval_data["brief"] = brief
    eval_data["pipeline_returncode"] = out.returncode
    return eval_data


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--length", type=int, default=90)
    parser.add_argument("--brief", type=str, default=None)
    args = parser.parse_args()

    ITERATIONS_LOG.parent.mkdir(parents=True, exist_ok=True)

    for i in range(args.rounds):
        brief = args.brief or BRIEFS[i % len(BRIEFS)]
        print(f"\n{'='*70}")
        print(f"== iter {i+1}/{args.rounds} | brief: {brief[:60]}")
        print(f"{'='*70}")
        try:
            result = run_one(brief, args.length)
        except Exception as e:
            result = {"error": str(e), "brief": brief, "iter": i + 1}

        # 写日志
        with ITERATIONS_LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps(result, ensure_ascii=False, default=str) + "\n")

        # 打印关键
        print(f"📊 评估:")
        print(f"   topic: {result.get('topic', '?')[:60]}")
        print(f"   video: {result.get('video_size_mb')}MB / {result.get('duration_seconds', 0):.1f}s")
        print(f"   字幕: {result.get('has_subtitles')}")
        print(f"   shots: {result.get('shots_total')} | engine 分布: {result.get('engines_used', {})}")
        print(f"   真画面率: {result.get('real_ratio', 0)*100:.0f}% (目标 ≥ 70%)")
        print(f"   场景锚点: {result.get('scene_anchors_used')} 个 (目标 ≤ 4 个连贯)")
        print(f"   视觉连贯: {result.get('coherence_score', 0)}/10 (断裂 {result.get('visual_breaks', 0)} 处)")
        print(f"   字幕重叠率: {result.get('overlap_ratio', 0)*100:.0f}% (目标 ≤ 10%)")
        print(f"   平均素材: {result.get('avg_asset_kb')}KB (目标 ≥ 200)")
        print(f"   英文残留: {result.get('english_terms_residual')} 词 (目标 ≤ 5)")
        print(f"   错误: {result.get('errors_count')}")
        print(f"   ★ 综合分: {result.get('score_total', 0)} / 10")
        if result.get('errors_sample'):
            print(f"   错误样本: {result['errors_sample']}")


if __name__ == "__main__":
    main()
