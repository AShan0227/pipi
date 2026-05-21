from __future__ import annotations

from pathlib import Path

from agents import motion_designer, motion_prompt_planner
from core.state import PipiState, Script, Segment, Shot, Storyboard


def _state(tmp_path: Path) -> PipiState:
    seg_1 = Segment(
        seg_id="seg_1",
        order=1,
        purpose="evidence",
        text="OpenAI 的企业入口正在变化，这句完整口播不能出现在画面里。",
        visual_hint="OpenAI 来源截图",
        estimated_duration=3.0,
    )
    seg_2 = Segment(
        seg_id="seg_2",
        order=2,
        purpose="reveal",
        text="Anthropic 年化收入增长 10 倍，但另一边还在裁员。",
        visual_hint="收入和裁员对比",
        estimated_duration=3.0,
    )
    return PipiState(
        config={
            "data_dir": str(tmp_path / "data"),
            "motion_prompt_planner": {
                "enabled": True,
                "apply_to_engines": ["screenshot", "code_video"],
                "max_screen_text_chars": 8,
                "max_callouts": 2,
                "write_report": True,
            },
            "motion_designer": {
                "enabled": True,
                "apply_to_engines": ["screenshot", "code_video"],
                "max_screen_text_chars": 8,
                "write_report": True,
            },
        },
        final_script=Script(
            script_id="scr_1",
            topic_id="topic_1",
            title="AI 大事",
            hook="先看真实来源",
            segments=[seg_1, seg_2],
            outro="下期继续看",
        ),
        storyboard=Storyboard(
            script_id="scr_1",
            bgm_beat_map=[0.0, 0.8, 1.6, 3.2, 4.0, 5.0],
            shots=[
                Shot(
                    shot_id="shot_1",
                    segment_id="seg_1",
                    order=1,
                    duration=3.0,
                    visual_engine="screenshot",
                    visual_prompt='{"kind":"web_screenshot","local_path":"/tmp/source.png","title":"OpenAI 来源页面"}',
                    caption_overlay="OpenAI 来源页面",
                ),
                Shot(
                    shot_id="shot_2",
                    segment_id="seg_2",
                    order=2,
                    duration=3.0,
                    visual_engine="code_video",
                    visual_prompt='{"visual_spec":"pipi.v1","component":"data_card","title":"Anthropic 10倍增长 vs 裁员压力"}',
                    caption_overlay="10倍增长",
                ),
            ],
        ),
    )


def test_motion_prompt_planner_writes_high_level_json_without_full_narration(tmp_path: Path):
    state = motion_prompt_planner.run(_state(tmp_path))
    shot_1, shot_2 = state.storyboard.shots

    assert shot_1.motion_prompt_plan["schema"] == "pipi.motion_prompt.v1"
    assert shot_1.motion_prompt_plan["template"] == "source_stage_highlight"
    assert shot_1.motion_prompt_plan["motion_spec_draft"]["component"] == "source_stage"
    assert shot_1.motion_prompt_plan["motion_spec_draft"]["fit_mode"] == "contain_blur"
    assert shot_1.motion_prompt_plan["motion_spec_draft"]["camera_motion"] == "slow_push"
    assert shot_1.motion_prompt_plan["motion_spec_draft"]["asset_layers"]
    assert shot_1.motion_prompt_plan["screen_text_policy"] == "keywords_and_metrics_only"
    assert "完整口播不能出现在画面里" not in str(shot_1.motion_prompt_plan)

    assert shot_2.motion_prompt_plan["template"] == "brand_compare_board"
    assert shot_2.motion_prompt_plan["motion_spec_draft"]["component"] == "brand_compare"
    assert shot_2.motion_prompt_plan["beat_points"]
    assert (tmp_path / "data" / "runs" / state.run_id / "motion_prompt_plans.json").exists()
    assert any(dec.agent == "motion_prompt_planner" and dec.decision_type == "motion_prompt_plans" for dec in state.decisions)


def test_motion_prompt_planner_keeps_opinion_words_on_source_stage(tmp_path: Path):
    state = _state(tmp_path)
    state.final_script.segments[0].text = "先看来源，不是营销图，是 DeepSeek 自己的开源入口。"
    state.storyboard.shots[0].visual_prompt = '{"kind":"web_screenshot","url":"https://github.com/deepseek-ai","title":"DeepSeek GitHub"}'

    state = motion_prompt_planner.run(state)

    assert state.storyboard.shots[0].motion_prompt_plan["template"] == "source_stage_highlight"


def test_motion_prompt_planner_uses_glitch_for_reveal_turns(tmp_path: Path):
    state = _state(tmp_path)
    state.config["motion_prompt_planner"]["apply_to_engines"] = ["screenshot", "code_video", "image_motion"]
    state.final_script.segments[1].text = "但问题是，大学生要的不是发布会参数，而是能不能稳定本地跑。"
    state.storyboard.shots[1].visual_engine = "image_motion"
    state.storyboard.shots[1].visual_prompt = "local deploy workflow"

    state = motion_prompt_planner.run(state)

    assert state.storyboard.shots[1].motion_prompt_plan["template"] == "glitch_turn_cut"


