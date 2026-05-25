from __future__ import annotations

import json
from pathlib import Path

from agents import film_director
from agents.film_character_tracker import build_character_map
from agents.film_clip_binder import build_clip_bindings
from agents.film_director import _resolution as film_director_resolution
from agents.film_director import build_storyboard
from agents.film_ingestor import parse_subtitles
from agents.film_rights_guard import build_rights_report
from agents.film_semantic_analyzer import build_semantic_scenes
from agents.film_story_analyzer import build_story_beats
from agents.film_teaser_hook import (
    _write_teaser_ass,
    build_teaser_hook_candidates,
    select_teaser_hook,
)
from agents.film_visual_hook_analyzer import build_visual_hook_candidates
from agents.semantic_film_clip_binder import build_semantic_bindings
from core.film_schema import (
    FilmBeat,
    FilmClipBinding,
    FilmIndex,
    FilmScene,
    FilmSceneVector,
    FilmSource,
    FilmSubtitleCue,
)
from core.pipeline_profile import apply_pipeline_profile, available_profiles
from core.state import PipiState, Script, ScriptActionUnit, Segment
from core.studio import pipeline_node_sequence


def test_film_profile_is_additive_and_news_profile_stays_clean():
    base = {
        "pipeline": {},
        "material_indexer": {"clip_embedding_enabled": True, "chroma_enabled": True},
        "material_memory": {"chroma_enabled": True},
        "output": {"motion_renderer": {"provider": "auto"}},
        "visual_generation": {"local_animation": {"enabled": True}},
    }

    production = apply_pipeline_profile(base, "production_core")
    film = apply_pipeline_profile(base, "film_explainer")

    assert "film_explainer" in available_profiles()
    assert not any(node.startswith("film_") for node in pipeline_node_sequence(production))
    assert pipeline_node_sequence(film)[:4] == [
        "film_asr_subtitle_extractor",
        "film_ingestor",
        "film_scene_vector_index",
        "film_character_tracker",
    ]
    assert "film_semantic_analyzer" in pipeline_node_sequence(film)
    assert pipeline_node_sequence(film).index("film_hook_selector") < pipeline_node_sequence(film).index("film_visual_hook_analyzer")
    assert pipeline_node_sequence(film).index("film_visual_hook_analyzer") < pipeline_node_sequence(film).index("film_teaser_hook")
    assert pipeline_node_sequence(film).index("film_teaser_hook") < pipeline_node_sequence(film).index("film_screenwriter")
    assert "semantic_film_clip_binder" in pipeline_node_sequence(film)
    assert "film_qc_report" in pipeline_node_sequence(film)
    assert pipeline_node_sequence(film).index("film_rights_guard") < pipeline_node_sequence(film).index("film_director")
    assert pipeline_node_sequence(film)[-2:] == ["film_qc_report", "film_preview_review_loop"]
    assert film["material_indexer"]["enabled"] is False


def test_parse_srt_and_story_beats(tmp_path: Path):
    srt = tmp_path / "sample.srt"
    srt.write_text(
        """1
00:00:01,000 --> 00:00:03,000
你到底隐瞒了什么？

2
00:00:04,000 --> 00:00:06,500
现在不是解释的时候。
""",
        encoding="utf-8",
    )
    cues = parse_subtitles(srt)
    index = FilmIndex(
        source=FilmSource(source_id="film_demo", path="/tmp/demo.mp4", duration=20),
        subtitles=cues,
        scenes=[FilmScene(scene_id="scene_0001", start=0, end=8, subtitle_text="你到底隐瞒了什么？")],
    )
    state = PipiState(
        config={"film_explainer": {"max_beats": 4}},
        story_package={"film_index": index.model_dump()},
    )

    beats = build_story_beats(state)

    assert len(cues) == 2
    assert beats
    assert beats[0].role == "hook"
    assert "隐瞒" in beats[0].evidence_text


