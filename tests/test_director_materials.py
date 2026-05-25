from pathlib import Path

from agents import director as director_module
from agents.director import (
    _apply_ai_generated_video_policy,
    _apply_comfyui_concept_fill,
    _apply_representative_opening,
    _apply_segment_bound_visual_hints,
    _boost_storyboard_video_ratio,
    _component_for_segment,
    _dedupe_storyboard_video_clips,
    _dedupe_storyboard_screenshots,
    _enforce_segment_visual_alignment,
    _fallback_shots_from_script,
    _inject_material_pack_assets,
    _material_usage_settings,
    _open_video_prompt_from_asset,
    _pick_video_asset_for_shot,
    _replace_generic_open_images_with_transition_bridges,
    _replace_unsupported_animation_fillers,
    _replace_weak_html_anim_cards,
    _replace_with_segment_keyword_motion,
    _safe_material_screenshot_targets,
    _sanitize_storyboard_public_text,
    _segment_metrics,
    _split_overlong_semantic_broll,
    _split_overlong_visual_shots,
    _trim_redundant_animation_body,
)
from core.state import MaterialAsset, MaterialPack, PipiState, Script, Segment, Shot, Storyboard
from core.visual_spec import parse_visual_spec


def _script() -> Script:
    return Script(
        topic_id="topic_1",
        title="AI daily news",
        hook="今天 AI 圈有三件事值得看",
        outro="关注我，明天继续拆。",
        segments=[
            Segment(seg_id="seg_hook", order=1, purpose="hook", text="今天 AI 圈有三件事值得看"),
            Segment(seg_id="seg_setup", order=2, purpose="setup", text="先看第一条来源"),
            Segment(seg_id="seg_reveal", order=3, purpose="reveal", text="真正变化在产品侧"),
            Segment(seg_id="seg_data", order=4, purpose="data", text="这里有两个关键数字"),
        ],
    )


def test_director_no_fallback_blocks_when_ready_material_gate_fails(monkeypatch):
    def fail_llm(*args, **kwargs):
        raise AssertionError("director LLM should not run before material gate passes")

    monkeypatch.setattr(director_module, "call_llm_json", fail_llm)
    state = PipiState(
        config={
            "pipeline": {"no_fallback_mode": True},
            "material_gate": {"enabled": True, "min_ready_assets": 1, "min_ready_sources": 1, "block_on_fail": True},
            "output": {"default_resolution": {"portrait": [1080, 1920]}},
        },
        brand={
            "channel_name": "PIPI 播客",
            "tagline": "AI news",
            "audience": {"core": 0.4, "middle": 0.4, "outer": 0.2},
            "content_formula": {"info": 0.5, "fun": 0.2, "opinion": 0.2, "utility": 0.1},
            "tone": ["sharp"],
        },
        final_script=_script(),
        material_pack=MaterialPack(
            topic_id="topic_1",
            assets=[
                MaterialAsset(
                    kind="video_query",
                    title="AI demo",
                    status="candidate",
                    metadata={"query": "AI demo", "candidates": [{"url": "https://youtube.com/watch?v=1"}]},
                )
            ],
        ),
    )

    updated = director_module.run(state)

    assert updated.storyboard is None
    assert any(err.agent == "director" and "ready 素材不足" in err.message for err in updated.errors)
    assert updated.decisions[-1].decision_type == "material_gate"


def test_segment_bound_visual_hints_replace_card_filler_with_screenshot(tmp_path):
    shot = tmp_path / "source.png"
    shot.write_bytes(b"png")
    script = Script(
        topic_id="topic_1",
        title="AI daily news",
        hook="",
        segments=[
            Segment(
                seg_id="seg_news",
                order=1,
                purpose="setup",
                text="先看 Gowers 的原文",
                visual_style="screenshot",
                visual_hint=(
                    "material_id=mat_gowers; kind=web_screenshot; "
                    "title=A recent experience with ChatGPT 5.5 Pro; "
                    "source_url=https://gowers.wordpress.com/post; "
                    f"local_path={shot}; query=Gowers ChatGPT"
                ),
            )
        ],
        outro="",
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        aspect="portrait",
        resolution=(1080, 1920),
        shots=[
            Shot(
                shot_id="shot_1",
                segment_id="seg_news",
                order=1,
                duration=4.0,
                visual_engine="html_anim",
                visual_prompt="{\"visual_spec\":\"pipi.v1\",\"component\":\"process_card\"}",
            )
        ],
    )

    report = _apply_segment_bound_visual_hints(storyboard, script)

    assert report["segment_bound_visual_replacements"] == 1
    assert storyboard.shots[0].visual_engine == "screenshot"
    assert str(shot) in storyboard.shots[0].visual_prompt
    assert "gowers.wordpress.com" in storyboard.shots[0].visual_prompt


def test_material_gap_card_hides_internal_pipeline_terms():
    shot = Shot(
        shot_id="shot_1",
        segment_id="seg_1",
        order=1,
        duration=3,
        visual_engine="broll",
        visual_prompt="",
    )

    director_module._demote_to_material_gap_card(shot, "utility: 避免重复视频片段")

    assert shot.visual_engine == "blank"
    assert "避免重复视频片段" not in shot.visual_prompt
    assert "utility:" not in shot.visual_prompt
    assert shot.visual_prompt == "material_gap_hidden_no_real_source"


def test_bound_video_hint_keeps_clip_timing_metadata():
    segment = Segment(
        seg_id="seg_1",
        order=1,
        purpose="setup",
        text="DeepSeek V4 这段要看对应视频",
        visual_hint=(
            "material_id=mat_video; kind=video_clip; title=DeepSeek V4 scene; "
            "source_url=https://example.com/video; local_path=/tmp/source.mp4; "
            "clip_key=mat_video:7.00:12.00; parent_key=mat_video; "
            "start_seconds=7.0; end_seconds=12.0; "
            "source_scene_key=mat_video:scene:1; scene_detector=pyscenedetect_content"
        ),
    )

    bound = director_module._bound_visual_from_segment(segment)

    assert bound is not None
    engine, prompt = bound
    payload = director_module.json.loads(prompt)
    assert engine == "broll"
    assert payload["start_seconds"] == 7.0
    assert payload["end_seconds"] == 12.0
    assert payload["clip_key"] == "mat_video:7.00:12.00"
    assert payload["source_scene_key"] == "mat_video:scene:1"


def test_open_video_prompt_carries_action_unit_and_audio_policy(tmp_path):
    video = tmp_path / "source.mp4"
    video.write_bytes(b"video")
    asset = MaterialAsset(
        asset_id="mat_video",
        kind="semantic_clip",
        provider="source:indexed",
        source_url="https://example.com/video",
        title="Complete product workflow",
        local_path=str(video),
        status="ready",
        purpose="setup",
        metadata={
            "clip_key": "mat_video:2.00:5.00",
            "parent_asset_id": "mat_video",
            "start_seconds": 2.0,
            "end_seconds": 5.0,
            "material_role": "action_demo",
            "source_audio_policy": "duck",
            "action_unit_id": "mat_video:2.00:5.00:au:scene_0",
            "complete_action": True,
            "keep_whole_action": True,
            "action_unit_boundary_source": "pyscenedetect_content",
            "action_units": [
                {
                    "unit_id": "mat_video:2.00:5.00:au:scene_0",
                    "start_seconds": 2.0,
                    "end_seconds": 5.0,
                    "complete_action": True,
                    "keep_whole_action": True,
                    "boundary_source": "pyscenedetect_content",
                }
            ],
        },
    )

    payload = director_module.json.loads(_open_video_prompt_from_asset(asset))

    assert payload["action_unit_id"] == "mat_video:2.00:5.00:au:scene_0"
    assert payload["complete_action"] is True
    assert payload["keep_whole_action"] is True
    assert payload["source_audio_policy"] == "duck"
    assert payload["action_units"][0]["boundary_source"] == "pyscenedetect_content"


def test_unstructured_broll_is_rebound_to_real_video_asset(tmp_path):
    video = tmp_path / "source.mp4"
    video.write_bytes(b"video")
    storyboard = Storyboard(
        script_id="script_1",
        shots=[
            Shot(
                shot_id="shot_raw_broll",
                segment_id="seg_1",
                order=1,
                duration=3,
                visual_engine="broll",
                visual_prompt="AI news documentary b-roll, no readable text",
            )
        ],
    )
    pack = MaterialPack(
        topic_id="topic_1",
        assets=[
            MaterialAsset(
                asset_id="mat_video",
                kind="video_clip",
                provider="source:indexed",
                source_url="https://example.com/source.mp4",
                title="Real source clip",
                local_path=str(video),
                status="ready",
                metadata={
                    "parent_asset_id": "mat_video",
                    "clip_key": "mat_video:1.00:4.00",
                    "start_seconds": 1.0,
                    "end_seconds": 4.0,
                },
            )
        ],
    )

    report = _dedupe_storyboard_video_clips(storyboard, pack, max_parent_reuse=1)

    payload = director_module.json.loads(storyboard.shots[0].visual_prompt)
    assert report["deduped_video_replacements"] == 1
    assert payload["kind"] == "semantic_clip"
    assert payload["local_path"] == str(video)


def test_segment_metrics_ignore_calendar_dates():
    date_only = Segment(
        seg_id="seg_date",
        order=1,
        purpose="outro",
        text="所以5月9日真正的AI大事，不是某个模型又多会写代码",
    )
    metric = Segment(
        seg_id="seg_metric",
        order=2,
        purpose="data",
        text="Anthropic 以10x/year增长，开发者做了890000次分析",
    )

    assert _segment_metrics(date_only) == {}
    assert _component_for_segment(date_only) != "data_card"
    assert "10x/year" in _segment_metrics(metric)
    assert _component_for_segment(metric) == "data_card"


def test_weak_html_anim_card_is_replaced_with_nearby_real_material():
    script = Script(
        topic_id="topic_1",
        title="AI daily news",
        hook="",
        segments=[
            Segment(seg_id="seg_source", order=1, purpose="evidence", text="先看来源截图"),
            Segment(
                seg_id="seg_outro",
                order=2,
                purpose="outro",
                text="所以5月9日真正的AI大事，不是某个模型又多会写代码",
            ),
        ],
        outro="",
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                shot_id="shot_real",
                segment_id="seg_source",
                order=1,
                duration=4,
                visual_engine="screenshot",
                visual_prompt='{"kind":"web_screenshot","local_path":"/tmp/source.png","title":"真实来源"}',
            ),
            Shot(
                shot_id="shot_bad",
                segment_id="seg_outro",
                order=2,
                duration=4,
                visual_engine="html_anim",
                visual_prompt=(
                    '{"visual_spec":"pipi.v1","component":"data_card",'
                    '"kicker":"最后记住","title":"所以5月9日真正的AI大事",'
                    '"metrics":{"5":"5","9":"9"},"items":["5","9","最后记住"]}'
                ),
            ),
        ],
    )

    report = _replace_weak_html_anim_cards(storyboard, script)

    assert report["weak_html_anim_cards_replaced"] == 1
    assert storyboard.shots[1].visual_engine == "screenshot"
    assert "source.png" in storyboard.shots[1].visual_prompt
    assert storyboard.shots[1].caption_overlay == ""


