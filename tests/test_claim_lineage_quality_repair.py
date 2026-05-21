from __future__ import annotations

from core.material_contract import bind_script_to_material
from core.state import MaterialAsset, MaterialPack, PipiState, Script, Segment, Shot, Storyboard
from core.visual_spec import dump_visual_spec
from quality.repair_loop import repair_state
from quality.scorecard import score_state


def test_bind_script_to_material_attaches_claim_lineage(tmp_path):
    image = tmp_path / "source.png"
    image.write_bytes(b"fake image bytes")
    asset = MaterialAsset(
        asset_id="mat_source",
        kind="web_screenshot",
        provider="source",
        source_url="https://example.com/openai",
        title="OpenAI product page",
        description="OpenAI 发布了一个企业 AI 产品",
        purpose="OpenAI 企业 AI 产品来源截图",
        local_path=str(image),
        status="ready",
    )
    segment = Segment(
        order=1,
        purpose="evidence",
        text="OpenAI 企业产品发布是今天的关键信号",
        visual_style="image_motion",
    )
    script = Script(
        topic_id="topic",
        title="AI 大事",
        hook="别只盯发布会",
        segments=[segment],
        outro="完",
    )
    state = PipiState(material_pack=MaterialPack(topic_id="topic", assets=[asset]))

    bound, report = bind_script_to_material(script, state)
    bound_segment = bound.segments[0]

    assert report["bound_segments"] == 1
    assert bound_segment.claim_lineage is not None
    assert bound_segment.material_ids == ["mat_source"]
    assert bound_segment.source_urls == ["https://example.com/openai"]
    assert bound_segment.claim_lineage.support_level == "source"
    assert "material_role=evidence_primary" in bound_segment.visual_hint
    assert "source_audio_policy=mute" in bound_segment.visual_hint


def test_scorecard_penalizes_unsupported_claim_lineage():
    segment = Segment(order=1, purpose="evidence", text="OpenAI 发布了新产品")
    script = Script(topic_id="topic", title="AI 大事", hook="别只盯发布会", segments=[segment], outro="")
    state = PipiState(final_script=script)
    state.storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                segment_id=segment.seg_id,
                order=1,
                duration=3.0,
                visual_engine="image_motion",
                visual_prompt="no source",
            )
        ],
    )

    scorecard = score_state(state)

    assert scorecard["metrics"]["unsupported_claim_count"] == 1
    assert any("未绑定证据" in issue for issue in scorecard["issues"])


def test_quality_repair_replaces_image_motion_with_bound_real_asset(tmp_path):
    image = tmp_path / "source.png"
    image.write_bytes(b"fake image bytes")
    asset = MaterialAsset(
        asset_id="mat_source",
        kind="web_screenshot",
        provider="source",
        source_url="https://example.com/source",
        title="Source screenshot",
        local_path=str(image),
        status="ready",
    )
    segment = Segment(
        order=1,
        purpose="evidence",
        text="这条来源说明了问题",
        material_ids=["mat_source"],
        source_urls=["https://example.com/source"],
    )
    script = Script(topic_id="topic", title="AI 大事", hook="别只盯发布会", segments=[segment], outro="")
    state = PipiState(
        final_script=script,
        material_pack=MaterialPack(topic_id="topic", assets=[asset]),
        config={"quality_repair": {"enabled": True}},
    )
    state.storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                segment_id=segment.seg_id,
                order=1,
                duration=9.0,
                visual_engine="image_motion",
                visual_prompt="fallback visual",
            )
        ],
    )

    repaired, report = repair_state(state)
    shot = repaired.storyboard.shots[0]

    assert report["duration_caps"] == 1
    assert report["image_motion_replaced_with_real_assets"] == 1
    assert shot.visual_engine == "screenshot"
    assert "mat_source" in shot.visual_prompt
    assert shot.duration == 6.5


def test_quality_repair_removes_material_gap_card():
    segment = Segment(order=1, purpose="evidence", text="缺素材时不要显示内部卡片")
    script = Script(topic_id="topic", title="AI 大事", hook="别只盯发布会", segments=[segment], outro="")
    state = PipiState(final_script=script, config={"quality_repair": {"enabled": True}})
    state.storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                segment_id=segment.seg_id,
                order=1,
                duration=3.0,
                visual_engine="code_video",
                visual_prompt=dump_visual_spec("material_gap_card", title="资料缺口", kicker="二次补抓"),
            )
        ],
    )

    repaired, report = repair_state(state)
    shot = repaired.storyboard.shots[0]

    assert report["removed_gap_cards"] == 1
    assert shot.visual_engine == "blank"
    assert shot.caption_overlay == ""