def test_clip_binding_and_rights_guard_flags_personal_review():
    beat = FilmBeat(
        beat_id="beat_0001",
        order=1,
        start=10,
        end=16,
        role="hook",
        summary="开场疑点",
        evidence_text="你到底隐瞒了什么？",
    )
    index = FilmIndex(
        source=FilmSource(
            source_id="film_demo",
            path="/tmp/demo.mp4",
            duration=120,
            rights_policy="personal_review",
        )
    )
    seg = Segment(seg_id="film_seg_001", order=1, purpose="hook", text="这段真正的问题，是谁在隐瞒真相。", estimated_duration=4)
    state = PipiState(
        config={
            "film_explainer": {
                "preferred_clip_seconds": 5,
                "max_single_clip_seconds": 8,
                "rights_policy": "personal_review",
            }
        },
        final_script=Script(topic_id="film_demo", title="demo", hook=seg.text, outro="", segments=[seg]),
        story_package={
            "film_index": index.model_dump(),
            "film_beats": [beat.model_dump()],
        },
    )

    bindings = build_clip_bindings(state)
    state.story_package["film_clip_bindings"] = [binding.model_dump() for binding in bindings]
    report = build_rights_report(state)

    assert len(bindings) == 1
    assert bindings[0].segment_id == "film_seg_001"
    assert bindings[0].duration <= 8.0
    assert report.status == "review_required"
    assert any(issue["rule_id"] == "rights_need_human_review" for issue in report.issues)


def test_character_and_semantic_analyzer_build_scene_tags():
    index = FilmIndex(
        source=FilmSource(source_id="film_demo", path="/tmp/demo.mp4", duration=30),
        subtitles=[
            FilmSubtitleCue(cue_id="cue_1", start=1, end=3, text="小林：你到底隐瞒了什么？"),
            FilmSubtitleCue(cue_id="cue_2", start=4, end=6, text="真相不是你想的那样。"),
        ],
        scenes=[
            FilmScene(scene_id="scene_0001", start=0, end=8, subtitle_text="小林：你到底隐瞒了什么？ 真相不是你想的那样。"),
        ],
    )
    vector = FilmSceneVector(
        scene_id="scene_0001",
        start=0,
        end=8,
        visual_terms=["high_contrast"],
        motion_score=0.2,
        quality_score=0.6,
    )
    state = PipiState(
        story_package={
            "film_index": index.model_dump(),
            "film_scene_vectors": [vector.model_dump()],
        }
    )
    character_map = build_character_map(state)
    state.story_package["film_character_map"] = character_map
    scenes = build_semantic_scenes(state)

    assert character_map["characters"]
    assert scenes[0].scene_id == "scene_0001"
    assert "reveal" in scenes[0].actions or "conflict" in scenes[0].actions
    assert scenes[0].hook_score > 0


def test_semantic_binder_prefers_hook_candidate_scene():
    index = FilmIndex(source=FilmSource(source_id="film_demo", path="/tmp/demo.mp4", duration=60))
    seg = Segment(seg_id="film_seg_001", order=1, purpose="hook", text="先看这个隐瞒真相的细节。", estimated_duration=4)
    semantic_scenes = [
        {
            "scene_id": "scene_0001",
            "start": 0,
            "end": 8,
            "role": "context",
            "stage": "opening",
            "summary": "普通开场",
            "importance": 0.2,
            "hook_score": 0.2,
        },
        {
            "scene_id": "scene_0002",
            "start": 20,
            "end": 28,
            "role": "reveal",
            "stage": "turning",
            "summary": "隐瞒真相的反转",
            "subtitle_text": "你到底隐瞒了什么",
            "actions": ["reveal", "conflict"],
            "keywords": ["隐瞒", "真相"],
            "importance": 0.8,
            "hook_score": 0.9,
        },
    ]
    state = PipiState(
        config={"film_explainer": {"preferred_clip_seconds": 5, "max_single_clip_seconds": 8}},
        final_script=Script(topic_id="film_demo", title="demo", hook=seg.text, outro="", segments=[seg]),
        story_package={
            "film_index": index.model_dump(),
            "film_semantic_scenes": semantic_scenes,
            "film_hook_candidates": [
                {"hook_id": "hook_001", "scene_id": "scene_0002", "start": 20, "end": 25, "score": 0.9}
            ],
        },
    )

    bindings = build_semantic_bindings(state)

    assert bindings[0].source_scene_id == "scene_0002"
    assert "hook_candidate" in bindings[0].matched_terms
    assert bindings[0].match_score > 0