def test_script_echo_html_anim_card_is_replaced_before_render():
    script = Script(
        topic_id="topic_1",
        title="AI daily news",
        hook="",
        segments=[
            Segment(seg_id="seg_source", order=1, purpose="evidence", text="当天的真实来源截图在这里"),
            Segment(
                seg_id="seg_echo",
                order=2,
                purpose="setup",
                text="表面看，那天是一堆 AI 新闻同时刷屏，但真正要看的是谁在形成确定需求",
            ),
        ],
        outro="",
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                shot_id="shot_real",
                segment_id="seg_source",
                order=1,
                duration=4,
                visual_engine="broll",
                visual_prompt='{"kind":"semantic_clip","local_path":"/tmp/source.mp4","title":"真实视频"}',
            ),
            Shot(
                shot_id="shot_echo",
                segment_id="seg_echo",
                order=2,
                duration=4,
                visual_engine="html_anim",
                visual_prompt=director_module.dump_visual_spec(
                    "transition_card",
                    kicker="信息补充",
                    title="表面看，那天是",
                    body="表面看，那天是",
                    items=[],
                ),
            ),
        ],
    )

    report = _replace_weak_html_anim_cards(storyboard, script)

    assert report["weak_html_anim_cards_replaced"] == 1
    assert storyboard.shots[1].visual_engine == "broll"
    assert "source.mp4" in storyboard.shots[1].visual_prompt
    assert "表面看" not in storyboard.shots[1].visual_prompt


def test_text_metric_html_anim_card_is_replaced_before_render():
    script = Script(
        topic_id="topic_1",
        title="AI daily news",
        hook="",
        segments=[
            Segment(seg_id="seg_source", order=1, purpose="evidence", text="当天真实来源截图在这里"),
            Segment(
                seg_id="seg_metric",
                order=2,
                purpose="data",
                text="一边是10倍级别的增长叙事，另一边是10%的信任危机",
            ),
        ],
        outro="",
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                shot_id="shot_real",
                segment_id="seg_source",
                order=1,
                duration=4,
                visual_engine="screenshot",
                visual_prompt='{"kind":"web_screenshot","local_path":"/tmp/source.png","title":"真实来源"}',
            ),
            Shot(
                shot_id="shot_metric",
                segment_id="seg_metric",
                order=2,
                duration=4,
                visual_engine="html_anim",
                visual_prompt=director_module.dump_visual_spec(
                    "data_card",
                    kicker="信息补充",
                    title="一边是10倍级别的增长叙事",
                    metrics={"10倍": "10倍", "10%": "10%"},
                    items=["10倍", "10%", "信息补充"],
                ),
            ),
        ],
    )

    report = _replace_weak_html_anim_cards(storyboard, script)

    assert report["weak_html_anim_cards_replaced"] == 1
    assert storyboard.shots[1].visual_engine == "screenshot"
    assert "source.png" in storyboard.shots[1].visual_prompt


def test_text_metric_html_anim_card_without_real_material_becomes_animation():
    script = Script(
        topic_id="topic_1",
        title="AI daily news",
        hook="",
        segments=[
            Segment(
                seg_id="seg_metric",
                order=1,
                purpose="data",
                text="一边是10倍级别的增长叙事，另一边是10%的信任危机",
            ),
        ],
        outro="",
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                shot_id="shot_metric",
                segment_id="seg_metric",
                order=1,
                duration=4,
                visual_engine="html_anim",
                visual_prompt=director_module.dump_visual_spec(
                    "data_card",
                    kicker="信息补充",
                    title="一边是10倍级别的增长叙事",
                    metrics={"10倍": "10倍", "10%": "10%"},
                    items=["10倍", "10%", "信息补充"],
                ),
            ),
        ],
    )

    report = _replace_weak_html_anim_cards(storyboard, script)

    assert report["weak_html_anim_cards_downgraded"] == 1
    assert storyboard.shots[0].visual_engine == "blank"
    assert "信息补充" not in storyboard.shots[0].visual_prompt


def test_single_sided_compare_html_anim_card_is_replaced():
    script = Script(
        topic_id="topic_1",
        title="AI daily news",
        hook="",
        segments=[
            Segment(seg_id="seg_source", order=1, purpose="evidence", text="当天真实视频素材"),
            Segment(seg_id="seg_compare", order=2, purpose="setup", text="Anthropic 的增长叙事需要放回真实来源里看"),
        ],
        outro="",
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                shot_id="shot_real",
                segment_id="seg_source",
                order=1,
                duration=4,
                visual_engine="broll",
                visual_prompt='{"kind":"semantic_clip","local_path":"/tmp/source.mp4","title":"真实视频"}',
            ),
            Shot(
                shot_id="shot_compare",
                segment_id="seg_compare",
                order=2,
                duration=4,
                visual_engine="html_anim",
                visual_prompt=director_module.dump_visual_spec(
                    "compare_card",
                    kicker="信息补充",
                    title="Anthropic / 信息补充",
                    items=["Anthropic", "信息补充"],
                ),
            ),
        ],
    )

    report = _replace_weak_html_anim_cards(storyboard, script)

    assert report["weak_html_anim_cards_replaced"] == 1
    assert storyboard.shots[1].visual_engine == "broll"
    assert "source.mp4" in storyboard.shots[1].visual_prompt


def test_transition_card_is_not_protected_by_segment_metrics():
    script = Script(
        topic_id="topic_1",
        title="AI daily news",
        hook="",
        segments=[
            Segment(seg_id="seg_metric", order=1, purpose="data", text="当然，10x/year也别直接脑补成长期利润"),
        ],
        outro="",
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                shot_id="shot_bridge",
                segment_id="seg_metric",
                order=1,
                duration=4,
                visual_engine="html_anim",
                visual_prompt=director_module.dump_visual_spec(
                    "transition_card",
                    kicker="信息补充",
                    title="但真正",
                    body="但真正",
                    items=[],
                ),
            ),
        ],
    )

    report = _replace_weak_html_anim_cards(storyboard, script)

    assert report["weak_html_anim_cards_downgraded"] == 1
    assert storyboard.shots[0].visual_engine == "blank"
    assert "信息补充" not in storyboard.shots[0].visual_prompt


def test_short_keyword_transition_card_without_source_is_replaced():
    script = Script(
        topic_id="topic_1",
        title="AI daily news",
        hook="",
        segments=[
            Segment(seg_id="seg_source", order=1, purpose="evidence", text="当天的真实视频素材"),
            Segment(seg_id="seg_bridge", order=2, purpose="setup", text="接下来讲 Claude 背后的需求变化"),
        ],
        outro="",
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                shot_id="shot_real",
                segment_id="seg_source",
                order=1,
                duration=4,
                visual_engine="screenshot",
                visual_prompt='{"kind":"web_screenshot","local_path":"/tmp/source.png","title":"真实来源"}',
            ),
            Shot(
                shot_id="shot_bad",
                segment_id="seg_bridge",
                order=2,
                duration=4,
                visual_engine="html_anim",
                visual_prompt=director_module.dump_visual_spec(
                    "transition_card",
                    kicker="信息补充",
                    title="表面看，那天是",
                    body="",
                    items=["Claude", "真实来源"],
                ),
            ),
        ],
    )

    report = _replace_weak_html_anim_cards(storyboard, script)

    assert report["weak_html_anim_cards_replaced"] == 1
    assert storyboard.shots[1].visual_engine == "screenshot"
    assert "source.png" in storyboard.shots[1].visual_prompt


def test_short_repeated_animation_body_is_trimmed():
    script = Script(
        topic_id="topic_1",
        title="AI daily news",
        hook="",
        segments=[
            Segment(seg_id="seg_echo", order=1, purpose="setup", text="表面看，那天是一堆 AI 新闻同时刷屏"),
        ],
        outro="",
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                shot_id="shot_echo",
                segment_id="seg_echo",
                order=1,
                duration=4,
                visual_engine="html_anim",
                visual_prompt=director_module.dump_visual_spec(
                    "transition_card",
                    kicker="信息补充",
                    title="表面看，那天是",
                    body="表面看，那天是",
                    items=["谁在形成确定需求"],
                ),
            )
        ],
    )

    report = _trim_redundant_animation_body(storyboard, script)
    spec = parse_visual_spec(storyboard.shots[0].visual_prompt)

    assert report["redundant_animation_bodies_trimmed"] == 1
    assert spec
    assert spec.body == ""
    assert spec.title == "表面看，那天是"


def test_public_text_sanitize_preserves_factual_broll_local_path():
    script = Script(
        topic_id="topic_1",
        title="AI daily news",
        hook="",
        segments=[
            Segment(seg_id="seg_1", order=1, purpose="evidence", text="看这段 Anthropic 视频"),
        ],
        outro="",
    )
    prompt = (
        '{"kind":"semantic_clip","local_path":"data/runs/demo/materials/videos/source.mp4",'
        '"source_url":"https://example.com/source","title":"Anthropic source",'
        '"purpose":"material_contract evidence","start_seconds":12,"end_seconds":16}'
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                shot_id="shot_video",
                segment_id="seg_1",
                order=1,
                duration=4,
                visual_engine="broll",
                visual_prompt=prompt,
                caption_overlay="material_id=mat_1",
            )
        ],
    )

    report = _sanitize_storyboard_public_text(storyboard, script)

    assert report["public_captions_cleared"] == 1
    assert "local_path" in storyboard.shots[0].visual_prompt
    assert "source.mp4" in storyboard.shots[0].visual_prompt
    assert storyboard.shots[0].caption_overlay == ""


