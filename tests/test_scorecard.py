from core.state import PipiState, RenderOutput, Shot, Storyboard
from core.visual_spec import dump_visual_spec
from quality.scorecard import score_state


def test_scorecard_reports_pipi_specific_metrics():
    state = PipiState(
        config={"output": {"default_resolution": {"portrait": [1080, 1920]}}},
        target_aspect="portrait",
    )
    state.storyboard = Storyboard(
        script_id="s",
        resolution=(1080, 1920),
        shots=[
            Shot(
                segment_id="a",
                order=1,
                duration=2.0,
                visual_engine="screenshot",
                visual_prompt="https://example.com source",
            ),
            Shot(
                segment_id="b",
                order=2,
                duration=9.0,
                visual_engine="code_video",
                visual_prompt=dump_visual_spec("takeaway_card", title="重点判断"),
            ),
            Shot(
                segment_id="c",
                order=3,
                duration=3.0,
                visual_engine="image_motion",
                visual_prompt="ai generated still",
            ),
        ],
    )
    state.render_output = RenderOutput(
        video_path="/tmp/pipi-test.mp4",
        duration=14.0,
        resolution=(1080, 1920),
        aspect="portrait",
        has_subtitles=False,
    )

    card = score_state(state)

    assert card["score"] < 100
    assert card["metrics"]["real_material_ratio"] == 0.333
    assert card["metrics"]["visual_spec_ratio"] == 1.0
    assert any("最长镜头" in issue for issue in card["issues"])


def test_scorecard_does_not_count_visual_fallback_as_real_material():
    state = PipiState(
        config={"output": {"default_resolution": {"portrait": [1080, 1920]}}},
        target_aspect="portrait",
    )
    state.storyboard = Storyboard(
        script_id="s",
        resolution=(1080, 1920),
        shots=[
            Shot(
                segment_id="a",
                order=1,
                duration=2.0,
                visual_engine="broll",
                visual_prompt='{"kind":"open_video","local_path":"/tmp/source.mp4"}',
                asset_status="ready_fallback_image_motion",
            ),
            Shot(segment_id="b", order=2, duration=2.0, visual_engine="code_video"),
        ],
    )

    card = score_state(state)

    assert card["metrics"]["real_material_ratio"] == 0.0


def test_scorecard_reports_frontier_motion_and_brand_asset_gates(tmp_path):
    icon = tmp_path / "openai.svg"
    icon.write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")
    state = PipiState(
        config={
            "output": {"default_resolution": {"portrait": [1080, 1920]}},
            "quality_gates": {
                "frontier_editorial": {
                    "enabled": True,
                    "min_real_material_ratio": 0.0,
                    "min_motion_spec_ratio": 1.0,
                    "min_brand_asset_path_ratio": 1.0,
                    "require_claim_lineage": False,
                }
            },
        },
        target_aspect="portrait",
    )
    state.storyboard = Storyboard(
        script_id="s",
        resolution=(1080, 1920),
        shots=[
            Shot(
                segment_id="a",
                order=1,
                duration=2.0,
                visual_engine="screenshot",
                motion_spec={
                    "visual_spec": "pipi.motion.v1",
                    "asset_layers": [
                        {"type": "brand_icon", "asset_id": "brand_openai_label", "path": str(icon), "text": "OpenAI"}
                    ],
                },
            ),
            Shot(
                segment_id="b",
                order=2,
                duration=2.0,
                visual_engine="broll",
                visual_prompt='{"kind":"open_video","local_path":"/tmp/source.mp4"}',
                motion_spec={
                    "visual_spec": "pipi.motion.v1",
                    "asset_layers": [
                        {"type": "brand_icon", "asset_id": "brand_missing", "text": "Missing"}
                    ],
                },
            ),
        ],
    )

    card = score_state(state)

    assert card["metrics"]["motion_spec_ratio"] == 1.0
    assert card["metrics"]["brand_asset_layer_count"] == 2
    assert card["metrics"]["brand_asset_layer_bound_count"] == 1
    assert card["metrics"]["brand_asset_path_ratio"] == 0.5
    assert any("品牌/图标上层图层缺本地可发布资产" in issue for issue in card["issues"])


