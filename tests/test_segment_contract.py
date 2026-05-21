import json

from core.segment_contract import build_segment_contracts, refresh_segment_contracts
from core.state import (
    ClaimLineage,
    MaterialAsset,
    MaterialPack,
    PipiState,
    Script,
    Segment,
    Shot,
    Speaker,
    Storyboard,
    VoiceClip,
)


def test_build_segment_contracts_carries_real_footage_policy(tmp_path):
    clip = tmp_path / "demo.mp4"
    clip.write_bytes(b"fake video")
    asset = MaterialAsset(
        asset_id="mat_demo",
        kind="semantic_clip",
        provider="yt-dlp",
        source_url="https://example.com/demo",
        title="Google product demo",
        local_path=str(clip),
        status="ready",
        metadata={
            "material_role": "action_demo",
            "source_audio_policy": "nat_pop",
            "start_seconds": 2.0,
            "end_seconds": 5.0,
            "action_units": [
                {
                    "unit_id": "au_demo",
                    "start_seconds": 2.0,
                    "end_seconds": 5.0,
                    "summary": "screen demo opens a workflow",
                }
            ],
        },
    )
    segment = Segment(
        seg_id="seg_1",
        order=1,
        purpose="evidence",
        text="Google 把模型放进工作流",
        material_ids=["mat_demo"],
        source_urls=["https://example.com/demo"],
        claim_lineage=ClaimLineage(
            segment_id="seg_1",
            order=1,
            purpose="evidence",
            text="Google 把模型放进工作流",
            material_ids=["mat_demo"],
            evidence_ids=["mat_demo"],
            source_urls=["https://example.com/demo"],
            support_level="ambient",
        ),
    )
    shot = Shot(
        segment_id="seg_1",
        order=1,
        duration=3.0,
        visual_engine="broll",
        visual_prompt=json.dumps(
            {
                "kind": "semantic_clip",
                "material_id": "mat_demo",
                "local_path": str(clip),
                "material_role": "action_demo",
                "source_audio_policy": "nat_pop",
                "action_unit_id": "au_demo",
            },
            ensure_ascii=False,
        ),
        transition_in="fade",
        transition_out="cut",
        asset_path=str(clip),
        asset_status="ready",
    )
    state = PipiState(
        config={
            "data_dir": str(tmp_path / "data"),
            "output": {"subtitles": {"inter_segment_gap_seconds": 0.2}},
        },
        final_script=Script(topic_id="topic", title="AI", hook="hook", segments=[segment], outro=""),
        material_pack=MaterialPack(topic_id="topic", assets=[asset]),
        storyboard=Storyboard(script_id="script_1", shots=[shot]),
        voice_clips=[
            VoiceClip(
                segment_id="seg_1",
                speaker=Speaker.NARRATOR,
                text=segment.text,
                audio_path=str(tmp_path / "voice.wav"),
                duration=3.0,
                word_timestamps=[{"word": "Google", "start": 0.0, "end": 0.4}],
            )
        ],
        story_package={
            "visual_needs": [
                {
                    "segment_id": "seg_1",
                    "real_material_required": True,
                    "coverage_status": "covered",
                    "matched_assets": ["mat_demo"],
                }
            ],
            "material_backfill_requests": [],
        },
    )

    contracts = build_segment_contracts(state)

    assert len(contracts) == 1
    row = contracts[0]
    assert row["contract_version"] == "segment_contract_v1"
    assert row["material_binding"]["material_roles"] == ["action_demo"]
    assert row["material_binding"]["source_audio_policies"] == ["nat_pop"]
    assert row["visual"]["shots"][0]["material_role"] == "action_demo"
    assert row["visual"]["shots"][0]["source_audio_policy"] == "nat_pop"
    assert row["visual"]["shots"][0]["action_unit_id"] == "au_demo"
    assert row["visual"]["shots"][0]["action_unit"]["summary"] == "screen demo opens a workflow"
    assert row["voice"]["word_timestamp_count"] == 1
    assert row["checks"]["can_render_segment"] is True


def test_refresh_segment_contracts_persists_stage_files(tmp_path):
    segment = Segment(seg_id="seg_1", order=1, purpose="opinion", text="这是一句判断")
    state = PipiState(
        config={"data_dir": str(tmp_path / "data")},
        final_script=Script(topic_id="topic", title="AI", hook="hook", segments=[segment], outro=""),
        story_package={},
        voice_clips=[
            VoiceClip(
                segment_id="seg_1",
                speaker=Speaker.NARRATOR,
                text=segment.text,
                audio_path=str(tmp_path / "voice.wav"),
                duration=1.2,
            )
        ],
        storyboard=Storyboard(
            script_id="script_1",
            shots=[
                Shot(
                    segment_id="seg_1",
                    order=1,
                    duration=1.2,
                    visual_engine="blank",
                    visual_prompt="",
                    asset_path=str(tmp_path / "blank.mp4"),
                    asset_status="ready",
                )
            ],
        ),
    )

    path = refresh_segment_contracts(state, stage="unit_test")

    assert path is not None
    assert path.exists()
    assert state.segment_contracts
    assert state.story_package["segment_contract_stage"] == "unit_test"
    stage_path = path.parent / "segment_contracts_unit_test.json"
    assert stage_path.exists()