def test_comfyui_concept_fill_is_opt_in_and_skips_evidence():
    script = Script(
        topic_id="topic_1",
        title="AI daily news",
        hook="今天 AI 圈有三件事值得看",
        outro="关注我，明天继续拆。",
        segments=[
            Segment(seg_id="seg_hook", order=1, purpose="hook", text="开头别用生成图"),
            Segment(seg_id="seg_setup", order=2, purpose="setup", text="这段要真实来源"),
            Segment(seg_id="seg_take", order=3, purpose="takeaway", text="这里可以做观点补画面"),
        ],
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(shot_id="shot_hook", segment_id="seg_hook", order=1, duration=2, visual_engine="image_motion"),
            Shot(shot_id="shot_setup", segment_id="seg_setup", order=2, duration=3, visual_engine="image_motion"),
            Shot(shot_id="shot_take", segment_id="seg_take", order=3, duration=3, visual_engine="image_motion"),
        ],
    )

    assert _apply_comfyui_concept_fill(storyboard, script, {})["comfyui_concept_slots"] == 0
    assert [shot.visual_engine for shot in storyboard.shots] == ["image_motion", "image_motion", "image_motion"]

    result = _apply_comfyui_concept_fill(
        storyboard,
        script,
        {
            "visual_generation": {
                "comfyui": {
                    "enabled": True,
                    "use_for_missing_material": True,
                    "max_shots_per_video": 1,
                }
            }
        },
    )

    assert result["comfyui_concept_slots"] == 1
    assert [shot.visual_engine for shot in storyboard.shots] == ["image_motion", "image_motion", "comfy_image"]
    assert "not a screenshot" in storyboard.shots[2].visual_prompt


def test_ai_gen_policy_converts_only_allowed_concept_slots():
    script = Script(
        topic_id="topic_1",
        title="AI daily news",
        hook="今天看三个信号。",
        outro="明天继续。",
        segments=[
            Segment(seg_id="seg_hook", order=1, purpose="hook", text="今天先看一个反常识信号"),
            Segment(seg_id="seg_evidence", order=2, purpose="evidence", text="这条来源截图能证明时间线"),
            Segment(seg_id="seg_opinion", order=3, purpose="opinion", text="我的判断是这会改变团队分工"),
        ],
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(shot_id="shot_hook", segment_id="seg_hook", order=1, duration=4, visual_engine="image_motion"),
            Shot(shot_id="shot_evidence", segment_id="seg_evidence", order=2, duration=4, visual_engine="image_motion"),
            Shot(shot_id="shot_opinion", segment_id="seg_opinion", order=3, duration=4, visual_engine="blank"),
        ],
    )

    result = _apply_ai_generated_video_policy(
        storyboard,
        script,
        {
            "director": {
                "ai_gen_policy": {
                    "enabled": True,
                    "provider": "seedance",
                    "max_shots_per_video": 2,
                    "purposes": ["hook", "opinion"],
                    "protected_purposes": ["evidence"],
                    "replace_engines": ["image_motion", "blank"],
                }
            }
        },
    )

    assert result["ai_gen_policy_converted"] == 2
    assert [shot.visual_engine for shot in storyboard.shots] == ["ai_gen", "image_motion", "ai_gen"]
    assert all("no readable text" in shot.visual_prompt for shot in storyboard.shots if shot.visual_engine == "ai_gen")


def test_safe_material_targets_filter_failed_urls_and_prefer_ready_local(tmp_path):
    local_shot = tmp_path / "source.png"
    local_shot.write_bytes(b"png")
    pack = MaterialPack(
        topic_id="topic_1",
        assets=[
            MaterialAsset(
                kind="web_screenshot",
                provider="playwright",
                source_url="https://deepmind.google/discover/blog/demo",
                title="Ready source",
                purpose="可用截图",
                local_path=str(local_shot),
                status="ready",
            ),
            MaterialAsset(
                kind="web_screenshot",
                provider="playwright",
                source_url="https://openai.com/news/blocked",
                title="Blocked source",
                purpose="失败截图",
                status="failed",
            ),
        ],
    )

    targets = _safe_material_screenshot_targets(
        [
            {"url": "https://openai.com/news/different-blocked-page", "purpose": "不应进入主线"},
            {"url": "https://example.com/news", "purpose": "普通来源"},
        ],
        pack,
    )

    urls = [row["url"] for row in targets]
    assert "https://deepmind.google/discover/blog/demo" in urls
    assert "https://example.com/news" in urls
    assert "https://openai.com/news/different-blocked-page" not in urls
    assert targets[0]["local_path"] == str(local_shot)


def test_inject_material_pack_assets_routes_local_video_and_removes_failed_source(tmp_path):
    local_video = tmp_path / "clip.webm"
    local_video.write_bytes(b"video")
    local_shot = tmp_path / "source.png"
    local_shot.write_bytes(b"png")
    script = _script()
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(shot_id="shot_hook", segment_id="seg_hook", order=1, duration=2, visual_engine="freeze_frame"),
            Shot(
                shot_id="shot_bad_source",
                segment_id="seg_setup",
                order=2,
                duration=4,
                visual_engine="screenshot",
                visual_prompt="https://openai.com/news/different-blocked-page blocked source",
            ),
            Shot(
                shot_id="shot_generic",
                segment_id="seg_reveal",
                order=3,
                duration=5,
                visual_engine="image_motion",
                visual_prompt="AI product demo scene",
            ),
            Shot(
                shot_id="shot_data",
                segment_id="seg_data",
                order=4,
                duration=4,
                visual_engine="animation",
                visual_prompt="{}",
            ),
        ],
    )
    pack = MaterialPack(
        topic_id="topic_1",
        assets=[
            MaterialAsset(
                kind="web_screenshot",
                provider="playwright",
                source_url="https://deepmind.google/discover/blog/demo",
                title="Ready source",
                purpose="可用截图",
                local_path=str(local_shot),
                status="ready",
            ),
            MaterialAsset(
                kind="web_screenshot",
                provider="playwright",
                source_url="https://openai.com/news/blocked",
                title="Blocked source",
                purpose="失败截图",
                status="failed",
            ),
            MaterialAsset(
                kind="semantic_clip",
                provider="wikimedia:indexed:semantic",
                source_url="https://upload.wikimedia.org/example.webm",
                title="Open video",
                purpose="reveal: AI product demo scene",
                local_path=str(local_video),
                status="ready",
                metadata={"segment_id": "seg_reveal", "clip_key": "open:2:7", "start_seconds": 2.0, "end_seconds": 7.0},
            ),
        ],
    )

    result = _inject_material_pack_assets(storyboard, script, pack)

    prompts = "\n".join(shot.visual_prompt or "" for shot in storyboard.shots)
    assert "https://openai.com/news/different-blocked-page" not in prompts
    assert result["filtered_failed_urls"] == 1
    assert result["local_videos"] == 1
    assert any(shot.visual_engine == "broll" and str(local_video) in shot.visual_prompt for shot in storyboard.shots)
    bad_source = next(shot for shot in storyboard.shots if shot.shot_id == "shot_bad_source")
    assert bad_source.visual_engine == "blank"
    assert "https://openai.com/news/different-blocked-page" not in bad_source.visual_prompt


def test_representative_opening_replaces_hook_card_with_ready_source(tmp_path):
    local_shot = tmp_path / "source.png"
    local_shot.write_bytes(b"png")
    script = _script()
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(shot_id="shot_setup", segment_id="seg_setup", order=1, duration=4, visual_engine="image_motion"),
            Shot(shot_id="shot_hook", segment_id="seg_hook", order=2, duration=2, visual_engine="freeze_frame"),
        ],
    )
    pack = MaterialPack(
        topic_id="topic_1",
        assets=[
            MaterialAsset(
                kind="web_screenshot",
                provider="playwright",
                source_url="https://arxiv.org/abs/2605.06667",
                title="ActCam paper",
                purpose="当天代表性论文来源",
                local_path=str(local_shot),
                status="ready",
            )
        ],
    )

    result = _apply_representative_opening(storyboard, script, pack)

    assert result["representative_opening"] is True
    assert result["opening_kind"] == "web_screenshot"
    hook = next(shot for shot in storyboard.shots if shot.segment_id == "seg_hook")
    assert hook.visual_engine == "screenshot"
    assert str(local_shot) in hook.visual_prompt
    assert hook.order == 0
    assert hook.caption_overlay == ""


def test_representative_opening_prefers_video_query_for_hook():
    script = _script()
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(shot_id="shot_setup", segment_id="seg_setup", order=1, duration=4, visual_engine="image_motion"),
            Shot(shot_id="shot_hook", segment_id="seg_hook", order=2, duration=2, visual_engine="freeze_frame"),
        ],
    )
    pack = MaterialPack(
        topic_id="topic_1",
        assets=[
            MaterialAsset(
                kind="video_query",
                provider="yt-dlp:precheck",
                title="AI product demo video",
                purpose="开头代表性视频素材",
                status="ready",
                metadata={
                    "query": "AI product demo May 2026",
                    "candidates": [
                        {
                            "title": "AI product demo",
                            "url": "https://www.youtube.com/watch?v=abc123",
                            "channel": "Demo",
                        }
                    ],
                },
            )
        ],
    )

    result = _apply_representative_opening(storyboard, script, pack)

    assert result["representative_opening"] is True
    assert result["opening_kind"] == "video_query"
    hook = next(shot for shot in storyboard.shots if shot.segment_id == "seg_hook")
    assert hook.visual_engine == "clip_search"
    assert '"kind":"video_query"' in hook.visual_prompt
    assert "https://www.youtube.com/watch?v=abc123" in hook.visual_prompt
    assert hook.order == 0
    assert hook.duration >= 3.0
    assert hook.caption_overlay == ""


def test_representative_opening_prefers_ready_screenshot_over_video_query(tmp_path):
    local_shot = tmp_path / "source.png"
    local_shot.write_bytes(b"png")
    script = _script()
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(shot_id="shot_setup", segment_id="seg_setup", order=1, duration=4, visual_engine="image_motion"),
            Shot(shot_id="shot_hook", segment_id="seg_hook", order=2, duration=2, visual_engine="freeze_frame"),
        ],
    )
    pack = MaterialPack(
        topic_id="topic_1",
        assets=[
            MaterialAsset(
                kind="video_query",
                provider="yt-dlp:precheck",
                title="AI product demo video",
                purpose="未落地的视频候选",
                status="ready",
                metadata={
                    "query": "AI product demo May 2026",
                    "candidates": [{"title": "AI product demo", "url": "https://www.youtube.com/watch?v=abc123"}],
                },
            ),
            MaterialAsset(
                kind="web_screenshot",
                provider="playwright",
                source_url="https://news.ycombinator.com/item?id=48077126",
                title="Meta AI employee morale discussion",
                purpose="当天真实来源截图",
                local_path=str(local_shot),
                status="ready",
            ),
        ],
    )

    result = _apply_representative_opening(storyboard, script, pack)

    assert result["representative_opening"] is True
    assert result["opening_kind"] == "web_screenshot"
    hook = next(shot for shot in storyboard.shots if shot.segment_id == "seg_hook")
    assert hook.visual_engine == "screenshot"
    assert str(local_shot) in hook.visual_prompt