def test_scorecard_flags_repeated_broll_parent_sources():
    state = PipiState(
        config={"output": {"default_resolution": {"portrait": [1080, 1920]}}},
        target_aspect="portrait",
    )
    repeated_prompt = (
        '{"kind":"semantic_clip","local_path":"/tmp/source.webm",'
        '"source_url":"https://upload.wikimedia.org/source.webm",'
        '"parent_key":"mat_video","clip_key":"mat_video:2:7"}'
    )
    state.storyboard = Storyboard(
        script_id="s",
        resolution=(1080, 1920),
        shots=[
            Shot(segment_id="a", order=1, duration=3, visual_engine="broll", visual_prompt=repeated_prompt),
            Shot(segment_id="b", order=2, duration=3, visual_engine="broll", visual_prompt=repeated_prompt),
            Shot(segment_id="c", order=3, duration=3, visual_engine="code_video", visual_prompt=dump_visual_spec("takeaway_card", title="判断")),
        ],
    )
    state.render_output = RenderOutput(
        video_path="/tmp/pipi-test.mp4",
        duration=9.0,
        resolution=(1080, 1920),
        aspect="portrait",
        has_subtitles=True,
    )

    card = score_state(state)

    assert card["metrics"]["repeated_video_parent_count"] == 1
    assert card["metrics"]["max_video_parent_reuse"] == 2
    assert card["metrics"]["repeated_video_clip_count"] == 1
    assert any("本地视频素材 clip/scene 重复" in issue for issue in card["issues"])


def test_scorecard_allows_different_clips_from_same_parent_source():
    state = PipiState(
        config={"output": {"default_resolution": {"portrait": [1080, 1920]}}},
        target_aspect="portrait",
    )
    state.storyboard = Storyboard(
        script_id="s",
        resolution=(1080, 1920),
        shots=[
            Shot(
                segment_id="a",
                order=1,
                duration=3,
                visual_engine="broll",
                visual_prompt=(
                    '{"kind":"semantic_clip","local_path":"/tmp/source.webm",'
                    '"source_url":"https://upload.wikimedia.org/source.webm",'
                    '"parent_key":"mat_video","clip_key":"mat_video:2:7"}'
                ),
            ),
            Shot(
                segment_id="b",
                order=2,
                duration=3,
                visual_engine="broll",
                visual_prompt=(
                    '{"kind":"semantic_clip","local_path":"/tmp/source.webm",'
                    '"source_url":"https://upload.wikimedia.org/source.webm",'
                    '"parent_key":"mat_video","clip_key":"mat_video:12:17"}'
                ),
            ),
        ],
    )
    state.render_output = RenderOutput(
        video_path="/tmp/pipi-test.mp4",
        duration=6.0,
        resolution=(1080, 1920),
        aspect="portrait",
        has_subtitles=True,
    )

    card = score_state(state)

    assert card["metrics"]["repeated_video_parent_count"] == 1
    assert card["metrics"]["repeated_video_clip_count"] == 0
    assert not any("本地视频素材 clip/scene 重复" in issue for issue in card["issues"])


def test_scorecard_flags_subtitle_overflow(tmp_path):
    ass = tmp_path / "subs.ass"
    ass.write_text(
        """[Script Info]
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Default,Hiragino Sans GB,86,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,1,0,0,0,100,100,0,0,1,6,2,5,92,92,0,1
[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
Dialogue: 0,0:00:00.00,0:00:02.00,Default,,0,0,0,,Claude Code on your Phone 这个来源特别长
""",
        encoding="utf-8",
    )
    state = PipiState(
        config={
            "output": {
                "default_resolution": {"portrait": [1080, 1920]},
                "subtitles": {"max_chars": 11},
            }
        },
        target_aspect="portrait",
    )
    state.storyboard = Storyboard(
        script_id="s",
        resolution=(1080, 1920),
        shots=[Shot(segment_id="a", order=1, duration=2.0, visual_engine="screenshot")],
    )
    state.render_output = RenderOutput(
        video_path="/tmp/pipi-test.mp4",
        duration=2.0,
        resolution=(1080, 1920),
        aspect="portrait",
        has_subtitles=True,
        subtitle_path=str(ass),
    )

    card = score_state(state)

    assert card["metrics"]["subtitle_overflow_event_count"] == 1
    assert any("字幕存在" in issue for issue in card["issues"])
