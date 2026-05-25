"""Enhanced film screenwriter.

It can call the project's LLM router when enabled, but defaults to a stable
deterministic rewrite so first-time local tests do not depend on API health.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core.film_schema import FilmHookCandidate, FilmSemanticScene, FilmTeaserHookCandidate, compact_source_excerpt
from core.state import PipiState, Script, Segment, Speaker


def _run_dir(state: PipiState) -> Path:
    return state.to_run_dir(Path(state.config.get("data_dir", "./data")))


def _film_cfg(state: PipiState) -> dict[str, Any]:
    return dict(((state.config or {}).get("film_explainer") or {}))


def _semantic_scenes(state: PipiState) -> list[FilmSemanticScene]:
    rows = ((state.story_package or {}).get("film_semantic_scenes") or [])
    return [FilmSemanticScene.model_validate(row) for row in rows if isinstance(row, dict)]


def _hooks(state: PipiState) -> list[FilmHookCandidate]:
    rows = ((state.story_package or {}).get("film_hook_candidates") or [])
    return [FilmHookCandidate.model_validate(row) for row in rows if isinstance(row, dict)]


def _teaser_hook(state: PipiState) -> FilmTeaserHookCandidate | None:
    payload = ((state.story_package or {}).get("film_teaser_hook") or {})
    if not isinstance(payload, dict) or not payload:
        return None
    return FilmTeaserHookCandidate.model_validate(payload)


def _estimate(text: str) -> float:
    return max(2.4, min(8.0, len(text.strip()) / 5.4))


def _trim(text: str, limit: int) -> str:
    text = str(text or "").strip()
    return text if len(text) <= limit else text[: max(1, limit - 1)] + "..."


def _line_for_scene(scene: FilmSemanticScene, *, order: int, total: int, style: str, topic: str, max_chars: int) -> str:
    clue = compact_source_excerpt(scene.subtitle_text, limit=18)
    subject = topic or "这段故事"
    if order == 1:
        if clue:
            text = f"先看这个细节：{clue}，它把后面的疑点全埋好了。"
        else:
            text = "先看这个开场画面，真正的疑点不是发生了什么，而是谁在推动这一切。"
    elif scene.role == "reveal":
        text = f"这里信息突然翻面，{clue or '角色的反应'}不是闲笔，而是在揭开真正的原因。"
    elif scene.role == "conflict":
        text = f"矛盾在这一步被点燃，表面是争执，实际是双方都不再相信对方。"
    elif scene.stage == "climax":
        text = f"到高潮处，{subject}最关键的选择出现了，前面所有压力都压到这一刻。"
    elif order == total:
        text = f"所以这段真正讲的不是结局，而是人物为什么只能走到这一步。"
    else:
        text = "接下来镜头继续补证据，人物的每次停顿都在说明关系已经变了。"
    if "爽" in style:
        text = text.replace("压力", "反击感").replace("疑点", "翻盘点")
    elif "吐槽" in style:
        text = text.replace("不是闲笔", "不是导演随手一拍").replace("真正", "最离谱")
    elif "深度" in style:
        text = text.replace("先看", "真正值得细看的是")
    return _trim(text, max_chars)


def _deterministic_script(state: PipiState) -> Script | None:
    base = state.final_script
    scenes = _semantic_scenes(state)
    if not base or not scenes:
        return base
    cfg = _film_cfg(state)
    max_segments = int(cfg.get("max_script_segments", 10))
    max_chars = int(cfg.get("max_segment_chars", 46))
    style = str(cfg.get("style") or "剧情解说")
    topic = str(cfg.get("topic") or state.user_brief or base.title)
    hooks = _hooks(state)
    teaser = _teaser_hook(state)

    chosen: list[FilmSemanticScene] = []
    if teaser and teaser.source_scene_id:
        hook_scene = next((scene for scene in scenes if scene.scene_id == teaser.source_scene_id), None)
        if hook_scene:
            chosen.append(hook_scene)
    elif hooks:
        hook_scene_id = hooks[0].scene_id
        hook_scene = next((scene for scene in scenes if scene.scene_id == hook_scene_id), None)
        if hook_scene:
            chosen.append(hook_scene)
    important = sorted(scenes, key=lambda scene: (scene.importance, scene.hook_score), reverse=True)
    for scene in important:
        if scene.scene_id not in {item.scene_id for item in chosen}:
            chosen.append(scene)
        if len(chosen) >= max_segments:
            break
    if teaser and chosen and teaser.source_scene_id in {scene.scene_id for scene in chosen}:
        hook_scene = next(scene for scene in chosen if scene.scene_id == teaser.source_scene_id)
        rest = [scene for scene in chosen if scene.scene_id != hook_scene.scene_id]
        rest.sort(key=lambda scene: scene.start)
        chosen = [hook_scene] + rest
    else:
        chosen.sort(key=lambda scene: scene.start)
    if not teaser and hooks and chosen and hooks[0].scene_id in {scene.scene_id for scene in chosen}:
        hook_scene = next(scene for scene in chosen if scene.scene_id == hooks[0].scene_id)
        chosen = [hook_scene] + [scene for scene in chosen if scene.scene_id != hook_scene.scene_id]

    segments: list[Segment] = []
    for order, scene in enumerate(chosen[:max_segments], start=1):
        purpose = "hook" if order == 1 else {"reveal": "reveal", "conflict": "setup", "payoff": "payoff", "takeaway": "takeaway"}.get(scene.role, "explain")
        if order == 1 and teaser:
            text = _trim("".join([teaser.bridge_text, teaser.return_text]), max(max_chars, 72))
        else:
            text = _line_for_scene(scene, order=order, total=len(chosen[:max_segments]), style=style, topic=topic, max_chars=max_chars)
        segments.append(
            Segment(
                seg_id=f"film_seg_{order:03d}",
                order=order,
                purpose=purpose,
                text=text,
                speaker=Speaker.NARRATOR,
                estimated_duration=_estimate(text),
                visual_style="film_clip",
                visual_hint=scene.summary,
                intensity=0.72 if purpose in {"hook", "reveal", "payoff"} else 0.55,
                info_score=0.72,
                fun_score=0.64,
                opinion_score=0.58,
                material_ids=[scene.scene_id, teaser.teaser_id] if order == 1 and teaser else [scene.scene_id],
            )
        )
    if not segments:
        return base
    return Script(
        topic_id=base.topic_id,
        title=topic or base.title,
        hook=segments[0].text,
        segments=segments,
        outro=base.outro,
        estimated_duration=sum(seg.estimated_duration for seg in segments),
        dialogue_mode="single",
        notes=f"film_story_screenwriter_llm deterministic semantic rewrite; base={base.script_id}",
    )


def _try_llm_script(state: PipiState) -> Script | None:
    cfg = dict(_film_cfg(state).get("llm_screenwriter") or {})
    if not bool(cfg.get("enabled", False)) or not state.final_script:
        return None
    try:
        from agents._helpers import call_llm_json
    except Exception:
        return None
    scenes = [scene.model_dump() for scene in _semantic_scenes(state)[:24]]
    hooks = [hook.model_dump() for hook in _hooks(state)[:5]]
    teaser = _teaser_hook(state)
    prompt = {
        "task": "rewrite film explainer script in Chinese",
        "style": _film_cfg(state).get("style"),
        "topic": _film_cfg(state).get("topic") or state.user_brief,
        "max_segments": int(_film_cfg(state).get("max_script_segments", 10)),
        "max_chars_per_segment": int(_film_cfg(state).get("max_segment_chars", 46)),
        "hook_candidates": hooks,
        "selected_teaser_hook": teaser.model_dump() if teaser else None,
        "semantic_scenes": scenes,
        "return_schema": {"segments": [{"purpose": "hook/setup/reveal/payoff/takeaway", "scene_id": "scene_0001", "text": "中文短句"}]},
    }
    try:
        result, _meta = call_llm_json(
            prompt=json.dumps(prompt, ensure_ascii=False),
            system="你是影视解说编剧。只输出 JSON，不要照搬原片台词，不要写法律结论。",
            state=state,
            agent="film_story_screenwriter_llm",
            tier=str(cfg.get("tier") or "fast"),
            max_tokens=int(cfg.get("max_tokens") or 1800),
            temperature=float(cfg.get("temperature") or 0.35),
        )
    except Exception as exc:
        state.add_error(agent="film_story_screenwriter_llm", severity="warning", message=f"LLM 编剧失败，使用规则增强稿: {exc}")
        return None
    rows = result.get("segments") if isinstance(result, dict) else None
    if not isinstance(rows, list) or not rows:
        return None
    scene_lookup = {scene.scene_id: scene for scene in _semantic_scenes(state)}
    segments: list[Segment] = []
    for idx, row in enumerate(rows[: int(_film_cfg(state).get("max_script_segments", 10))], start=1):
        if not isinstance(row, dict):
            continue
        text = _trim(str(row.get("text") or ""), int(_film_cfg(state).get("max_segment_chars", 46)))
        if not text:
            continue
        scene_id = str(row.get("scene_id") or "")
        segments.append(
            Segment(
                seg_id=f"film_seg_{idx:03d}",
                order=idx,
                purpose=str(row.get("purpose") or ("hook" if idx == 1 else "explain")),
                text=text,
                speaker=Speaker.NARRATOR,
                estimated_duration=_estimate(text),
                visual_style="film_clip",
                visual_hint=scene_lookup.get(scene_id).summary if scene_id in scene_lookup else "",
                material_ids=[scene_id] if scene_id else [],
            )
        )
    if not segments:
        return None
    base = state.final_script
    return Script(
        topic_id=base.topic_id,
        title=str(_film_cfg(state).get("topic") or base.title),
        hook=segments[0].text,
        segments=segments,
        outro=base.outro,
        estimated_duration=sum(seg.estimated_duration for seg in segments),
        dialogue_mode="single",
        notes="film_story_screenwriter_llm LLM rewrite",
    )


def _write_script_markdown(script: Script, path: Path) -> None:
    lines = [f"# {script.title}", "", f"- hook: {script.hook}", f"- estimated_duration: {script.estimated_duration:.1f}s", ""]
    for segment in script.segments:
        lines.extend([f"## {segment.seg_id} {segment.purpose}", segment.text, ""])
    path.write_text("\n".join(lines), encoding="utf-8")


def run(state: PipiState) -> PipiState:
    script = _try_llm_script(state) or _deterministic_script(state)
    if script is None:
        state.add_error(agent="film_story_screenwriter_llm", severity="warning", message="没有可增强的影视稿，保留原稿")
        return state
    state.final_script = script
    state.draft_script = script
    run_dir = _run_dir(state)
    script_json = run_dir / "script.json"
    script_md = run_dir / "script.md"
    enhanced = run_dir / "script_enhanced.md"
    script_json.write_text(script.model_dump_json(indent=2), encoding="utf-8")
    _write_script_markdown(script, script_md)
    _write_script_markdown(script, enhanced)
    state.story_package = dict(state.story_package or {})
    state.story_package["film_script_path"] = str(script_md)
    state.story_package["film_script_enhanced_path"] = str(enhanced)
    state.add_decision(
        agent="film_story_screenwriter_llm",
        decision_type="film_semantic_script",
        chosen={
            "segments": len(script.segments),
            "estimated_duration": round(script.estimated_duration, 2),
            "script_path": str(script_md),
            "mode": "llm" if "LLM rewrite" in script.notes else "deterministic_semantic",
        },
        rationale="用语义场景和爆点候选重写影视解说稿，让稿子先服务剧情结构，再反向找片段。",
        confidence=0.8,
    )
    return state
