from pathlib import Path

from agents import motion_designer
from core.state import PipiState, Script, Segment, Shot, Storyboard


def _state(tmp_path: Path) -> PipiState:
    seg_1 = Segment(
        seg_id="seg_1",
        order=1,
        purpose="evidence",
        text="OpenAI 的企业入口开始变化，这一句字幕不能被复制到画面上。",
        visual_hint="OpenAI 来源页面",
        estimated_duration=3.0,
    )
    seg_2 = Segment(
        seg_id="seg_2",
        order=2,
        purpose="reveal",
        text="开发者用真实产品演示证明变化已经发生。",
        visual_hint="产品演示",
        estimated_duration=3.0,
    )
    return PipiState(
        config={
            "data_dir": str(tmp_path / "data"),
            "motion_designer": {
                "enabled": True,
                "apply_to_engines": ["screenshot", "broll", "code_video"],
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
                    visual_engine="broll",
                    visual_prompt='{"kind":"semantic_clip","local_path":"/tmp/demo.mp4","source_url":"https://example.com/demo.mp4","title":"产品演示"}',
                    caption_overlay="产品演示",
                ),
            ],
        ),
    )


def test_motion_designer_writes_structured_specs_without_copying_full_narration(tmp_path: Path):
    state = motion_designer.run(_state(tmp_path))

    shot_1, shot_2 = state.storyboard.shots

    assert shot_1.motion_spec["visual_spec"] == "pipi.motion.v1"
    assert shot_1.motion_spec["component"] == "source_stage"
    assert shot_1.motion_spec["source_asset"]["path"] == "/tmp/source.png"
    assert shot_1.transition_in == "cut"
    assert shot_1.caption_overlay == ""

    assert shot_2.motion_spec["component"] == "asset_focus"
    assert shot_2.motion_spec["source_asset"]["kind"] == "open_video"
    assert shot_2.caption_overlay == ""

    dumped = str([shot_1.motion_spec, shot_2.motion_spec])
    assert "这一句字幕不能被复制到画面上" not in dumped
    assert (tmp_path / "data" / "runs" / state.run_id / "motion_design_specs.json").exists()
    assert any(dec.agent == "motion_designer" and dec.decision_type == "motion_specs" for dec in state.decisions)


def test_motion_designer_covers_generated_visual_engines_by_default(tmp_path: Path):
    hook = Segment(
        seg_id="seg_hook",
        order=1,
        purpose="hook",
        text="先看这个反常识开场",
        visual_hint="反常识开场",
        estimated_duration=2.0,
    )
    outro = Segment(
        seg_id="seg_outro",
        order=2,
        purpose="takeaway",
        text="结论是：别只看表面数字",
        visual_hint="关键结论",
        estimated_duration=2.0,
    )
    state = PipiState(
        config={
            "data_dir": str(tmp_path / "data"),
            "motion_designer": {"enabled": True, "write_report": False},
        },
        final_script=Script(
            script_id="scr_1",
            topic_id="topic_1",
            title="AI 大事",
            hook=hook.text,
            segments=[hook, outro],
            outro=outro.text,
        ),
        storyboard=Storyboard(
            script_id="scr_1",
            shots=[
                Shot(shot_id="shot_hook", segment_id="seg_hook", order=1, duration=2.0, visual_engine="image_motion"),
                Shot(shot_id="shot_takeaway", segment_id="seg_outro", order=2, duration=2.0, visual_engine="reaction"),
            ],
        ),
    )

    state = motion_designer.run(state)
    hook_shot, takeaway_shot = state.storyboard.shots

    assert hook_shot.motion_spec["preset"] == "brand_cover_collision"
    assert hook_shot.motion_spec["component"] == "brand_asset_scene"
    assert takeaway_shot.motion_spec["preset"] == "takeaway_asset_stack"
    assert takeaway_shot.motion_spec["component"] == "takeaway_pulse"
