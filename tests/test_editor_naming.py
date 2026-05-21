from datetime import datetime
from pathlib import Path

from agents import editor
from core.state import PipiState, RenderOutput, Script, Segment, Shot, Speaker, Storyboard, VoiceClip


def test_timestamped_video_path_uses_generation_time(tmp_path):
    generated = editor._timestamped_video_path(
        tmp_path,
        now=datetime(2026, 5, 11, 21, 30, 45),
    )

    assert generated.name == "PIPI_20260511_213045.mp4"


def test_editor_outputs_timestamped_video_and_final_alias(tmp_path, monkeypatch):
    def fake_compose_video(state, out_path: Path):
        out_path.write_bytes(b"video")
        return RenderOutput(
            video_path=str(out_path),
            duration=3.0,
            resolution=(1080, 1920),
            aspect="portrait",
            file_size_bytes=out_path.stat().st_size,
            has_subtitles=True,
        )

    monkeypatch.setattr(editor, "compose_video", fake_compose_video)
    monkeypatch.setattr(
        editor,
        "_timestamped_video_path",
        lambda out_dir: out_dir / "PIPI_20260511_213045.mp4",
    )
    script = Script(
        topic_id="topic_1",
        title="AI daily news",
        hook="开头",
        segments=[Segment(seg_id="seg_1", order=1, purpose="hook", text="开头")],
        outro="结尾",
    )
    state = PipiState(
        run_id="run_test",
        config={"data_dir": str(tmp_path)},
        final_script=script,
        storyboard=Storyboard(
            script_id=script.script_id,
            shots=[
                Shot(
                    shot_id="shot_1",
                    segment_id="seg_1",
                    order=1,
                    duration=3,
                    visual_engine="broll",
                )
            ],
        ),
        voice_clips=[
            VoiceClip(
                segment_id="seg_1",
                speaker=Speaker.NARRATOR,
                text="开头",
                audio_path=str(tmp_path / "voice.mp3"),
                duration=3.0,
            )
        ],
    )

    updated = editor.run(state)

    run_dir = tmp_path / "runs" / "run_test"
    assert updated.render_output is not None
    assert Path(updated.render_output.video_path).name == "PIPI_20260511_213045.mp4"
    assert (run_dir / "PIPI_20260511_213045.mp4").exists()
    assert (run_dir / "final.mp4").exists()
    assert updated.decisions[-1].chosen["compat_video_path"] == str(run_dir / "final.mp4")


def test_pre_render_audit_reports_transition_metadata_without_consuming_it(tmp_path):
    asset = tmp_path / "shot.mp4"
    asset.write_bytes(b"video")
    state = PipiState(
        storyboard=Storyboard(
            script_id="script",
            shots=[
                Shot(
                    shot_id="shot_1",
                    segment_id="seg_1",
                    order=1,
                    duration=2,
                    visual_engine="broll",
                    asset_path=str(asset),
                    asset_status="ready_local_video",
                    transition_in="fade",
                    transition_out="match_cut",
                    motion_spec={"visual_spec": "pipi.motion.v1"},
                )
            ],
        )
    )

    report = editor._pre_render_audit(state)

    assert report["transition_metadata_consumed"] is False
    assert report["timeline_transition_mode"] == "hard_concat"
    assert report["motion_spec_shots"] == 1
    assert any(dec.decision_type == "pre_render_material_transition_audit" for dec in state.decisions)


def test_pre_render_audit_marks_transition_metadata_consumed_when_enabled(tmp_path):
    asset = tmp_path / "shot.mp4"
    asset.write_bytes(b"video")
    state = PipiState(
        config={"output": {"timeline_transitions": {"enabled": True}}},
        storyboard=Storyboard(
            script_id="script",
            shots=[
                Shot(
                    shot_id="shot_1",
                    segment_id="seg_1",
                    order=1,
                    duration=2,
                    visual_engine="screenshot",
                    asset_path=str(asset),
                    asset_status="ready",
                    transition_in="fade",
                )
            ],
        ),
    )

    report = editor._pre_render_audit(state)

    assert report["transition_metadata_consumed"] is True
    assert report["timeline_transition_mode"] == "fade_handles"
