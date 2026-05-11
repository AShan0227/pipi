"""Critic - 质检 + 触发重剪

升级：critic 不只打分，发现问题会请 director/editor 重新做
"""
from __future__ import annotations

import json
from pathlib import Path

import yaml

from agents._helpers import call_llm_json, load_prompt, render_brand_block
from core.state import PipiState


def _load_rules() -> dict:
    p = Path("./quality/critic_rules.yaml")
    if p.exists():
        return yaml.safe_load(p.read_text(encoding="utf-8"))
    return {}


def _check_hard_rules(state: PipiState, rules: dict) -> list[dict]:
    """跑硬规则（不调 LLM）"""
    issues = []
    script = state.final_script
    if not script:
        return issues
    hard = rules.get("hard_rules", [])
    for rule in hard:
        rid = rule["id"]
        sev = rule.get("severity", "warn")
        if rid == "forbidden_phrases":
            forbidden = rule.get("phrases", [])
            for s in script.segments:
                for p in forbidden:
                    if p in (s.text or ""):
                        issues.append({"severity": sev, "where": s.seg_id,
                                       "what": f"禁用语: {p}"})
        elif rid == "hook_length":
            mx = rule.get("max_duration_seconds", 4.0)
            if script.segments and script.segments[0].estimated_duration > mx:
                issues.append({"severity": sev, "where": script.segments[0].seg_id,
                               "what": f"钩子段 > {mx}s"})
        elif rid == "max_segment":
            mx = rule.get("max_duration_seconds", 25.0)
            for s in script.segments:
                if s.estimated_duration > mx:
                    issues.append({"severity": sev, "where": s.seg_id,
                                   "what": f"单段 > {mx}s"})
        elif rid == "min_segments":
            mn = rule.get("min_count", 8)
            if len(script.segments) < mn:
                issues.append({"severity": sev, "where": "script",
                               "what": f"段数 < {mn}"})
    return issues


def _dedupe_issues(issues: list[dict]) -> list[dict]:
    seen: set[tuple[str, str, str]] = set()
    out: list[dict] = []
    for issue in issues:
        key = (
            str(issue.get("severity", "")),
            str(issue.get("where", "")),
            str(issue.get("what", "")),
        )
        if key in seen:
            continue
        seen.add(key)
        out.append(issue)
    return out


def run(state: PipiState) -> PipiState:
    if not state.final_script:
        return state

    script = state.final_script
    sb = state.storyboard
    rules = _load_rules()
    hard_issues = _check_hard_rules(state, rules)

    # quality 子模块的快速评分
    from quality.hook_frame import hook_strength
    from quality.pacing import analyze_pacing
    from quality.consistency import check_consistency
    from quality.scorecard import score_state
    h = hook_strength(script)
    p = analyze_pacing(script)
    c = check_consistency(state)
    scorecard = score_state(state)
    for issue in c.get("issues", []):
        hard_issues.append({
            "severity": "warn",
            "where": "consistency",
            "what": issue,
        })

    # LLM 整体评估
    sys_prompt = render_brand_block(state.brand) + "\n\n" + load_prompt("critic/quality_check.md")
    user_msg = f"""## 视频元数据
- 时长: {state.render_output.duration if state.render_output else '?'}s
- 分辨率: {state.render_output.resolution if state.render_output else '?'}
- 横竖屏: {state.target_aspect}
- 字幕: {state.render_output.has_subtitles if state.render_output else False}

## 脚本概要
- 标题: {script.title}
- 钩子: {script.hook}
- 段数: {len(script.segments)}
- 模式: {state.dialogue_mode}

## 自动评分
- hook_3s: {h.get('score', 0)}
- pacing: {p.get('score', 0)}
- consistency: {c.get('score', 0)}
- consistency_metrics: {json.dumps(c.get('metrics', {}), ensure_ascii=False)}
- pipi_scorecard: {json.dumps(scorecard, ensure_ascii=False)}

## 段落自评分
{json.dumps([{
    'seg_id': s.seg_id, 'purpose': s.purpose,
    'info': s.info_score, 'fun': s.fun_score, 'opinion': s.opinion_score,
} for s in script.segments[:20]], ensure_ascii=False)}

## 硬规则发现的问题
{json.dumps(hard_issues, ensure_ascii=False)}

按 prompt 输出质检 JSON。
"""

    verdict, _ = call_llm_json(
        prompt=user_msg, system=sys_prompt,
        state=state, agent="critic", tier="primary",
        max_tokens=2048, temperature=0.3,
    )

    # 合并 hard issues
    verdict.setdefault("issues", []).extend(hard_issues)
    verdict["scorecard"] = scorecard
    verdict["issues"] = _dedupe_issues(verdict.get("issues", []))
    if any(i.get("severity") == "error" for i in verdict.get("issues", [])):
        verdict["verdict"] = "reject"

    # quality gate
    targets = rules.get("soft_targets", {})
    scores = verdict.get("scores", {})
    if scores.get("hook_3s", h.get("score", 0)) < targets.get("hook_3s_score", 0.6):
        verdict.setdefault("issues", []).append({
            "severity": "warn", "where": "hook",
            "what": f"钩子强度不足 (需 ≥ {targets.get('hook_3s_score', 0.6)})",
        })

    state.add_decision(
        agent="critic",
        decision_type="quality_verdict",
        chosen=verdict,
        confidence=sum(verdict.get("scores", {}).values()) /
                   max(len(verdict.get("scores", {}) or {1: 1}), 1),
    )

    # 触发重做：critic 标记 should_regenerate 时，重剪那些 segments
    should_regen = verdict.get("should_regenerate", [])
    if should_regen and state.storyboard:
        max_retries = state.config.get("pipeline", {}).get("retry_on_fail", 1)
        retry_count = sum(1 for d in state.decisions
                          if d.agent == "critic" and d.decision_type == "regenerate_attempt")
        if retry_count < max_retries:
            state.add_decision(
                agent="critic",
                decision_type="regenerate_attempt",
                chosen={"segments": should_regen, "attempt": retry_count + 1},
            )
            # 实际重做：触发 visual + editor 重跑这些 shot
            _regenerate_segments(state, should_regen)

    return state


def _regenerate_segments(state: PipiState, segment_ids: list[str]) -> None:
    """重跑指定 segments 的视觉资产 + 重新合成"""
    from expression.visual.engine import generate_shot
    from rendering.timeline import compose_video
    from pathlib import Path

    if not state.storyboard:
        return
    out_dir = Path(state.config.get("data_dir", "./data")) / "runs" / state.run_id / "visual_retry"
    out_dir.mkdir(parents=True, exist_ok=True)

    for sh in state.storyboard.shots:
        if sh.segment_id in segment_ids:
            sh.asset_status = "pending"
            try:
                generate_shot(state, sh, out_dir)
            except Exception:
                continue

    # 重新合成
    try:
        final_path = Path(state.render_output.video_path) if state.render_output else \
                     Path(state.config.get("data_dir", "./data")) / "runs" / state.run_id / "final.mp4"
        result = compose_video(state, final_path)
        state.render_output = result
    except Exception as e:
        state.add_error(agent="critic", severity="error", message=f"重剪失败: {e}")
