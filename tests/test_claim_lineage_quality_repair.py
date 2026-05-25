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
    assert report["missing_visual_ai_gen"] == 1
    assert shot.visual_engine == "ai_gen"
    assert shot.caption_overlay == ""


def test_quality_repair_replaces_director_blank_material_gap():
    segment = Segment(order=1, purpose="evidence", text="素材缺口要用补抓或生成补齐")
    script = Script(topic_id="topic", title="AI 大事", hook="别只盯发布会", segments=[segment], outro="")
    state = PipiState(final_script=script, config={"quality_repair": {"enabled": True}})
    state.storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                segment_id=segment.seg_id,
                order=1,
                duration=3.0,
                visual_engine="blank",
                visual_prompt="material_gap_hidden_no_real_source",
            )
        ],
    )

    repaired, report = repair_state(state)
    shot = repaired.storyboard.shots[0]

    assert report["blank_material_gaps_replaced"] == 1
    assert report["missing_visual_ai_gen"] == 1
    assert shot.visual_engine == "ai_gen"
    assert shot.caption_overlay == ""


def test_quality_repair_does_not_reuse_same_real_source_for_multiple_gaps(tmp_path):
    screenshot = tmp_path / "same_source.png"
    screenshot.write_bytes(b"png")
    segment = Segment(
        order=1,
        purpose="evidence",
        text="同一段里如果缺两个画面，也不能重复塞同一张来源截图。",
        material_ids=["mat_source"],
    )
    script = Script(topic_id="topic", title="AI 大事", hook="别只盯发布会", segments=[segment], outro="")
    state = PipiState(
        final_script=script,
        material_pack=MaterialPack(
            topic_id="topic",
            assets=[
                MaterialAsset(
                    asset_id="mat_source",
                    kind="web_screenshot",
                    provider="source",
                    source_url="https://example.com/same-source",
                    title="same source",
                    local_path=str(screenshot),
                    status="ready",
                )
            ],
        ),
        config={"quality_repair": {"enabled": True}},
    )
    state.storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(segment_id=segment.seg_id, order=1, duration=3.0, visual_engine="blank", visual_prompt="material_gap_hidden_no_real_source"),
            Shot(segment_id=segment.seg_id, order=2, duration=3.0, visual_engine="blank", visual_prompt="material_gap_hidden_no_real_source"),
        ],
    )

    repaired, report = repair_state(state)
    prompts = [shot.visual_prompt for shot in repaired.storyboard.shots]

    assert report["blank_material_gaps_replaced"] == 2
    assert sum("same-source" in prompt for prompt in prompts) == 1
    assert any(shot.visual_engine == "ai_gen" for shot in repaired.storyboard.shots)


def test_quality_repair_caps_short_video_used_for_blank_gap(tmp_path):
    video = tmp_path / "short.mp4"
    video.write_bytes(b"fake video")
    segment = Segment(
        order=1,
        purpose="evidence",
        text="这个缺口会被一段短视频素材补上",
        material_ids=["mat_short"],
    )
    script = Script(topic_id="topic", title="AI 大事", hook="别只盯发布会", segments=[segment], outro="")
    state = PipiState(
        final_script=script,
        material_pack=MaterialPack(
            topic_id="topic",
            assets=[
                MaterialAsset(
                    asset_id="mat_short",
                    kind="video_clip",
                    source_url="https://example.com/video",
                    title="short source clip",
                    local_path=str(video),
                    status="ready",
                    metadata={
                        "start_seconds": 4.24,
                        "end_seconds": 5.81,
                        "clip_key": "short:4.24:5.81",
                        "clip_quality_score": 0.8,
                    },
                )
            ],
        ),
        config={"quality_repair": {"enabled": True}},
    )
    state.storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                segment_id=segment.seg_id,
                order=1,
                duration=4.2,
                visual_engine="blank",
                visual_prompt="material_gap_hidden_no_real_source",
            )
        ],
    )

    repaired, report = repair_state(state)

    assert report["blank_material_gaps_replaced"] == 1
    assert report["action_unit_overlong_capped"] == 1
    assert repaired.storyboard.shots[0].visual_engine == "broll"
    assert repaired.storyboard.shots[0].duration == 1.57
    assert any(shot.visual_engine == "ai_gen" for shot in repaired.storyboard.shots[1:])


def test_quality_repair_renames_duplicate_shot_ids():
    segment = Segment(order=1, purpose="evidence", text="两个镜头不能写到同一个渲染文件")
    script = Script(topic_id="topic", title="AI 大事", hook="别只盯发布会", segments=[segment], outro="")
    state = PipiState(final_script=script, config={"quality_repair": {"enabled": True}})
    state.storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(shot_id="shot_same", segment_id=segment.seg_id, order=1, duration=1.0, visual_engine="screenshot"),
            Shot(shot_id="shot_same", segment_id=segment.seg_id, order=2, duration=1.0, visual_engine="screenshot"),
        ],
    )

    repaired, report = repair_state(state)
    shot_ids = [shot.shot_id for shot in repaired.storyboard.shots]

    assert report["duplicate_shot_ids_renamed"] == 1
    assert shot_ids == ["shot_same", "shot_same_dup2"]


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

    assert report["text_cards_replaced"] == 1
    assert report["missing_visual_ai_gen"] == 1
    assert shot.visual_engine == "ai_gen"
    assert shot.caption_overlay == ""