def test_video_query_opening_survives_failed_url_filter():
    script = _script()
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                shot_id="shot_hook",
                segment_id="seg_hook",
                order=1,
                duration=3,
                visual_engine="image_motion",
                visual_prompt="opening",
            ),
            Shot(
                shot_id="shot_setup",
                segment_id="seg_setup",
                order=2,
                duration=4,
                visual_engine="image_motion",
                visual_prompt="setup",
            ),
        ],
    )
    pack = MaterialPack(
        topic_id="topic_1",
        assets=[
            MaterialAsset(
                kind="video_query",
                provider="yt-dlp:precheck",
                title="AI product demo video",
                purpose="开头代表性视频素材",
                status="ready",
                metadata={
                    "query": "AI product demo May 2026",
                    "candidates": [
                        {
                            "title": "AI product demo",
                            "url": "https://www.youtube.com/watch?v=abc123",
                            "channel": "Demo",
                        }
                    ],
                },
            ),
            MaterialAsset(
                kind="web_screenshot",
                provider="playwright",
                source_url="https://www.youtube.com/watch?v=abc123",
                title="Failed candidate host",
                purpose="模拟失败来源过滤器",
                status="failed",
            ),
        ],
    )

    _apply_representative_opening(storyboard, script, pack)
    result = _inject_material_pack_assets(storyboard, script, pack)

    hook = next(shot for shot in storyboard.shots if shot.segment_id == "seg_hook")
    assert result["filtered_failed_urls"] == 0
    assert hook.visual_engine == "clip_search"
    assert '"kind":"video_query"' in hook.visual_prompt
    assert "https://www.youtube.com/watch?v=abc123" in hook.visual_prompt


def test_video_query_injection_does_not_duplicate_opening_query():
    script = _script()
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                shot_id="shot_hook",
                segment_id="seg_hook",
                order=1,
                duration=3,
                visual_engine="image_motion",
                visual_prompt="opening",
            ),
            Shot(
                shot_id="shot_setup",
                segment_id="seg_setup",
                order=2,
                duration=4,
                visual_engine="image_motion",
                visual_prompt="setup",
            ),
        ],
    )
    pack = MaterialPack(
        topic_id="topic_1",
        assets=[
            MaterialAsset(
                kind="video_query",
                provider="yt-dlp:precheck",
                title="Opening video",
                status="ready",
                metadata={
                    "query": "opening query",
                    "candidates": [{"url": "https://www.youtube.com/watch?v=opening"}],
                },
            ),
            MaterialAsset(
                kind="video_query",
                provider="yt-dlp:precheck",
                title="Second video",
                status="ready",
                metadata={
                    "query": "second query",
                    "candidates": [{"url": "https://www.youtube.com/watch?v=second"}],
                },
            ),
        ],
    )

    _apply_representative_opening(storyboard, script, pack)
    _inject_material_pack_assets(storyboard, script, pack)

    prompts = [shot.visual_prompt or "" for shot in storyboard.shots if shot.visual_engine == "clip_search"]
    assert sum("opening query" in prompt for prompt in prompts) == 1
    assert any("second query" in prompt for prompt in prompts)


def test_inject_material_pack_assets_prefers_segment_matched_semantic_clip(tmp_path):
    local_video = tmp_path / "clip.webm"
    local_video.write_bytes(b"video")
    script = _script()
    setup_seg = next(seg for seg in script.segments if seg.purpose == "setup")
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                shot_id="shot_setup",
                segment_id=setup_seg.seg_id,
                order=1,
                duration=4,
                visual_engine="image_motion",
                visual_prompt="coding assistant workflow",
            ),
            Shot(
                shot_id="shot_reveal",
                segment_id="seg_reveal",
                order=2,
                duration=4,
                visual_engine="image_motion",
                visual_prompt="AI product demo scene",
            ),
        ],
    )
    pack = MaterialPack(
        topic_id="topic_1",
        assets=[
            MaterialAsset(
                kind="semantic_clip",
                provider="wikimedia:indexed:semantic",
                source_url="https://upload.wikimedia.org/example.webm",
                title="Matched clip",
                purpose="setup: coding assistant workflow",
                local_path=str(local_video),
                status="ready",
                metadata={
                    "segment_id": setup_seg.seg_id,
                    "start_seconds": 12.0,
                    "end_seconds": 17.0,
                    "match_score": 0.72,
                },
            )
        ],
    )

    result = _inject_material_pack_assets(storyboard, script, pack)

    assert result["semantic_clips"] == 1
    assert storyboard.shots[0].visual_engine == "broll"
    assert '"kind": "semantic_clip"' in storyboard.shots[0].visual_prompt
    assert '"start_seconds": 12.0' in storyboard.shots[0].visual_prompt


def test_inject_material_pack_assets_routes_video_query_to_clip_search():
    script = _script()
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                shot_id="shot_hook",
                segment_id="seg_hook",
                order=1,
                duration=3,
                visual_engine="image_motion",
                visual_prompt="AI daily news opening",
            ),
            Shot(
                shot_id="shot_setup",
                segment_id="seg_setup",
                order=2,
                duration=4,
                visual_engine="image_motion",
                visual_prompt="AI product demo scene",
            ),
        ],
    )
    pack = MaterialPack(
        topic_id="topic_1",
        assets=[
            MaterialAsset(
                kind="video_query",
                provider="yt-dlp:precheck",
                title="AI product demo video",
                purpose="真实视频候选",
                status="ready",
                metadata={
                    "query": "AI product demo May 2026",
                    "candidates": [
                        {
                            "title": "AI product demo",
                            "url": "https://www.youtube.com/watch?v=abc123",
                            "channel": "Demo",
                        }
                    ],
                },
            )
        ],
    )

    result = _inject_material_pack_assets(storyboard, script, pack)

    assert result["clip_search_from_video_query"] >= 1
    assert any(shot.visual_engine == "clip_search" for shot in storyboard.shots)
    prompts = "\n".join(shot.visual_prompt or "" for shot in storyboard.shots)
    assert '"kind":"video_query"' in prompts
    assert "https://www.youtube.com/watch?v=abc123" in prompts


def test_video_query_injection_picks_segment_relevant_query_not_first():
    script = Script(
        topic_id="topic_1",
        title="0507 AI news",
        hook="排行榜不一定可信。",
        outro="下条继续",
        segments=[
            Segment(
                seg_id="seg_paper",
                order=1,
                purpose="setup",
                text="这篇论文分析了89000次对比、116种语言、52个模型。",
                visual_style="clip_search",
                visual_hint="LLM leaderboard misleading analysis paper page",
            )
        ],
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                shot_id="shot_paper",
                segment_id="seg_paper",
                order=1,
                duration=4,
                visual_engine="image_motion",
                visual_prompt="paper evidence",
            )
        ],
    )
    pack = MaterialPack(
        topic_id="topic_1",
        assets=[
            MaterialAsset(
                kind="video_query",
                provider="yt-dlp:precheck",
                title="ActCam video generation paper",
                purpose="ActCam camera motion control",
                status="ready",
                metadata={"query": "ActCam zero-shot camera motion control video generation"},
            ),
            MaterialAsset(
                kind="video_query",
                provider="yt-dlp:precheck",
                title="LLM leaderboard misleading analysis",
                purpose="Why Global LLM Leaderboards Are Misleading paper",
                status="candidate",
                metadata={
                    "query": "LLM leaderboard misleading analysis 89000 comparisons 116 languages",
                    "candidates": [{"url": "https://www.youtube.com/watch?v=leaderboard"}],
                },
            ),
        ],
    )

    result = _inject_material_pack_assets(storyboard, script, pack)

    assert result["clip_search_from_video_query"] == 1
    assert storyboard.shots[0].visual_engine == "clip_search"
    assert "LLM leaderboard" in storyboard.shots[0].visual_prompt
    assert "ActCam" not in storyboard.shots[0].visual_prompt


def test_no_ready_video_mode_can_route_more_video_queries_through_html_bridges():
    segments = [
        Segment(
            seg_id=f"seg_{idx}",
            order=idx,
            purpose="setup",
            text=f"第 {idx} 个 AI 产品现场线索需要真实画面。",
            visual_hint=f"AI product demo {idx}",
        )
        for idx in range(1, 7)
    ]
    script = Script(
        topic_id="topic_1",
        title="AI daily news",
        hook="今天看真实现场。",
        outro="明天继续。",
        segments=segments,
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                shot_id=f"shot_{idx}",
                segment_id=f"seg_{idx}",
                order=idx,
                duration=3,
                visual_engine="html_anim",
                visual_prompt=director_module.dump_visual_spec(
                    "transition_card",
                    kicker="关键背景",
                    title=f"第 {idx} 个线索",
                    items=["来源", "变化", "影响"],
                ),
            )
            for idx in range(1, 7)
        ],
    )
    pack = MaterialPack(
        topic_id="topic_1",
        assets=[
            MaterialAsset(
                kind="video_query",
                provider="yt-dlp:precheck",
                title=f"AI product demo {idx}",
                purpose="公开视频候选",
                status="candidate",
                metadata={
                    "query": f"AI product demo {idx}",
                    "candidates": [{"url": f"https://www.youtube.com/watch?v=demo{idx}"}],
                },
            )
            for idx in range(1, 7)
        ],
    )

    result = _inject_material_pack_assets(
        storyboard,
        script,
        pack,
        max_video_query_shots_without_ready_videos=6,
    )

    assert result["clip_search_from_video_query"] == 6
    assert sum(1 for shot in storyboard.shots if shot.visual_engine == "clip_search") == 6


def test_inject_material_pack_assets_uses_ready_open_video_without_semantic_match(tmp_path):
    local_video = tmp_path / "open_video.webm"
    local_video.write_bytes(b"video")
    script = _script()
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                shot_id="shot_setup",
                segment_id="seg_setup",
                order=1,
                duration=4,
                visual_engine="image_motion",
                visual_prompt="AI coding assistant workflow",
            ),
            Shot(
                shot_id="shot_reveal",
                segment_id="seg_reveal",
                order=2,
                duration=4,
                visual_engine="screenshot",
                visual_prompt="https://example.com/source",
            ),
        ],
    )
    pack = MaterialPack(
        topic_id="topic_1",
        assets=[
            MaterialAsset(
                kind="open_video",
                provider="wikimedia",
                source_url="https://upload.wikimedia.org/example.webm",
                title="Open AI assistant video",
                purpose="AI coding assistant workflow",
                local_path=str(local_video),
                status="ready",
            )
        ],
    )

    result = _inject_material_pack_assets(storyboard, script, pack)

    assert result["local_videos"] == 1
    assert storyboard.shots[0].visual_engine == "broll"
    assert '"kind": "open_video"' in storyboard.shots[0].visual_prompt
    assert str(local_video) in storyboard.shots[0].visual_prompt


