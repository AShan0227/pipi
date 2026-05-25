from pathlib import Path

from agents import material_curator
from core.segment_alignment import build_script_action_units, refresh_script_action_units
from core.state import MaterialAsset, MaterialPack, PipiState, Script, Segment, Speaker, VoiceClip


def test_build_script_action_units_uses_cached_word_timestamps():
    seg = Segment(
        seg_id="seg_setup",
        order=1,
        purpose="setup",
        text="先抛观点，然后展示证据，所以给结论",
        estimated_duration=4.0,
    )
    state = PipiState(
        config={"alignment": {"action_units": {"max_units_per_segment": 3, "max_chars": 12}}},
        final_script=Script(
            topic_id="topic",
            title="AI 大事",
            hook="先抛观点",
            outro="收束",
            segments=[seg],
        ),
        voice_clips=[
            VoiceClip(
                segment_id=seg.seg_id,
                speaker=Speaker.NARRATOR,
                text=seg.text,
                subtitle_text=seg.text,
                audio_path="/tmp/a.wav",
                duration=4.0,
                word_timestamps=[
                    {"word": "先", "start": 0.0, "end": 0.2},
                    {"word": "抛", "start": 0.2, "end": 0.4},
                    {"word": "观点", "start": 0.4, "end": 0.8},
                    {"word": "然后", "start": 1.0, "end": 1.35},
                    {"word": "展示", "start": 1.35, "end": 1.7},
                    {"word": "证据", "start": 1.7, "end": 2.1},
                    {"word": "所以", "start": 2.4, "end": 2.75},
                    {"word": "给", "start": 2.75, "end": 2.95},
                    {"word": "结论", "start": 2.95, "end": 3.4},
                ],
                word_timestamp_source="asr_word_timestamps",
                alignment_backend="faster_whisper",
            )
        ],
    )

    units = build_script_action_units(state)

    assert 1 <= len(units) <= 3
    assert all(unit.segment_id == "seg_setup" for unit in units)
    assert all(unit.timing_source == "asr_word_timestamps" for unit in units)
    assert units[0].start_ms == 0
    assert units[-1].end_ms <= 4000
    assert any(unit.purpose in {"evidence", "data"} for unit in units)
    assert any(unit.purpose == "takeaway" for unit in units)


def test_refresh_script_action_units_persists_to_story_package():
    seg = Segment(order=1, purpose="evidence", text="数据显示增长10倍", estimated_duration=2.0)
    state = PipiState(
        story_package={},
        final_script=Script(topic_id="topic", title="t", hook="h", outro="o", segments=[seg]),
        voice_clips=[
            VoiceClip(
                segment_id=seg.seg_id,
                speaker=Speaker.NARRATOR,
                text=seg.text,
                audio_path="/tmp/a.wav",
                duration=2.0,
            )
        ],
    )

    units = refresh_script_action_units(state, stage="unit_test", add_decision=False)

    assert state.action_units == units
    assert state.story_package["action_unit_stage"] == "unit_test"
    assert state.story_package["action_units"][0]["segment_id"] == seg.seg_id


def test_material_curator_matches_action_unit_text_when_segment_is_generic(tmp_path: Path):
    video = tmp_path / "source.webm"
    video.write_bytes(b"video")
    clip = MaterialAsset(
        kind="video_clip",
        provider="local:indexed",
        source_url="https://example.com/cline.webm",
        title="Cline coding assistant workflow",
        purpose="可检索视频片段",
        local_path=str(video),
        status="ready",
        metadata={
            "parent_asset_id": "mat_video",
            "clip_key": "mat_video:2.00:7.00",
            "start_seconds": 2.0,
            "end_seconds": 7.0,
            "index_text": "Cline coding assistant VS Code OpenRouter workflow",
        },
    )
    seg = Segment(
        seg_id="seg_generic",
        order=1,
        purpose="setup",
        text="先看这条真实来源",
        estimated_duration=4.0,
    )
    state = PipiState(
        config={
            "data_dir": str(tmp_path / "data"),
            "material_curator": {"enabled": True, "max_assignments": 1, "max_per_segment": 1, "min_score": 0.02},
        },
        material_pack=MaterialPack(topic_id="topic_1", assets=[clip]),
        final_script=Script(
            topic_id="topic_1",
            title="AI coding assistant",
            hook="AI 工具变了",
            outro="关注我",
            segments=[seg],
        ),
    )
    refresh_script_action_units(state, stage="test", add_decision=False)
    state.action_units[0].text = "Cline coding assistant 正在进入 VS Code OpenRouter workflow"
    state.action_units[0].keywords = ["Cline", "coding", "assistant", "VS Code", "OpenRouter"]

    updated = material_curator.run(state)

    semantic = [asset for asset in updated.material_pack.assets if asset.kind == "semantic_clip"]
    assert len(semantic) == 1
    assert semantic[0].metadata["script_action_unit_id"] == state.action_units[0].unit_id
    assert "Cline" in semantic[0].metadata["query_text"]