def test_auto_clip_selector_uses_action_units_and_dedupes_scenes():
    index = FilmIndex(source=FilmSource(source_id="film_demo", path="/tmp/demo.mp4", duration=260))
    seg = Segment(
        seg_id="film_seg_001",
        order=1,
        purpose="reveal",
        text="名片让贝特曼失控，雨衣段落把体面撕开。",
        estimated_duration=4,
    )
    state = PipiState(
        config={
            "film_explainer": {
                "max_single_clip_seconds": 6,
                "auto_clip_selector": {
                    "max_shots_per_segment": 2,
                    "max_reuse_per_source_scene": 1,
                },
            }
        },
        final_script=Script(topic_id="film_demo", title="demo", hook=seg.text, outro="", segments=[seg]),
        action_units=[
            ScriptActionUnit(
                unit_id="film_seg_001:au_1",
                segment_id="film_seg_001",
                order=1,
                purpose="reveal",
                text="名片让贝特曼彻底失控",
                keywords=["名片", "贝特曼", "失控"],
                duration_ms=1500,
            ),
            ScriptActionUnit(
                unit_id="film_seg_001:au_2",
                segment_id="film_seg_001",
                order=2,
                purpose="counter",
                text="雨衣段落把暴力伪装成体面",
                keywords=["雨衣", "暴力", "体面"],
                duration_ms=1700,
            ),
        ],
        story_package={
            "film_index": index.model_dump(),
            "film_semantic_scenes": [
                {
                    "scene_id": "scene_card",
                    "start": 100,
                    "end": 108,
                    "role": "conflict",
                    "stage": "setup",
                    "summary": "名片竞赛让贝特曼失控",
                    "keywords": ["名片", "贝特曼", "失控"],
                    "importance": 0.75,
                },
                {
                    "scene_id": "scene_raincoat",
                    "start": 200,
                    "end": 209,
                    "role": "reveal",
                    "stage": "turning",
                    "summary": "雨衣和暴力撕开体面伪装",
                    "keywords": ["雨衣", "暴力", "体面"],
                    "importance": 0.85,
                },
            ],
        },
    )

    bindings = build_semantic_bindings(state)
    report = state.story_package["film_auto_clip_selection_report"]

    assert len(bindings) == 2
    assert [binding.script_action_unit_id for binding in bindings] == ["film_seg_001:au_1", "film_seg_001:au_2"]
    assert {binding.source_scene_id for binding in bindings} == {"scene_card", "scene_raincoat"}
    assert all(binding.duration >= binding.script_action_unit_duration for binding in bindings)
    assert report["metrics"]["rhythm_issues"] == 0
    assert report["metrics"]["unique_source_scenes"] == 2
    assert bindings[0].channel_scores
    assert "semantic" in bindings[0].channel_scores


def test_film_director_turns_multiple_bindings_into_action_unit_shots(tmp_path: Path, monkeypatch):
    source = tmp_path / "demo.mp4"
    source.write_bytes(b"source")
    seg = Segment(seg_id="film_seg_001", order=1, purpose="reveal", text="两段画面承接一句解说。", estimated_duration=4)
    bindings = [
        FilmClipBinding(
            binding_id="binding_0001",
            segment_id=seg.seg_id,
            beat_id="scene_card",
            source_path=str(source),
            start=10,
            end=12,
            source_scene_id="scene_card",
            script_action_unit_id="film_seg_001:au_1",
            script_action_unit_order=1,
            script_action_unit_text="名片失控",
            script_action_unit_duration=1.2,
        ),
        FilmClipBinding(
            binding_id="binding_0002",
            segment_id=seg.seg_id,
            beat_id="scene_raincoat",
            source_path=str(source),
            start=30,
            end=33,
            source_scene_id="scene_raincoat",
            script_action_unit_id="film_seg_001:au_2",
            script_action_unit_order=2,
            script_action_unit_text="雨衣爆点",
            script_action_unit_duration=1.6,
        ),
    ]

    def fake_cut(binding, out_path, *, width, height, fps):
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(f"{binding.binding_id}:{width}x{height}@{fps}".encode())
        return out_path

    monkeypatch.setattr(film_director, "_cut_clip", fake_cut)
    monkeypatch.setattr(film_director, "_has_audio_stream", lambda path: False)
    state = PipiState(
        config={"data_dir": str(tmp_path), "film_explainer": {"resolution": [1280, 720], "fps": 24}},
        run_id="run",
        final_script=Script(topic_id="film_demo", title="demo", hook=seg.text, outro="", segments=[seg]),
        story_package={"film_clip_bindings": [binding.model_dump() for binding in bindings]},
        target_aspect="landscape",
    )

    storyboard = build_storyboard(state)

    assert storyboard is not None
    assert len(storyboard.shots) == 2
    assert [shot.action_unit_id for shot in storyboard.shots] == ["film_seg_001:au_1", "film_seg_001:au_2"]
    assert [shot.duration for shot in storyboard.shots] == [1.2, 1.6]
    assert json.loads(storyboard.shots[0].visual_prompt)["script_action_unit_id"] == "film_seg_001:au_1"


