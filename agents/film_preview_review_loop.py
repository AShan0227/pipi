"""Write a human review packet for film_explainer."""
from __future__ import annotations

import json
from pathlib import Path

from core.film_schema import FilmClipBinding
from core.state import PipiState


def _run_dir(state: PipiState) -> Path:
    return state.to_run_dir(Path(state.config.get("data_dir", "./data")))


def _bindings(state: PipiState) -> list[FilmClipBinding]:
    rows = ((state.story_package or {}).get("film_clip_bindings") or [])
    return [FilmClipBinding.model_validate(row) for row in rows if isinstance(row, dict)]


def build_review_markdown(state: PipiState) -> str:
    lines = ["# Film Explainer Preview Review", ""]
    if state.render_output:
        lines.append(f"- video: {state.render_output.video_path}")
    if state.story_package:
        for key in [
            "film_index_path",
            "film_semantic_scenes_path",
            "film_hook_candidates_path",
            "film_script_path",
            "film_clip_bindings_path",
            "film_rights_manifest_path",
            "film_qc_report_path",
        ]:
            if state.story_package.get(key):
                lines.append(f"- {key}: {state.story_package[key]}")
    lines.extend(["", "## Script To Clip Map"])
    script_segments = {seg.seg_id: seg for seg in (state.final_script.segments if state.final_script else [])}
    for binding in _bindings(state):
        seg = script_segments.get(binding.segment_id)
        lines.append(f"### {binding.segment_id} -> {binding.start:.2f}s-{binding.end:.2f}s")
        if seg:
            lines.append(f"- text: {seg.text}")
        lines.append(f"- scene: {binding.source_scene_id or binding.beat_id}")
        lines.append(f"- score: {binding.match_score}")
        lines.append(f"- matched: {', '.join(binding.matched_terms)}")
        if binding.risk_flags:
            lines.append(f"- risk: {', '.join(binding.risk_flags)}")
        lines.append(f"- reason: {binding.reason}")
        lines.append("")
    lines.extend(["## Next Review Checks", "- 看前 5 秒钩子是否够强。", "- 看每句解说是否能在画面里找到对应关系。", "- 看原声是否压过旁白。", "- 看是否存在连续搬运原片的风险。"])
    return "\n".join(lines) + "\n"


def run(state: PipiState) -> PipiState:
    run_dir = _run_dir(state)
    path = run_dir / "preview_review.md"
    path.write_text(build_review_markdown(state), encoding="utf-8")
    state.story_package = dict(state.story_package or {})
    state.story_package["film_preview_review_path"] = str(path)
    state.add_decision(
        agent="film_preview_review_loop",
        decision_type="film_preview_review_packet",
        chosen={"path": str(path), "bindings": len(_bindings(state))},
        rationale="把稿子、片段时间码、匹配分和风险标记整理成人工复看包，方便第一版样片后快速重剪。",
        confidence=0.8,
    )
    return state