def test_quality_repair_blanks_generic_text_cards():
    segment = Segment(order=1, purpose="opinion", text="这句判断不要变成画面里的大字卡。")
    script = Script(topic_id="topic", title="AI 大事", hook="别只盯发布会", segments=[segment], outro="")
    state = PipiState(final_script=script, config={"quality_repair": {"enabled": True}})
    state.storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                segment_id=segment.seg_id,
                order=1,
                duration=3.0,
                visual_engine="code_video",
                visual_prompt=dump_visual_spec("takeaway_card", title="我的判断", body=segment.text),
            )
        ],
    )

    repaired, report = repair_state(state)
    shot = repaired.storyboard.shots[0]

    assert report["text_cards_blanked"] == 1
    assert shot.visual_engine == "blank"
    assert shot.visual_prompt == "text_card_generation_disabled"
    assert shot.caption_overlay == ""


def test_quality_repair_keeps_real_data_card():
    segment = Segment(order=1, purpose="data", text="仓库 star 数冲到 160569。")
    script = Script(topic_id="topic", title="AI 大事", hook="别只盯发布会", segments=[segment], outro="")
    state = PipiState(final_script=script, config={"quality_repair": {"enabled": True}})
    state.storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                segment_id=segment.seg_id,
                order=1,
                duration=3.0,
                visual_engine="code_video",
                visual_prompt=dump_visual_spec("data_card", title="热门仓库 stars", metrics={"transformers": "160569"}),
            )
        ],
    )

    repaired, report = repair_state(state)

    assert "text_cards_blanked" not in report
    assert repaired.storyboard.shots[0].visual_engine == "code_video"


def test_quality_repair_blanks_unbacked_factual_image_motion():
    segment = Segment(order=1, purpose="evidence", text="没有真实素材时不要生成假画面")
    script = Script(topic_id="topic", title="AI 大事", hook="别只盯发布会", segments=[segment], outro="")
    state = PipiState(final_script=script, config={"quality_repair": {"enabled": True}})
    state.storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                segment_id=segment.seg_id,
                order=1,
                duration=3.0,
                visual_engine="image_motion",
                visual_prompt="AI news documentary context",
            )
        ],
    )

    repaired, report = repair_state(state)
    shot = repaired.storyboard.shots[0]

    assert report["unbacked_fact_motion_blanked"] == 1
    assert shot.visual_engine == "blank"
    assert shot.caption_overlay == ""


def test_quality_repair_blanks_decorative_image_motion_placeholder():
    segment = Segment(order=1, purpose="outro", text="最后收束观点")
    script = Script(topic_id="topic", title="AI 大事", hook="别只盯发布会", segments=[segment], outro="")
    state = PipiState(final_script=script, config={"quality_repair": {"enabled": True}})
    state.storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                segment_id=segment.seg_id,
                order=1,
                duration=3.0,
                visual_engine="image_motion",
                visual_prompt="abstract newsroom workflow background, real-material bridge, no readable text",
            )
        ],
    )

    repaired, report = repair_state(state)
    shot = repaired.storyboard.shots[0]

    assert report["decorative_image_motion_blanked"] == 1
    assert shot.visual_engine == "blank"
    assert shot.visual_prompt == "decorative_image_motion_hidden"


def test_quality_repair_caps_indexed_broll_instead_of_looping():
    segment = Segment(order=1, purpose="evidence", text="这段视频只有两秒素材")
    script = Script(topic_id="topic", title="AI 大事", hook="别只盯发布会", segments=[segment], outro="")
    state = PipiState(final_script=script, config={"quality_repair": {"enabled": True}})
    state.storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                shot_id="shot_video",
                segment_id=segment.seg_id,
                order=1,
                duration=7.0,
                visual_engine="broll",
                visual_prompt=(
                    '{"kind":"semantic_clip","local_path":"clip.mp4",'
                    '"start_seconds":4.0,"end_seconds":6.0,'
                    '"clip_key":"clip:4:6","complete_action":true}'
                ),
            )
        ],
    )

    repaired, report = repair_state(state)

    assert report["action_unit_overlong_capped"] == 1
    assert repaired.storyboard.shots[0].duration == 2.0
    assert any(shot.visual_engine == "blank" for shot in repaired.storyboard.shots[1:])