def test_quality_repair_turns_data_card_into_local_advanced_animation():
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

    assert report["text_cards_replaced"] == 1
    assert report["missing_visual_vibe_motion"] == 1
    assert repaired.storyboard.shots[0].visual_engine == "vibe_motion"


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

    assert report["unbacked_fact_motion_replaced"] == 1
    assert report["missing_visual_ai_gen"] == 1
    assert shot.visual_engine == "ai_gen"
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

    assert report["decorative_image_motion_replaced"] == 1
    assert report["missing_visual_ai_gen"] == 1
    assert shot.visual_engine == "ai_gen"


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
    assert any(shot.visual_engine == "ai_gen" for shot in repaired.storyboard.shots[1:])


def test_quality_repair_uses_real_material_fillers_when_available(tmp_path):
    source_video = tmp_path / "source.mp4"
    source_video.write_bytes(b"fake video")
    filler_video = tmp_path / "filler.mp4"
    filler_video.write_bytes(b"fake video")
    segment = Segment(
        order=1,
        purpose="evidence",
        text="这段口播需要用真实素材补足",
        material_ids=["mat_filler"],
    )
    script = Script(topic_id="topic", title="AI 大事", hook="别只盯发布会", segments=[segment], outro="")
    state = PipiState(
        final_script=script,
        material_pack=MaterialPack(
            topic_id="topic",
            assets=[
                MaterialAsset(
                    asset_id="mat_source",
                    kind="semantic_clip",
                    source_url="https://example.com/source",
                    title="source",
                    local_path=str(source_video),
                    status="ready",
                    metadata={"start_seconds": 4.0, "end_seconds": 6.0, "clip_quality_score": 0.7},
                ),
                MaterialAsset(
                    asset_id="mat_filler",
                    kind="semantic_clip",
                    source_url="https://example.com/filler",
                    title="filler",
                    local_path=str(filler_video),
                    status="ready",
                    metadata={"start_seconds": 8.0, "end_seconds": 11.0, "clip_quality_score": 0.9},
                ),
            ],
        ),
        config={"quality_repair": {"enabled": True}},
    )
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
                    '{"kind":"semantic_clip","asset_id":"mat_source","local_path":"source.mp4",'
                    '"start_seconds":4.0,"end_seconds":6.0,'
                    '"clip_key":"clip:4:6","complete_action":true}'
                ),
            )
        ],
    )

    repaired, report = repair_state(state)

    assert report["action_unit_overlong_capped"] == 1
    assert report["action_unit_material_fillers"] == 1
    assert "action_unit_blank_fillers" not in report
    assert repaired.storyboard.shots[1].visual_engine == "broll"
    assert "mat_filler" in repaired.storyboard.shots[1].visual_prompt


def test_quality_repair_replaces_repeated_broll_source_with_unique_material(tmp_path):
    source_video = tmp_path / "source.mp4"
    source_video.write_bytes(b"fake video")
    filler_video = tmp_path / "filler.mp4"
    filler_video.write_bytes(b"fake video")
    segment_a = Segment(order=1, purpose="evidence", text="第一段用原始视频。")
    segment_b = Segment(order=2, purpose="evidence", text="第二段必须换素材。", material_ids=["mat_filler"])
    script = Script(
        topic_id="topic",
        title="AI 大事",
        hook="别只盯发布会",
        segments=[segment_a, segment_b],
        outro="",
    )
    repeated_prompt = (
        f'{{"kind":"semantic_clip","local_path":"{source_video}",'
        '"source_url":"https://example.com/source-video",'
        '"start_seconds":1.0,"end_seconds":4.0,'
        '"parent_key":"source-parent","clip_key":"source-parent:1:4"}}'
    )
    state = PipiState(
        final_script=script,
        material_pack=MaterialPack(
            topic_id="topic",
            assets=[
                MaterialAsset(
                    asset_id="mat_filler",
                    kind="semantic_clip",
                    provider="test",
                    source_url="https://example.com/filler-video",
                    title="filler",
                    local_path=str(filler_video),
                    status="ready",
                    metadata={"start_seconds": 6.0, "end_seconds": 9.0, "clip_key": "filler:6:9"},
                )
            ],
        ),
        config={"quality_repair": {"enabled": True}},
    )
    state.storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(segment_id=segment_a.seg_id, order=1, duration=3.0, visual_engine="broll", visual_prompt=repeated_prompt),
            Shot(segment_id=segment_b.seg_id, order=2, duration=3.0, visual_engine="broll", visual_prompt=repeated_prompt),
        ],
    )

    repaired, report = repair_state(state)

    assert report["repeated_broll_sources_quarantined"] == 1
    assert report["repeated_broll_sources_replaced"] == 1
    assert "source-parent:1:4" in repaired.storyboard.shots[0].visual_prompt
    assert "mat_filler" in repaired.storyboard.shots[1].visual_prompt
    assert repaired.storyboard.shots[1].visual_engine == "broll"


def test_quality_repair_retires_unstructured_numeric_code_video_cards():
    segment = Segment(order=1, purpose="data", text="这一段有 160569 个 stars，但不应该再生成旧文字卡。")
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
                visual_prompt="160569 stars",
                caption_overlay="160569",
            )
        ],
    )

    repaired, report = repair_state(state)

    assert report["text_cards_replaced"] == 1
    assert repaired.storyboard.shots[0].visual_engine in {"ai_gen", "vibe_motion"}
    assert repaired.storyboard.shots[0].caption_overlay == ""