def test_motion_prompt_planner_keeps_brand_order_and_ignores_schema_versions(tmp_path: Path):
    state = _state(tmp_path)
    state.final_script.segments[1].text = "一边是 DeepSeek 本地路线，另一边是 Claude Code 产品化路线。"
    state.storyboard.shots[1].visual_prompt = '{"visual_spec":"pipi.v1","component":"compare_card","title":"DeepSeek vs Claude Code"}'

    state = motion_prompt_planner.run(state)
    plan = state.storyboard.shots[1].motion_prompt_plan

    assert plan["brand_entities"][:2] == ["DeepSeek", "Claude Code"]
    assert "1" not in plan["screen_text_candidates"]


def test_motion_designer_consumes_motion_prompt_plan(tmp_path: Path):
    state = motion_prompt_planner.run(_state(tmp_path))
    state = motion_designer.run(state)

    shot_1, shot_2 = state.storyboard.shots

    assert shot_1.motion_spec["visual_spec"] == "pipi.motion.v1"
    assert shot_1.motion_spec["component"] == "source_stage"
    assert shot_1.motion_spec["fit_mode"] == "contain_blur"
    assert shot_1.motion_spec["look"] == "source_contrast"
    assert shot_1.transition_in == "cut"
    assert shot_1.caption_overlay == ""

    assert shot_2.motion_spec["component"] == "brand_compare"
    assert shot_2.motion_spec["preset"] == "brand_compare_board"
    assert shot_2.motion_spec["source_asset"]["kind"] == "none"
    assert "完整口播不能出现在画面里" not in str([shot_1.motion_spec, shot_2.motion_spec])


def test_motion_prompt_planner_assigns_short_video_effect_presets(tmp_path: Path):
    hook = Segment(
        seg_id="seg_hook",
        order=1,
        purpose="hook",
        text="今天这件事很反常识",
        visual_hint="反常识",
        estimated_duration=2.0,
    )
    data = Segment(
        seg_id="seg_data",
        order=2,
        purpose="data",
        text="这里最关键的数字是增长 10 倍",
        visual_hint="10倍增长",
        estimated_duration=2.0,
    )
    state = PipiState(
        config={
            "data_dir": str(tmp_path / "data"),
            "motion_prompt_planner": {
                "enabled": True,
                "apply_to_engines": ["broll", "code_video"],
                "max_screen_text_chars": 8,
                "write_report": False,
            },
        },
        final_script=Script(
            script_id="scr_1",
            topic_id="topic_1",
            title="AI 大事",
            hook=hook.text,
            segments=[hook, data],
            outro="下期继续看",
        ),
        storyboard=Storyboard(
            script_id="scr_1",
            shots=[
                Shot(
                    shot_id="shot_hook",
                    segment_id="seg_hook",
                    order=1,
                    duration=2.0,
                    visual_engine="broll",
                    visual_prompt='{"kind":"open_video","title":"真实素材"}',
                ),
                Shot(
                    shot_id="shot_data",
                    segment_id="seg_data",
                    order=2,
                    duration=2.0,
                    visual_engine="code_video",
                    visual_prompt='{"visual_spec":"pipi.v1","component":"data_card","title":"10倍增长"}',
                ),
            ],
        ),
    )

    state = motion_prompt_planner.run(state)
    hook_shot, data_shot = state.storyboard.shots

    assert hook_shot.motion_prompt_plan["template"] == "brand_cover_collision"
    assert hook_shot.motion_prompt_plan["motion_spec_draft"]["preset"] == "brand_cover_collision"
    assert data_shot.motion_prompt_plan["template"] == "metric_icon_hit"
    assert data_shot.motion_prompt_plan["motion_spec_draft"]["component"] == "metric_pop"
    assert data_shot.motion_prompt_plan["motion_spec_draft"]["preset"] == "metric_icon_hit"


def test_motion_prompt_planner_includes_generated_visual_engines_by_default(tmp_path: Path):
    segment = Segment(
        seg_id="seg_hook",
        order=1,
        purpose="hook",
        text="先看这个反常识开场",
        visual_hint="反常识",
        estimated_duration=2.0,
    )
    state = PipiState(
        config={
            "data_dir": str(tmp_path / "data"),
            "motion_prompt_planner": {"enabled": True, "write_report": False},
        },
        final_script=Script(
            script_id="scr_1",
            topic_id="topic_1",
            title="AI 大事",
            hook=segment.text,
            segments=[segment],
            outro="下期继续看",
        ),
        storyboard=Storyboard(
            script_id="scr_1",
            shots=[
                Shot(
                    shot_id="shot_hook",
                    segment_id="seg_hook",
                    order=1,
                    duration=2.0,
                    visual_engine="image_motion",
                    visual_prompt="local image motion",
                ),
            ],
        ),
    )

    state = motion_prompt_planner.run(state)

    assert state.storyboard.shots[0].motion_prompt_plan["template"] == "brand_cover_collision"