def test_inject_material_pack_assets_rejects_unrelated_generic_video_for_named_segment(tmp_path):
    local_video = tmp_path / "cline.webm"
    local_video.write_bytes(b"video")
    script = Script(
        topic_id="topic_1",
        title="AI papers",
        hook="视频模型变了",
        outro="关注我",
        segments=[
            Segment(seg_id="seg_setup", order=1, purpose="setup", text="ActCam 和 UniPool 正在改变视频生成和 MoE 路由。")
        ],
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                shot_id="shot_setup",
                segment_id="seg_setup",
                order=1,
                duration=4,
                visual_engine="image_motion",
                visual_prompt="ActCam paper diagram and UniPool architecture",
            )
        ],
    )
    pack = MaterialPack(
        topic_id="topic_1",
        assets=[
            MaterialAsset(
                kind="open_video",
                provider="wikimedia",
                source_url="https://upload.wikimedia.org/cline.webm",
                title="Cline coding assistant workflow",
                purpose="VS Code OpenRouter tutorial",
                local_path=str(local_video),
                status="ready",
            )
        ],
    )

    result = _inject_material_pack_assets(storyboard, script, pack)

    assert result["local_videos"] == 0
    assert storyboard.shots[0].visual_engine == "blank"
    assert "资料缺口" not in storyboard.shots[0].visual_prompt
    assert "二次补抓" not in storyboard.shots[0].visual_prompt
    assert "导演重排" not in storyboard.shots[0].visual_prompt
    assert "Cline coding assistant" not in (storyboard.shots[0].visual_prompt or "")


def test_material_usage_settings_support_unrestricted_mode():
    mode, reuse = _material_usage_settings(
        {"director": {"material_usage": {"mode": "unrestricted", "max_parent_reuse": 99}}}
    )

    assert mode == "unrestricted"
    assert reuse == 99


def test_unrestricted_material_injection_uses_more_distinct_clips(tmp_path):
    local_video = tmp_path / "clip.webm"
    local_video.write_bytes(b"video")
    script = _script()
    shots = [
        Shot(
            shot_id=f"shot_{idx}",
            segment_id="seg_setup" if idx % 2 else "seg_reveal",
            order=idx,
            duration=3,
            visual_engine="image_motion",
            visual_prompt=f"AI workflow shot {idx}",
        )
        for idx in range(1, 7)
    ]
    storyboard = Storyboard(script_id=script.script_id, shots=shots)
    assets = [
        MaterialAsset(
            kind="video_clip",
            provider="wikimedia:indexed",
            source_url="https://upload.wikimedia.org/example.webm",
            title=f"Clip {idx}",
            purpose="AI workflow",
            local_path=str(local_video),
            status="ready",
            metadata={
                "parent_asset_id": "parent_video",
                "clip_key": f"video:{idx * 5:.2f}:{idx * 5 + 5:.2f}",
                "start_seconds": float(idx * 5),
                "end_seconds": float(idx * 5 + 5),
            },
        )
        for idx in range(6)
    ]
    pack = MaterialPack(topic_id="topic_1", assets=assets)

    result = _inject_material_pack_assets(
        storyboard,
        script,
        pack,
        material_mode="unrestricted",
        max_parent_reuse=99,
    )

    assert result["local_videos"] >= 4
    assert sum(1 for shot in storyboard.shots if shot.visual_engine == "broll") >= 4


def test_inject_material_pack_assets_replaces_story_image_motion_with_ready_screenshot(tmp_path):
    image = tmp_path / "source.png"
    image.write_bytes(b"not really an image but exists")
    script = _script()
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                shot_id="shot_setup",
                segment_id="seg_setup",
                order=1,
                duration=3,
                visual_engine="image_motion",
                visual_prompt="AI generated placeholder",
            )
        ],
    )
    pack = MaterialPack(
        topic_id="topic_1",
        assets=[
            MaterialAsset(
                kind="web_screenshot",
                provider="playwright",
                source_url="https://example.com/source",
                title="Source page",
                purpose="原始来源截图",
                local_path=str(image),
                status="ready",
            )
        ],
    )

    result = _inject_material_pack_assets(storyboard, script, pack)

    assert result["image_motion_replaced_with_material"] == 1
    assert storyboard.shots[0].visual_engine == "screenshot"
    assert '"kind": "web_screenshot"' in storyboard.shots[0].visual_prompt


def test_inject_material_pack_assets_demotes_uncovered_image_motion_to_local_animation():
    script = Script(
        topic_id="topic_1",
        title="AI daily news",
        hook="今天 AI 圈有三件事值得看",
        outro="关注我，明天继续拆。",
        segments=[
            Segment(seg_id="seg_hook", order=1, purpose="hook", text="今天 AI 圈有三件事值得看"),
            Segment(seg_id="seg_outro", order=2, purpose="outro", text="下条继续拆这个问题。"),
        ],
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(shot_id="shot_hook", segment_id="seg_hook", order=1, duration=2, visual_engine="image_motion"),
            Shot(shot_id="shot_outro", segment_id="seg_outro", order=2, duration=3, visual_engine="image_motion"),
        ],
    )
    pack = MaterialPack(topic_id="topic_1", assets=[])

    result = _inject_material_pack_assets(storyboard, script, pack)

    assert storyboard.shots[0].visual_engine == "image_motion"
    assert storyboard.shots[1].visual_engine == "blank"
    assert result["image_motion_demoted_to_card"] == 1
    assert result["remaining_image_motion"] == 1
    assert storyboard.shots[1].visual_prompt == "material_gap_hidden_no_real_source"


def test_inject_material_pack_assets_uses_relevant_screenshot_for_paper_segment(tmp_path):
    actcam = tmp_path / "actcam.png"
    leaderboard = tmp_path / "leaderboard.png"
    actcam.write_bytes(b"png")
    leaderboard.write_bytes(b"png")
    script = Script(
        topic_id="topic_1",
        title="0507 AI news",
        hook="排行榜不一定可信。",
        outro="下条继续",
        segments=[
            Segment(
                seg_id="seg_paper",
                order=1,
                purpose="setup",
                text="这篇论文分析了89000次对比、116种语言、52个模型。",
                visual_style="screenshot",
                visual_hint="LLM leaderboard misleading analysis paper page",
            )
        ],
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                shot_id="shot_paper",
                segment_id="seg_paper",
                order=1,
                duration=4,
                visual_engine="image_motion",
                visual_prompt="paper evidence",
            )
        ],
    )
    pack = MaterialPack(
        topic_id="topic_1",
        assets=[
            MaterialAsset(
                kind="web_screenshot",
                provider="playwright",
                source_url="https://arxiv.org/abs/2605.06667",
                title="ActCam Zero-Shot Joint Camera and Motion Control",
                purpose="ActCam 论文页面",
                local_path=str(actcam),
                status="ready",
            ),
            MaterialAsset(
                kind="web_screenshot",
                provider="playwright",
                source_url="https://arxiv.org/abs/2605.06656",
                title="Why Global LLM Leaderboards Are Misleading",
                purpose="LLM 排行榜误导性论文页面，89000 次对比，116 种语言，52 个模型",
                local_path=str(leaderboard),
                status="ready",
            ),
        ],
    )

    result = _inject_material_pack_assets(storyboard, script, pack)

    assert result["image_motion_replaced_with_material"] == 1
    assert storyboard.shots[0].visual_engine == "screenshot"
    assert str(leaderboard) in storyboard.shots[0].visual_prompt
    assert str(actcam) not in storyboard.shots[0].visual_prompt


def test_inject_material_pack_assets_replaces_generic_clip_search_with_source_screenshot(tmp_path):
    image = tmp_path / "leaderboard.png"
    image.write_bytes(b"png")
    script = Script(
        topic_id="topic_1",
        title="0507 AI news",
        hook="排行榜不一定可信。",
        outro="下条继续",
        segments=[
            Segment(
                seg_id="seg_paper",
                order=1,
                purpose="setup",
                text="这篇论文分析了89000次对比、116种语言、52个模型。",
                visual_style="clip_search",
                visual_hint="LLM leaderboard misleading analysis paper page",
            )
        ],
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                shot_id="shot_paper",
                segment_id="seg_paper",
                order=1,
                duration=4,
                visual_engine="clip_search",
                visual_prompt="AI news documentary context, product interface and newsroom workflow",
            )
        ],
    )
    pack = MaterialPack(
        topic_id="topic_1",
        assets=[
            MaterialAsset(
                kind="web_screenshot",
                provider="playwright",
                source_url="https://arxiv.org/abs/2605.06656",
                title="Why Global LLM Leaderboards Are Misleading",
                purpose="LLM 排行榜误导性论文页面，89000 次对比，116 种语言，52 个模型",
                local_path=str(image),
                status="ready",
            )
        ],
    )

    result = _inject_material_pack_assets(storyboard, script, pack)

    assert result["generic_clip_search_replaced_with_source"] == 1
    assert storyboard.shots[0].visual_engine == "screenshot"
    assert str(image) in storyboard.shots[0].visual_prompt


def test_inject_material_pack_assets_replaces_mismatched_video_query_with_source(tmp_path):
    image = tmp_path / "leaderboard.png"
    image.write_bytes(b"png")
    script = Script(
        topic_id="topic_1",
        title="0507 AI news",
        hook="排行榜不一定可信。",
        outro="下条继续",
        segments=[
            Segment(
                seg_id="seg_paper",
                order=1,
                purpose="setup",
                text="这篇论文分析了89000次对比、116种语言、52个模型。",
                visual_style="clip_search",
                visual_hint="LLM leaderboard misleading analysis paper page",
            )
        ],
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                shot_id="shot_paper",
                segment_id="seg_paper",
                order=1,
                duration=4,
                visual_engine="clip_search",
                visual_prompt='{"kind":"video_query","query":"ActCam video generation demo","title":"ActCam video generation demo"}',
            )
        ],
    )
    pack = MaterialPack(
        topic_id="topic_1",
        assets=[
            MaterialAsset(
                kind="web_screenshot",
                provider="playwright",
                source_url="https://arxiv.org/abs/2605.06656",
                title="Why Global LLM Leaderboards Are Misleading",
                purpose="LLM 排行榜误导性论文页面，89000 次对比，116 种语言，52 个模型",
                local_path=str(image),
                status="ready",
            )
        ],
    )

    result = _inject_material_pack_assets(storyboard, script, pack)

    assert result["video_queries_replaced_with_source"] == 1
    assert storyboard.shots[0].visual_engine == "screenshot"
    assert str(image) in storyboard.shots[0].visual_prompt
    assert "ActCam" not in storyboard.shots[0].visual_prompt


