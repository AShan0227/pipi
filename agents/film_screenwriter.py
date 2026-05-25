"""Rule-based screenwriter for the film explainer profile."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from core.film_schema import FilmBeat, FilmIndex, compact_source_excerpt
from core.state import PipiState, Script, Segment, Speaker


def _run_dir(state: PipiState) -> Path:
    return state.to_run_dir(Path(state.config.get("data_dir", "./data")))


def _film_cfg(state: PipiState) -> dict[str, Any]:
    return dict(((state.config or {}).get("film_explainer") or {}))


def _beats_from_state(state: PipiState) -> list[FilmBeat]:
    rows = ((state.story_package or {}).get("film_beats") or [])
    return [FilmBeat.model_validate(row) for row in rows if isinstance(row, dict)]


def _index_from_state(state: PipiState) -> FilmIndex | None:
    payload = ((state.story_package or {}).get("film_index") or {})
    if not isinstance(payload, dict) or not payload:
        return None
    return FilmIndex.model_validate(payload)


def _estimate_duration(text: str) -> float:
    return max(2.6, min(8.0, len(text.strip()) / 5.2))


def _trim_text(text: str, limit: int) -> str:
    text = str(text or "").strip()
    if len(text) <= limit:
        return text
    return text[: max(1, limit - 1)] + "..."


def _line_for_beat(beat: FilmBeat, *, title: str, style: str, topic: str, max_chars: int) -> str:
    clue = compact_source_excerpt(beat.evidence_text, limit=16)
    if beat.role == "hook":
        if clue:
            text = f"这段别只看台词里那句「{clue}」，真正的钩子是人物关系已经开始失衡。"
        else:
            text = f"这段一开场就把问题抛出来：{title}真正好看的不是场面，是关系怎么一步步变形。"
    elif beat.role == "setup":
        text = f"接下来原片开始铺冲突：表面是在推进情节，实际是在告诉我们谁掌握主动。"
    elif beat.role == "turning_point":
        text = f"到这里风向变了，角色的反应比台词更重要，这也是解说里必须放原片画面的原因。"
    elif beat.role == "climax":
        text = f"冲突被推高后，镜头不急着解释答案，而是让观众先感到压力。"
    else:
        text = f"所以这一段的作用，是把{topic or title}的核心落回来：人物不是突然改变，而是早就被逼到这一步。"
    if "悬疑" in style:
        text = text.replace("冲突", "疑点").replace("答案", "真相")
    elif "爽" in style:
        text = text.replace("压力", "反击感").replace("失衡", "翻盘信号")
    elif "深度" in style:
        text = text.replace("好看", "值得细看")
    return _trim_text(text, max_chars)


def build_film_script(state: PipiState) -> Script | None:
    beats = _beats_from_state(state)
    index = _index_from_state(state)
    if not beats or not index:
        return None
    cfg = _film_cfg(state)
    max_segments = max(1, int(cfg.get("max_script_segments", 10)))
    max_chars = max(18, int(cfg.get("max_segment_chars", 46)))
    style = str(cfg.get("style") or "剧情解说")
    topic = str(cfg.get("topic") or state.user_brief or "")
    title = str(cfg.get("title") or index.source.title or "影视解说")
    selected = beats[:max_segments]
    segments: list[Segment] = []
    for order, beat in enumerate(selected, start=1):
        text = _line_for_beat(beat, title=title, style=style, topic=topic, max_chars=max_chars)
        purpose = {
            "hook": "hook",
            "setup": "setup",
            "turning_point": "reveal",
            "climax": "payoff",
            "takeaway": "takeaway",
        }.get(beat.role, "explain")
        segments.append(
            Segment(
                seg_id=f"film_seg_{order:03d}",
                order=order,
                purpose=purpose,
                text=text,
                speaker=Speaker.NARRATOR,
                estimated_duration=_estimate_duration(text),
                visual_style="film_clip",
                visual_hint=beat.summary,
                caption_style="default",
                intensity=0.62 if purpose in {"hook", "reveal", "payoff"} else 0.48,
                info_score=0.68,
                fun_score=0.58,
                opinion_score=0.52,
                material_ids=beat.source_scene_ids,
            )
        )
    script_title = topic or f"{title}解说"
    hook = segments[0].text if segments else f"{title}解说"
    return Script(
        topic_id=index.source.source_id,
        title=script_title,
        hook=hook,
        segments=segments,
        outro="这就是这一段真正值得重看的地方。",
        estimated_duration=sum(seg.estimated_duration for seg in segments),
        dialogue_mode="single",
        notes=f"film_explainer rule-based draft, style={style}",
    )


def _write_script_markdown(script: Script, path: Path) -> None:
    lines = [
        f"# {script.title}",
        "",
        f"- hook: {script.hook}",
        f"- estimated_duration: {script.estimated_duration:.1f}s",
        "",
    ]
    for segment in script.segments:
        lines.append(f"## {segment.seg_id} {segment.purpose}")
        lines.append(segment.text)
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def run(state: PipiState) -> PipiState:
    script = build_film_script(state)
    if script is None:
        state.add_error(agent="film_screenwriter", severity="error", message="缺少 film_beats，无法生成影视解说稿")
        return state
    state.final_script = script
    state.draft_script = script
    state.dialogue_mode = "single"
    run_dir = _run_dir(state)
    script_json = run_dir / "script.json"
    script_md = run_dir / "script.md"
    script_json.write_text(script.model_dump_json(indent=2), encoding="utf-8")
    _write_script_markdown(script, script_md)
    state.story_package = dict(state.story_package or {})
    state.story_package["film_script_path"] = str(script_md)
    state.add_decision(
        agent="film_screenwriter",
        decision_type="film_explainer_script",
        chosen={
            "segments": len(script.segments),
            "estimated_duration": round(script.estimated_duration, 2),
            "script_path": str(script_md),
            "script_json": str(script_json),
        },
        rationale="影视解说稿先按剧情 beat 写短句，后续用 segment_id 绑定原片时间码。",
        confidence=0.76,
    )
    return state