def test_teaser_hook_selector_prefers_original_sound_confession():
    index = FilmIndex(
        source=FilmSource(source_id="film_demo", path="/tmp/demo.mp4", duration=6000, width=1920, height=1080),
        subtitles=[
            FilmSubtitleCue(cue_id="cue_1", start=391.43, end=395.43, text="I simply am not there."),
            FilmSubtitleCue(cue_id="cue_2", start=1141.91, end=1142.91, text="Let's see Paul Allen's card."),
            FilmSubtitleCue(cue_id="cue_3", start=1161.70, end=1165.55, text="He even has a watermark."),
            FilmSubtitleCue(cue_id="cue_4", start=4756.56, end=4757.56, text="I've killed a lot of people."),
            FilmSubtitleCue(cue_id="cue_5", start=4797.56, end=4801.56, text="I killed Paul Allen with an axe in the face."),
        ],
    )
    scenes = [
        {
            "scene_id": "scene_identity",
            "start": 380,
            "end": 410,
            "role": "reveal",
            "stage": "opening",
            "importance": 0.6,
            "hook_score": 0.75,
            "spoiler_level": "low",
        },
        {
            "scene_id": "scene_card",
            "start": 1138,
            "end": 1168,
            "role": "conflict",
            "stage": "setup",
            "importance": 0.7,
            "hook_score": 0.82,
            "spoiler_level": "medium",
        },
        {
            "scene_id": "scene_confession",
            "start": 4750,
            "end": 4812,
            "role": "reveal",
            "stage": "climax",
            "importance": 0.8,
            "hook_score": 0.9,
            "spoiler_level": "high",
        },
    ]
    state = PipiState(
        config={"film_explainer": {"teaser_hook": {"allow_spoiler_teaser": True, "allow_gore_teaser": False}}},
        story_package={"film_index": index.model_dump(), "film_semantic_scenes": scenes},
    )

    report = select_teaser_hook(state)
    candidates = build_teaser_hook_candidates(state)

    assert report.selected is not None
    assert report.selected.hook_type == "confession"
    assert report.selected.source_scene_id == "scene_confession"
    assert "很多人" in report.selected.bridge_text
    assert report.selected.duration >= 3.0
    assert any(candidate.hook_type == "status_collapse" for candidate in candidates)
    assert any("gore_dialogue" in candidate.risk_flags for candidate in candidates)


def test_teaser_hook_selector_avoids_cutting_continuous_speech():
    index = FilmIndex(
        source=FilmSource(source_id="film_demo", path="/tmp/demo.mp4", duration=6000, width=1920, height=1080),
        subtitles=[
            FilmSubtitleCue(cue_id="cue_1", start=100.0, end=103.0, text="I simply am not there."),
            FilmSubtitleCue(cue_id="cue_2", start=200.0, end=201.0, text="I've killed a lot of people."),
            FilmSubtitleCue(cue_id="cue_3", start=201.0, end=203.0, text="Some people uptown."),
            FilmSubtitleCue(cue_id="cue_4", start=203.0, end=205.0, text="And some other people too."),
        ],
    )
    state = PipiState(
        config={"film_explainer": {"teaser_hook": {"max_seconds": 4.2}}},
        story_package={"film_index": index.model_dump()},
    )

    candidates = build_teaser_hook_candidates(state)
    report = select_teaser_hook(state)

    assert report.selected is not None
    assert report.selected.hook_type == "identity_void"
    assert report.selected.evidence_text == "I simply am not there."
    assert any(
        candidate.hook_type == "confession" and "mid_speech_cut_risk" in candidate.risk_flags
        for candidate in candidates
    )