def test_inject_material_pack_assets_prefers_source_screenshot_over_video_query_for_paper(tmp_path):
    image = tmp_path / "leaderboard.png"
    image.write_bytes(b"png")
    script = Script(
        topic_id="topic_1",
        title="0507 AI news",
        hook="排行榜不一定可信。",
        outro="下条继续",
        segments=[
            Segment(
                seg_id="seg_paper",
                order=1,
                purpose="setup",
                text="这篇论文分析了89000次对比、116种语言、52个模型。",
                visual_style="image_motion",
                visual_hint="LLM leaderboard misleading analysis paper page",
            )
        ],
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                shot_id="shot_paper",
                segment_id="seg_paper",
                order=1,
                duration=4,
                visual_engine="image_motion",
                visual_prompt="paper evidence",
            )
        ],
    )
    pack = MaterialPack(
        topic_id="topic_1",
        assets=[
            MaterialAsset(
                kind="web_screenshot",
                provider="playwright",
                source_url="https://arxiv.org/abs/2605.06656",
                title="Why Global LLM Leaderboards Are Misleading",
                purpose="LLM 排行榜误导性论文页面，89000 次对比，116 种语言，52 个模型",
                local_path=str(image),
                status="ready",
            ),
            MaterialAsset(
                kind="video_query",
                provider="yt-dlp:precheck",
                title="LLM leaderboard misleading analysis",
                purpose="排行榜误导性讨论",
                status="candidate",
                metadata={"query": "LLM leaderboard misleading analysis"},
            ),
        ],
    )

    result = _inject_material_pack_assets(storyboard, script, pack)

    assert result["hard_source_screenshots_applied"] == 1
    assert result["clip_search_from_video_query"] == 0
    assert storyboard.shots[0].visual_engine == "screenshot"
    assert str(image) in storyboard.shots[0].visual_prompt


def test_inject_material_pack_assets_dedupes_duplicate_semantic_clip_keys(tmp_path):
    local_video = tmp_path / "clip.webm"
    local_video.write_bytes(b"video")
    script = _script()
    shots = [
        Shot(
            shot_id=f"shot_{idx}",
            segment_id="seg_setup" if idx % 2 else "seg_reveal",
            order=idx,
            duration=4,
            visual_engine="screenshot",
            visual_prompt=f"https://example.com/source-{idx}",
        )
        for idx in range(1, 9)
    ]
    storyboard = Storyboard(script_id=script.script_id, shots=shots)
    duplicate_meta = {
        "clip_key": "video:12.00:17.00",
        "start_seconds": 12.0,
        "end_seconds": 17.0,
        "match_score": 0.72,
    }
    pack = MaterialPack(
        topic_id="topic_1",
        assets=[
            MaterialAsset(
                kind="semantic_clip",
                provider="wikimedia:indexed:semantic",
                source_url="https://upload.wikimedia.org/example.webm",
                title="Matched clip A",
                purpose="setup: coding assistant workflow",
                local_path=str(local_video),
                status="ready",
                metadata={**duplicate_meta, "segment_id": "seg_setup"},
            ),
            MaterialAsset(
                kind="semantic_clip",
                provider="wikimedia:indexed:semantic",
                source_url="https://upload.wikimedia.org/example.webm",
                title="Matched clip B",
                purpose="reveal: coding assistant workflow",
                local_path=str(local_video),
                status="ready",
                metadata={**duplicate_meta, "segment_id": "seg_reveal"},
            ),
        ],
    )

    result = _inject_material_pack_assets(storyboard, script, pack)

    prompts = [shot.visual_prompt or "" for shot in storyboard.shots if shot.visual_engine == "broll"]
    assert result["semantic_clips"] == 1
    assert result["unique_video_clips"] == 1
    assert len(prompts) == 1
    assert '"clip_key": "video:12.00:17.00"' in prompts[0]
    assert '"start_seconds": 12.0' in prompts[0]


def test_inject_material_pack_assets_can_reuse_screenshot_with_configured_cap(tmp_path):
    image = tmp_path / "source.png"
    image.write_bytes(b"png")
    script = Script(
        topic_id="topic_1",
        title="AI daily news",
        hook="",
        segments=[
            Segment(seg_id=f"seg_{idx}", order=idx, purpose="evidence", text="OpenAI ChatGPT 发布信号")
            for idx in range(3)
        ],
        outro="",
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                shot_id=f"shot_{idx}",
                segment_id=f"seg_{idx}",
                order=idx,
                duration=3,
                visual_engine="image_motion",
                visual_prompt="abstract bridge",
            )
            for idx in range(3)
        ],
    )
    pack = MaterialPack(
        topic_id="topic_1",
        assets=[
            MaterialAsset(
                kind="web_screenshot",
                provider="playwright",
                source_url="https://openai.com/news/chatgpt",
                title="OpenAI ChatGPT 发布信号",
                purpose="OpenAI ChatGPT 发布信号",
                local_path=str(image),
                status="ready",
            )
        ],
    )

    _inject_material_pack_assets(
        storyboard,
        script,
        pack,
        max_screenshot_reuse_per_url=2,
    )

    screenshot_count = sum(shot.visual_engine == "screenshot" for shot in storyboard.shots)
    assert screenshot_count == 2
    assert sum("source.png" in (shot.visual_prompt or "") for shot in storyboard.shots) == 2


def test_dedupe_storyboard_video_clips_replaces_llm_duplicate_broll(tmp_path):
    local_video = tmp_path / "clip.webm"
    replacement_video = tmp_path / "replacement.webm"
    local_video.write_bytes(b"video")
    replacement_video.write_bytes(b"video")
    first = MaterialAsset(
        kind="semantic_clip",
        provider="wikimedia:indexed:semantic",
        source_url="https://upload.wikimedia.org/example.webm",
        title="Matched clip A",
        purpose="setup: coding assistant workflow",
        local_path=str(local_video),
        status="ready",
        metadata={
            "clip_key": "video:12.00:17.00",
            "segment_id": "seg_setup",
            "start_seconds": 12.0,
            "end_seconds": 17.0,
        },
    )
    replacement = MaterialAsset(
        kind="semantic_clip",
        provider="wikimedia:indexed:semantic",
        source_url="https://upload.wikimedia.org/replacement.webm",
        title="Matched clip B",
        purpose="reveal: coding assistant workflow",
        local_path=str(replacement_video),
        status="ready",
        metadata={
            "clip_key": "video:18.00:23.00",
            "parent_asset_id": "mat_replacement",
            "segment_id": "seg_reveal",
            "start_seconds": 18.0,
            "end_seconds": 23.0,
        },
    )
    storyboard = Storyboard(
        script_id="script_1",
        shots=[
            Shot(
                shot_id="shot_a",
                segment_id="seg_setup",
                order=1,
                duration=4,
                visual_engine="broll",
                visual_prompt=_open_video_prompt_from_asset(first),
            ),
            Shot(
                shot_id="shot_b",
                segment_id="seg_reveal",
                order=2,
                duration=4,
                visual_engine="broll",
                visual_prompt=_open_video_prompt_from_asset(first),
            ),
        ],
    )
    pack = MaterialPack(topic_id="topic_1", assets=[first, replacement])

    result = _dedupe_storyboard_video_clips(storyboard, pack, max_parent_reuse=2)

    prompts = [shot.visual_prompt for shot in storyboard.shots]
    assert result["deduped_video_replacements"] == 1
    assert '"clip_key": "video:12.00:17.00"' in prompts[0]
    assert '"clip_key": "video:18.00:23.00"' in prompts[1]


def test_dedupe_storyboard_video_clips_allows_limited_same_parent_variety(tmp_path):
    local_video = tmp_path / "clip.webm"
    local_video.write_bytes(b"video")
    meta = {
        "parent_asset_id": "mat_video",
        "segment_id": "seg_setup",
        "start_seconds": 12.0,
        "end_seconds": 17.0,
    }
    first = MaterialAsset(
        kind="semantic_clip",
        provider="wikimedia:indexed:semantic",
        source_url="https://upload.wikimedia.org/example.webm",
        title="Matched clip A",
        purpose="setup: coding assistant workflow",
        local_path=str(local_video),
        status="ready",
        metadata={**meta, "clip_key": "video:12.00:17.00"},
    )
    same_parent_replacement = MaterialAsset(
        kind="semantic_clip",
        provider="wikimedia:indexed:semantic",
        source_url="https://upload.wikimedia.org/example.webm",
        title="Matched clip B",
        purpose="reveal: coding assistant workflow",
        local_path=str(local_video),
        status="ready",
        metadata={**meta, "clip_key": "video:18.00:23.00", "segment_id": "seg_reveal", "start_seconds": 18.0, "end_seconds": 23.0},
    )
    storyboard = Storyboard(
        script_id="script_1",
        shots=[
            Shot(
                shot_id="shot_a",
                segment_id="seg_setup",
                order=1,
                duration=4,
                visual_engine="broll",
                visual_prompt=_open_video_prompt_from_asset(first),
            ),
            Shot(
                shot_id="shot_b",
                segment_id="seg_reveal",
                order=2,
                duration=4,
                visual_engine="broll",
                visual_prompt=_open_video_prompt_from_asset(first),
            ),
            Shot(
                shot_id="shot_c",
                segment_id="seg_setup",
                order=3,
                duration=4,
                visual_engine="broll",
                visual_prompt=_open_video_prompt_from_asset(first),
            ),
        ],
    )
    pack = MaterialPack(topic_id="topic_1", assets=[first, same_parent_replacement])

    result = _dedupe_storyboard_video_clips(storyboard, pack, max_parent_reuse=2)

    assert result["deduped_video_replacements"] == 1
    assert result["deduped_video_demotions"] == 1
    assert storyboard.shots[1].visual_engine == "broll"
    assert '"clip_key": "video:18.00:23.00"' in storyboard.shots[1].visual_prompt
    assert storyboard.shots[2].visual_engine == "blank"
    assert storyboard.shots[2].visual_prompt == "material_gap_hidden_no_real_source"


def test_dedupe_storyboard_video_clips_treats_same_source_url_as_same_parent(tmp_path):
    local_video = tmp_path / "clip.webm"
    local_video.write_bytes(b"video")
    first = MaterialAsset(
        kind="semantic_clip",
        provider="source:indexed",
        source_url="https://example.com/same-video",
        title="same source clip A",
        local_path=str(local_video),
        status="ready",
        metadata={
            "parent_asset_id": "parent_a",
            "clip_key": "same:0:4",
            "segment_id": "seg_setup",
            "start_seconds": 0.0,
            "end_seconds": 4.0,
        },
    )
    second = MaterialAsset(
        kind="semantic_clip",
        provider="source:indexed",
        source_url="https://example.com/same-video",
        title="same source clip B",
        local_path=str(local_video),
        status="ready",
        metadata={
            "parent_asset_id": "parent_b",
            "clip_key": "same:5:9",
            "segment_id": "seg_reveal",
            "start_seconds": 5.0,
            "end_seconds": 9.0,
        },
    )
    storyboard = Storyboard(
        script_id="script_1",
        shots=[
            Shot(shot_id="shot_a", segment_id="seg_setup", order=1, duration=4, visual_engine="broll", visual_prompt=_open_video_prompt_from_asset(first)),
            Shot(shot_id="shot_b", segment_id="seg_reveal", order=2, duration=4, visual_engine="broll", visual_prompt=_open_video_prompt_from_asset(second)),
        ],
    )

    result = _dedupe_storyboard_video_clips(storyboard, MaterialPack(topic_id="topic_1", assets=[first, second]), max_parent_reuse=1)

    assert result["deduped_video_demotions"] == 1
    assert storyboard.shots[0].visual_engine == "broll"
    assert storyboard.shots[1].visual_engine == "blank"


