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
    assert any("本地视频素材来源重复" in issue for issue in card["issues"])