def test_visual_hook_analyzer_and_fusion_can_beat_dialogue_when_visual_is_stronger():
    index = FilmIndex(
        source=FilmSource(source_id="film_demo", path="/tmp/demo.mp4", duration=240, width=1920, height=1080),
        subtitles=[
            FilmSubtitleCue(cue_id="cue_1", start=12.0, end=14.0, text="I simply am not there."),
            FilmSubtitleCue(cue_id="cue_2", start=100.0, end=102.0, text="Is that a raincoat?"),
            FilmSubtitleCue(cue_id="cue_3", start=104.0, end=105.0, text="Hey, Paul."),
        ],
    )
    vector = FilmSceneVector(
        scene_id="scene_visual_peak",
        start=98,
        end=106,
        visual_terms=["dark_ui", "high_contrast"],
        visual_profile={"brightness": 0.36, "contrast": 0.42, "edge_density": 0.16, "saturation": 0.22},
        motion_score=0.34,
        quality_score=0.88,
    )
    state = PipiState(
        config={"film_explainer": {"visual_hook_analyzer": {"scene_vector_enabled": True, "subtitle_anchor_enabled": False}}},
        story_package={"film_index": index.model_dump(), "film_scene_vectors": [vector.model_dump()]},
    )

    visual_candidates = build_visual_hook_candidates(state)
    state.story_package["film_visual_hook_candidates"] = [candidate.model_dump() for candidate in visual_candidates]
    report = select_teaser_hook(state)

    assert visual_candidates
    assert visual_candidates[0].hook_channel == "visual"
    assert visual_candidates[0].hook_type == "visual_violence_setup"
    assert report.selected is not None
    assert report.selected.hook_channel == "visual"
    assert "pre_violence_safe_cut" in report.selected.risk_flags


def test_visual_hook_analyzer_extends_raincoat_anchor_to_complete_beat():
    index = FilmIndex(
        source=FilmSource(source_id="film_demo", path="/tmp/demo.mp4", duration=240, width=1920, height=1080),
        subtitles=[
            FilmSubtitleCue(cue_id="cue_1", start=100.0, end=102.0, text="Is that a raincoat?"),
            FilmSubtitleCue(cue_id="cue_2", start=102.0, end=104.0, text="Yes, it is."),
            FilmSubtitleCue(cue_id="cue_3", start=104.0, end=108.0, text="In 87, Huey released this."),
            FilmSubtitleCue(cue_id="cue_4", start=108.0, end=112.0, text="Most people probably don't listen to the words."),
            FilmSubtitleCue(cue_id="cue_5", start=112.0, end=116.0, text="But they should."),
            FilmSubtitleCue(cue_id="cue_6", start=116.0, end=122.0, text="It's also a personal statement about the band itself."),
            FilmSubtitleCue(cue_id="cue_7", start=130.0, end=131.0, text="Hey, Paul."),
            FilmSubtitleCue(cue_id="cue_8", start=131.0, end=135.0, text="Now you."),
            FilmSubtitleCue(cue_id="cue_9", start=135.0, end=136.0, text="Stop it."),
        ],
    )
    state = PipiState(
        config={
            "film_explainer": {
                "visual_hook_analyzer": {
                    "scene_vector_enabled": False,
                    "subtitle_anchor_enabled": True,
                    "complete_visual_violence_setup_seconds": 42,
                }
            }
        },
        story_package={"film_index": index.model_dump()},
    )

    visual_candidates = build_visual_hook_candidates(state)
    raincoat = next(candidate for candidate in visual_candidates if candidate.source_scene_id == "cue_1")

    assert raincoat.start <= 99.3
    assert raincoat.end >= 136.7
    assert "Stop it" in raincoat.evidence_text
    assert "complete_visual_beat" in raincoat.risk_flags