def test_dedupe_storyboard_screenshots_replaces_repeated_source_cards(tmp_path):
    script = _script()
    repeated = tmp_path / "repeat.png"
    alt = tmp_path / "alt.png"
    video = tmp_path / "clip.mp4"
    repeated.write_bytes(b"png")
    alt.write_bytes(b"png")
    video.write_bytes(b"mp4")
    repeated_prompt = director_module._screenshot_prompt_from_asset(
        MaterialAsset(
            kind="web_screenshot",
            title="Repeated YouTube source",
            source_url="https://youtube.com/watch?v=repeat",
            local_path=str(repeated),
            status="ready",
            description="AI 产品侧变化",
        )
    )
    pack = MaterialPack(
        topic_id="topic_1",
        assets=[
            MaterialAsset(
                kind="web_screenshot",
                title="Repeated YouTube source",
                source_url="https://youtube.com/watch?v=repeat",
                local_path=str(repeated),
                status="ready",
                description="AI 产品侧变化",
            ),
            MaterialAsset(
                kind="web_screenshot",
                title="Alternative source about product change",
                source_url="https://example.com/product-change",
                local_path=str(alt),
                status="ready",
                description="AI 产品侧真实业务变化",
            ),
            MaterialAsset(
                kind="open_video",
                title="AI product workflow video",
                source_url="https://example.com/video",
                local_path=str(video),
                status="ready",
                description="AI 产品工作流视频素材",
            ),
        ],
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                shot_id=f"shot_{idx}",
                segment_id="seg_reveal",
                order=idx,
                duration=3,
                visual_engine="screenshot",
                visual_prompt=repeated_prompt,
                caption_overlay="重复来源",
            )
            for idx in range(1, 4)
        ],
    )

    result = _dedupe_storyboard_screenshots(
        storyboard,
        script,
        pack,
        max_reuse_per_url=1,
        max_parent_reuse=1,
    )

    repeated_count = sum("youtube.com/watch?v=repeat" in shot.visual_prompt for shot in storyboard.shots)
    assert repeated_count == 1
    assert result["deduped_screenshot_replacements"] >= 1
    assert any("example.com/product-change" in shot.visual_prompt for shot in storyboard.shots)


def test_boost_storyboard_video_ratio_replaces_some_local_screenshots(tmp_path):
    local_video = tmp_path / "clip.mp4"
    local_video.write_bytes(b"video")
    local_shots = []
    for idx in range(8):
        path = tmp_path / f"shot_{idx}.png"
        path.write_bytes(b"png")
        local_shots.append(path)
    script = Script(
        topic_id="topic_1",
        title="AI daily news",
        hook="",
        segments=[
            Segment(seg_id=f"seg_{idx}", order=idx, purpose="evidence", text=f"AI 产品现场 {idx}")
            for idx in range(8)
        ],
        outro="",
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                shot_id=f"shot_{idx}",
                segment_id=f"seg_{idx}",
                order=idx,
                duration=3,
                visual_engine="screenshot",
                visual_prompt=f'{{"kind":"web_screenshot","local_path":"{local_shots[idx]}","title":"source {idx}"}}',
            )
            for idx in range(8)
        ],
    )
    pack = MaterialPack(
        topic_id="topic_1",
        assets=[
            MaterialAsset(
                kind="semantic_clip",
                provider="local",
                source_url=f"https://example.com/video-{idx}",
                title=f"AI product clip {idx}",
                purpose=f"AI 产品现场 {idx}",
                local_path=str(local_video),
                status="ready",
                metadata={
                    "clip_key": f"clip:{idx}",
                    "parent_asset_id": f"parent:{idx // 2}",
                    "start_seconds": idx * 5.0,
                    "end_seconds": idx * 5.0 + 4.0,
                    "segment_id": f"seg_{idx}",
                    "match_score": 0.9,
                },
            )
            for idx in range(8)
        ],
    )

    report = _boost_storyboard_video_ratio(
        storyboard,
        script,
        pack,
        target_video_ratio=0.5,
        min_screenshot_shots=4,
        max_parent_reuse=2,
    )

    assert report["video_ratio_boosted"] == 4
    assert report["video_shots_after_boost"] == 4
    assert report["screenshot_shots_after_boost"] == 4
    assert sum(1 for shot in storyboard.shots if '"kind": "semantic_clip"' in shot.visual_prompt) == 4


def test_pick_video_asset_filters_unrelated_cross_segment_semantic_clip(tmp_path):
    local_video = tmp_path / "clip.mp4"
    local_video.write_bytes(b"video")
    unrelated = MaterialAsset(
        kind="semantic_clip",
        provider="source:indexed:semantic",
        source_url="https://example.com/cline",
        title="Cline coding assistant workflow",
        purpose="setup: coding assistant demo",
        local_path=str(local_video),
        status="ready",
        metadata={"clip_key": "cline", "parent_asset_id": "p1", "segment_id": "other", "match_score": 0.9},
    )
    relevant = MaterialAsset(
        kind="open_video",
        provider="source_page",
        source_url="https://example.com/oncoagent",
        title="OncoAgent medical AI demo",
        purpose="OncoAgent 医疗 AI 临床决策支持",
        local_path=str(local_video),
        status="ready",
        metadata={"clip_key": "onco", "parent_asset_id": "p2", "clip_quality_score": 0.8},
    )

    picked = _pick_video_asset_for_shot(
        [unrelated, relevant],
        "seg_medical",
        set(),
        set(),
        allow_cross_segment=True,
        query_text="OncoAgent 医疗 AI 临床决策支持",
    )

    assert picked == relevant


def test_fallback_shots_from_script_prevents_empty_storyboard():
    script = Script(
        topic_id="topic_1",
        title="AI trust shift",
        hook="AI排行榜要塌了！",
        segments=[
            Segment(order=1, purpose="hook", text="AI排行榜要塌了！"),
            Segment(order=2, purpose="evidence", text="论文分析了很多模型排名。"),
            Segment(order=3, purpose="opinion", text="我的判断是别只看榜单。"),
        ],
        outro="下条继续。",
    )

    shots = _fallback_shots_from_script(script)

    assert len(shots) == 3
    assert shots[0].visual_engine == "image_motion"
    assert shots[1].visual_engine == "screenshot"
    assert shots[2].visual_engine == "image_motion"
    assert shots[0].caption_overlay == ""


def test_replace_generic_open_images_with_transition_bridges_thins_repeated_stock_images():
    script = _script()
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                shot_id=f"shot_{idx}",
                segment_id="seg_reveal",
                order=idx,
                duration=3,
                visual_engine="screenshot",
                visual_prompt=f"https://live.staticflickr.com/demo-{idx}.jpg 主题语义开放素材",
                caption_overlay="主题语义开放素材",
            )
            for idx in range(1, 7)
        ],
    )

    result = _replace_generic_open_images_with_transition_bridges(storyboard, script, max_bridges=2)

    bridges = [shot for shot in storyboard.shots if shot.visual_engine == "image_motion"]
    assert result["transition_bridges"] == 2
    assert len(bridges) == 2
    assert all("no readable text" in shot.visual_prompt for shot in bridges)
    assert all(not parse_visual_spec(shot.visual_prompt) for shot in bridges)


def test_segment_visual_alignment_replaces_wrong_real_material():
    script = Script(
        topic_id="topic_1",
        title="AI daily",
        hook="先看一个反差",
        outro="下条继续。",
        segments=[
            Segment(
                seg_id="seg_bug",
                order=1,
                purpose="evidence",
                text="AI 视频领域多年的闪烁 Bug 被修复了，小进步但说明技术还在啃硬骨头。",
            )
        ],
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                shot_id="shot_wrong",
                segment_id="seg_bug",
                order=1,
                duration=3,
                visual_engine="screenshot",
                visual_prompt="https://mccue.dev/pages/5-8-26-ai-art People Hate AI Art",
                caption_overlay="People Hate AI Art",
            ),
            Shot(
                shot_id="shot_wrong_anim",
                segment_id="seg_bug",
                order=2,
                duration=3,
                visual_engine="animation",
                visual_prompt='{"chart":"compare","data":{"Anthropic 年增长率":10},"title":"AI 行业增长 vs 裁员对比"}',
                caption_overlay="",
            ),
        ],
    )

    result = _enforce_segment_visual_alignment(storyboard, script)

    assert result["misaligned_factual_shots_replaced"] == 1
    assert storyboard.shots[0].visual_engine == "image_motion"
    assert storyboard.shots[1].visual_engine == "animation"
    assert "no title card" in storyboard.shots[0].visual_prompt


def test_overlong_semantic_broll_is_split_instead_of_looped():
    script = Script(
        topic_id="topic_1",
        title="AI daily",
        hook="先看一个变化",
        outro="下条继续。",
        segments=[
            Segment(
                seg_id="seg_data",
                order=1,
                purpose="data",
                text="异常分数 0.87 触发回滚判断",
                visual_style="animation",
                visual_hint=(
                    "material_id=research_pack.animation_data.2; kind=animation_data; "
                    "title=Agent 为什么触发 rollback; query=Agent 为什么触发 rollback"
                ),
            )
        ],
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                shot_id="shot_video",
                segment_id="seg_data",
                order=1,
                duration=9.0,
                visual_engine="broll",
                visual_prompt=(
                    '{"kind":"semantic_clip","local_path":"clip.mp4",'
                    '"start_seconds":11.0,"end_seconds":13.0,'
                    '"clip_key":"clip:11:13","source_scene_key":"scene:1"}'
                ),
            )
        ],
    )

    result = _split_overlong_semantic_broll(storyboard, script)

    assert result["overlong_semantic_broll_split"] == 1
    assert storyboard.shots[0].duration == 2.0
    assert result["overlong_semantic_broll_blank_fillers"] == 2
    assert any(shot.visual_engine == "blank" for shot in storyboard.shots[1:])