def test_semantic_binder_preserves_complete_visual_teaser_window():
    index = FilmIndex(source=FilmSource(source_id="film_demo", path="/tmp/demo.mp4", duration=240))
    seg = Segment(seg_id="film_seg_001", order=1, purpose="hook", text="先看这段体面崩坏。", estimated_duration=4)
    teaser = {
        "teaser_id": "visual_hook_001",
        "hook_type": "visual_violence_setup",
        "hook_channel": "visual",
        "source_path": "/tmp/demo.mp4",
        "source_scene_id": "cue_1",
        "start": 99.2,
        "end": 136.8,
        "score": 0.9,
        "evidence_text": "Is that a raincoat? Yes, it is. Hey, Paul. Stop it.",
        "reason": "complete visual beat",
        "bridge_text": "体面的华尔街彻底裂开。",
        "return_text": "故事要从纽约华尔街的一顿晚餐说起。",
        "risk_flags": ["visual_violence_setup", "complete_visual_beat", "violence_needs_review"],
        "matched_terms": ["teaser_hook", "visual_violence_setup", "complete_visual_beat"],
    }
    state = PipiState(
        config={"film_explainer": {"max_single_clip_seconds": 8, "max_visual_teaser_seconds": 42}},
        final_script=Script(topic_id="film_demo", title="demo", hook=seg.text, outro="", segments=[seg]),
        story_package={
            "film_index": index.model_dump(),
            "film_teaser_hook": teaser,
            "film_semantic_scenes": [
                {
                    "scene_id": "scene_visual",
                    "start": 95,
                    "end": 140,
                    "role": "conflict",
                    "stage": "turning",
                    "summary": "雨衣段落的完整动作爆点",
                    "importance": 0.8,
                    "hook_score": 0.9,
                }
            ],
        },
    )

    bindings = build_semantic_bindings(state)
    state.story_package["film_clip_bindings"] = [binding.model_dump() for binding in bindings]
    report = build_rights_report(state)

    assert bindings[0].duration > 35
    assert "teaser_clip_cap" not in bindings[0].risk_flags
    assert "max_single_clip_cap" not in bindings[0].risk_flags
    assert not any(issue["rule_id"] == "single_clip_too_long" for issue in report.issues)


def test_semantic_binder_preserves_complete_dialogue_teaser_window():
    index = FilmIndex(source=FilmSource(source_id="film_demo", path="/tmp/demo.mp4", duration=240))
    seg = Segment(seg_id="film_seg_001", order=1, purpose="hook", text="先听他怎么承认。", estimated_duration=4)
    teaser = {
        "teaser_id": "teaser_001",
        "hook_type": "confession",
        "hook_channel": "dialogue",
        "source_path": "/tmp/demo.mp4",
        "source_scene_id": "cue_confession",
        "start": 80.0,
        "end": 90.5,
        "score": 0.91,
        "evidence_text": "I've killed a lot of people. Some people uptown. And some other people too.",
        "reason": "complete dialogue beat",
        "bridge_text": "他终于承认自己杀了很多人。",
        "return_text": "故事要从纽约华尔街的一顿晚餐说起。",
        "risk_flags": [],
        "matched_terms": ["confession", "complete_dialogue_beat", "dialogue_continuity_protected"],
    }
    state = PipiState(
        config={
            "film_explainer": {
                "max_single_clip_seconds": 8,
                "teaser_hook": {"max_dialogue_teaser_seconds": 14},
            }
        },
        final_script=Script(topic_id="film_demo", title="demo", hook=seg.text, outro="", segments=[seg]),
        story_package={
            "film_index": index.model_dump(),
            "film_teaser_hook": teaser,
            "film_semantic_scenes": [
                {
                    "scene_id": "scene_confession",
                    "start": 75,
                    "end": 95,
                    "role": "reveal",
                    "stage": "climax",
                    "summary": "完整自白段落",
                    "importance": 0.8,
                    "hook_score": 0.9,
                }
            ],
        },
    )

    bindings = build_semantic_bindings(state)

    assert bindings[0].duration > 10
    assert "teaser_clip_cap" not in bindings[0].risk_flags
    assert bindings[0].failed_channels == []


def test_teaser_bridge_caption_sits_in_lower_black_bar(tmp_path: Path):
    ass = tmp_path / "teaser.ass"

    _write_teaser_ass(
        ass,
        width=1920,
        height=1080,
        source_duration=8,
        bridge_duration=5,
        evidence_text="Is that a raincoat?",
        bridge_text="他以为自己只是在听一首流行歌。下一秒，体面的华尔街彻底裂开。",
        return_text="故事要从纽约华尔街的一顿晚餐说起。",
        bridge_caption_position="lower_black_bar",
    )

    bridge_style = next(line for line in ass.read_text(encoding="utf-8").splitlines() if line.startswith("Style: Bridge"))
    margin_v = int(bridge_style.split(",")[-2])

    assert margin_v < 70
    assert ",2,120,120," in bridge_style


def test_film_director_source_resolution_preserves_movie_shape():
    index = FilmIndex(
        source=FilmSource(
            source_id="film_demo",
            path="/tmp/demo.mp4",
            duration=120,
            width=1920,
            height=1078,
        )
    )
    state = PipiState(
        config={"film_explainer": {"resolution": "source", "source_resolution_max_long_edge": 1920}},
        target_aspect="landscape",
        story_package={"film_index": index.model_dump()},
    )

    assert film_director_resolution(state) == (1920, 1078)