def test_overlong_semantic_broll_uses_real_video_bridge_when_available(tmp_path: Path):
    video_path = tmp_path / "bridge.mp4"
    video_path.write_bytes(b"fake-video")
    script = Script(
        topic_id="topic_1",
        title="AI daily",
        hook="先看一个变化",
        outro="下条继续。",
        segments=[
            Segment(seg_id="seg_data", order=1, purpose="evidence", text="企业客户正在真实使用这个工作流")
        ],
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                shot_id="shot_video",
                segment_id="seg_data",
                order=1,
                duration=8.0,
                visual_engine="broll",
                visual_prompt=(
                    '{"kind":"semantic_clip","local_path":"clip.mp4",'
                    '"start_seconds":11.0,"end_seconds":13.0,'
                    '"clip_key":"clip:11:13","source_scene_key":"scene:1"}'
                ),
            )
        ],
    )
    material_pack = MaterialPack(
        topic_id="topic_1",
        assets=[
            MaterialAsset(
                asset_id="clip_bridge",
                kind="semantic_clip",
                status="ready",
                local_path=str(video_path),
                source_url="https://example.com/bridge",
                title="Enterprise customer workflow",
                purpose="企业客户真实使用工作流",
                metadata={
                    "segment_id": "seg_data",
                    "clip_key": "clip_bridge:2:6",
                    "parent_asset_id": "video_bridge",
                    "start_seconds": 2,
                    "end_seconds": 6,
                    "complete_action": True,
                    "match_score": 0.8,
                },
            )
        ],
    )

    result = _split_overlong_semantic_broll(storyboard, script, material_pack)

    assert result["overlong_semantic_broll_split"] == 1
    assert result["overlong_semantic_broll_video_fillers"] == 1
    assert any(shot.visual_engine == "broll" and str(video_path) in shot.visual_prompt for shot in storyboard.shots[1:])


def test_split_overlong_screenshot_uses_ready_video_bridge(tmp_path: Path):
    video_path = tmp_path / "source.mp4"
    video_path.write_bytes(b"fake-video")
    script = Script(
        topic_id="topic_1",
        title="AI daily",
        hook="先看一个变化",
        outro="下条继续。",
        segments=[
            Segment(
                seg_id="seg_source",
                order=1,
                purpose="evidence",
                text="这条来源说明了企业客户为什么开始动。",
            )
        ],
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                shot_id="shot_source",
                segment_id="seg_source",
                order=1,
                duration=8.0,
                visual_engine="screenshot",
                visual_prompt='{"kind":"web_screenshot","url":"https://example.com/source","local_path":"/tmp/source.png"}',
            )
        ],
    )
    material_pack = MaterialPack(
        topic_id="topic_1",
        assets=[
            MaterialAsset(
                asset_id="clip_1",
                kind="semantic_clip",
                status="ready",
                local_path=str(video_path),
                source_url="https://example.com/video",
                title="Enterprise customer workflow",
                purpose="企业客户开始使用",
                metadata={
                    "segment_id": "seg_source",
                    "clip_key": "clip_1:2:5",
                    "parent_asset_id": "video_1",
                    "start_seconds": 2,
                    "end_seconds": 5,
                    "match_score": 0.8,
                },
            )
        ],
    )

    result = _split_overlong_visual_shots(
        storyboard,
        script,
        material_pack,
        {
            "director": {
                "material_usage": {
                    "max_single_shot_seconds": 4.2,
                    "max_screenshot_shot_seconds": 3.4,
                }
            }
        },
        max_parent_reuse=2,
    )

    assert result["overlong_visual_shots_split"] == 1
    assert storyboard.shots[0].duration == 3.4
    assert any(shot.visual_engine == "broll" for shot in storyboard.shots[1:])
    assert max(shot.duration for shot in storyboard.shots) <= 4.2


def test_video_dedupe_rejects_different_clips_from_same_scene():
    storyboard = Storyboard(
        script_id="script",
        shots=[
            Shot(
                shot_id="shot_a",
                segment_id="seg_setup",
                order=1,
                duration=3,
                visual_engine="broll",
                visual_prompt=(
                    '{"kind":"semantic_clip","local_path":"clip.mp4",'
                    '"clip_key":"clip:0:3","source_scene_key":"scene:1","parent_key":"video_1"}'
                ),
            ),
            Shot(
                shot_id="shot_b",
                segment_id="seg_setup",
                order=2,
                duration=3,
                visual_engine="broll",
                visual_prompt=(
                    '{"kind":"semantic_clip","local_path":"clip.mp4",'
                    '"clip_key":"clip:3:6","source_scene_key":"scene:1","parent_key":"video_1"}'
                ),
            ),
        ],
    )

    result = _dedupe_storyboard_video_clips(storyboard, MaterialPack(topic_id="topic", assets=[]), max_parent_reuse=4)

    assert result["deduped_video_demotions"] == 1
    assert storyboard.shots[1].visual_engine != "broll"


def test_sanitize_storyboard_public_text_removes_internal_material_words():
    script = Script(
        topic_id="topic_1",
        title="AI daily",
        hook="先看一个变化",
        outro="下条继续。",
        segments=[
            Segment(
                seg_id="seg_source",
                order=1,
                purpose="evidence",
                text="这篇来源说明了模型发布带来的影响。",
            ),
            Segment(
                seg_id="seg_card",
                order=2,
                purpose="opinion",
                text="真正要看的不是热闹，而是可靠性。",
            ),
        ],
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                shot_id="shot_source",
                segment_id="seg_source",
                order=1,
                duration=3,
                visual_engine="screenshot",
                visual_prompt="https://example.com/source.png 补真实素材：material_id=mat_1; kind=web_screenshot",
                caption_overlay="补真实素材：material",
            ),
            Shot(
                shot_id="shot_card",
                segment_id="seg_card",
                order=2,
                duration=3,
                visual_engine="html_anim",
                visual_prompt='{"visual_spec":"pipi.v1","component":"transition_card","kicker":"资料缺口","title":"正文太短保留为截图候选","body":"material_id=mat_2"}',
                caption_overlay="opinion: 真正重点",
            ),
        ],
    )

    result = _sanitize_storyboard_public_text(storyboard, script)

    assert result["public_captions_cleared"] >= 1
    assert storyboard.shots[0].caption_overlay == ""
    assert storyboard.shots[0].visual_prompt == "https://example.com/source.png"
    spec = parse_visual_spec(storyboard.shots[1].visual_prompt)
    assert spec is not None
    assert "material" not in storyboard.shots[1].visual_prompt.lower()
    assert "正文太短" not in storyboard.shots[1].visual_prompt
    assert spec.title


def test_trim_redundant_animation_body_keeps_keywords_not_second_subtitles():
    script = Script(
        topic_id="topic_1",
        title="AI daily",
        hook="先看",
        outro="下条继续。",
        segments=[
            Segment(seg_id="seg_1", order=1, purpose="main_info", text="为什么反差这么大？Anthropic走的是安全实用路线，客户愿意买单。")
        ],
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                shot_id="shot_anim",
                segment_id="seg_1",
                order=1,
                duration=3,
                visual_engine="html_anim",
                visual_prompt=director_module.dump_visual_spec(
                    "process_card",
                    kicker="信息推进",
                    title="为什么反差这么大",
                    body="为什么反差这么大？Anthropic走的是安全实用路线，客户愿意买单。",
                    items=["事实脉络"],
                ),
            )
        ],
    )

    result = _trim_redundant_animation_body(storyboard, script)

    assert result["redundant_animation_bodies_trimmed"] == 1
    spec = parse_visual_spec(storyboard.shots[0].visual_prompt)
    assert spec is not None
    assert spec.body == ""
    assert spec.items == ["事实脉络"]


def test_empty_compare_html_anim_card_is_replaced_with_real_material():
    script = Script(
        topic_id="topic_1",
        title="AI daily",
        hook="先看",
        outro="下条继续。",
        segments=[
            Segment(seg_id="seg_1", order=1, purpose="setup", text="表面看，那天是模型新闻。"),
            Segment(seg_id="seg_2", order=2, purpose="evidence", text="但真实来源里有一段视频证据。"),
        ],
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                shot_id="shot_card",
                segment_id="seg_1",
                order=1,
                duration=3,
                visual_engine="html_anim",
                visual_prompt=director_module.dump_visual_spec(
                    "compare_card",
                    kicker="信息补充",
                    title="信息补充",
                    items=[],
                ),
            ),
            Shot(
                shot_id="shot_real",
                segment_id="seg_2",
                order=2,
                duration=3,
                visual_engine="broll",
                visual_prompt='{"kind":"semantic_clip","local_path":"/tmp/source.mp4","source_url":"https://example.com/video.mp4"}',
            ),
        ],
    )

    result = _replace_weak_html_anim_cards(storyboard, script)

    assert result["weak_html_anim_cards_replaced"] == 1
    assert storyboard.shots[0].visual_engine == "broll"
    assert storyboard.shots[0].visual_prompt == storyboard.shots[1].visual_prompt


def test_keyword_motion_does_not_turn_opinion_into_second_subtitles():
    segment = Segment(
        seg_id="seg_opinion",
        order=1,
        purpose="opinion",
        text="但今天真正的信号是：AI行业从谁能做出最强模型进入谁能把模型塞进业务里赚钱。",
    )
    shot = Shot(
        shot_id="shot_gap",
        segment_id="seg_opinion",
        order=1,
        duration=3,
        visual_engine="screenshot",
        caption_overlay="我的判断",
    )

    _replace_with_segment_keyword_motion(shot, segment)

    spec = parse_visual_spec(shot.visual_prompt)
    assert spec is None
    assert shot.visual_engine == "image_motion"
    assert "no title card" in shot.visual_prompt
    assert "但今天真正的信号" not in shot.visual_prompt


def test_unsupported_concept_animation_becomes_blank_hold():
    script = Script(
        topic_id="topic_1",
        title="AI daily",
        hook="先看",
        outro="下条继续。",
        segments=[Segment(seg_id="seg_1", order=1, purpose="opinion", text="这里缺少真实素材。")],
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        shots=[
            Shot(
                shot_id="shot_flow",
                segment_id="seg_1",
                order=1,
                duration=3,
                visual_engine="animation",
                visual_prompt='{"chart":"flow","title":"买默认路径","steps":["API","SDK"]}',
            ),
            Shot(
                shot_id="shot_bar",
                segment_id="seg_1",
                order=2,
                duration=3,
                visual_engine="animation",
                visual_prompt='{"chart":"bar","title":"关键数字","data":{"A":1,"B":2}}',
            ),
        ],
    )

    result = _replace_unsupported_animation_fillers(storyboard, script)

    assert result["unsupported_animation_fillers_blank"] == 1
    assert storyboard.shots[0].visual_engine == "blank"
    assert storyboard.shots[0].caption_overlay == ""
    assert storyboard.shots[1].visual_engine == "animation"
