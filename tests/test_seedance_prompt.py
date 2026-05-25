from __future__ import annotations

from pathlib import Path

from core.state import PipiState, Script, Segment, Shot
from expression.visual import ai_gen
from expression.visual.seedance_prompt import build_seedance_prompt_plan, expand_seedance_prompt


def _state() -> PipiState:
    script = Script(
        topic_id="topic_1",
        title="AI daily",
        hook="hook",
        outro="outro",
        segments=[
            Segment(
                seg_id="seg_opinion",
                order=1,
                purpose="opinion",
                text="我的判断是 AI 搜索会改变团队分工，产品经理和研究员的边界会重新排列。",
                visual_hint="AI search workflow, team roles rearranging",
            )
        ],
    )
    return PipiState(
        config={
            "visual_generation": {
                "seedance_prompt": {
                    "enabled": True,
                    "max_chars": 950,
                }
            }
        },
        final_script=script,
    )


def test_expand_seedance_prompt_adds_video_specific_controls():
    shot = Shot(
        shot_id="shot_seedance",
        segment_id="seg_opinion",
        order=1,
        duration=5,
        visual_engine="ai_gen",
        visual_prompt="abstract AI workflow",
    )

    prompt = expand_seedance_prompt(shot, _state())

    assert "The camera should" in prompt
    assert "During an approximately 5-second continuous shot" in prompt
    assert "Lighting and color:" in prompt
    assert "no readable text" in prompt
    assert "no fake news screenshot" in prompt
    assert "AI search workflow" in prompt


def test_expand_seedance_prompt_can_be_disabled():
    state = _state()
    state.config["visual_generation"]["seedance_prompt"]["enabled"] = False
    shot = Shot(segment_id="seg_opinion", order=1, duration=5, visual_engine="ai_gen", visual_prompt="plain")

    assert expand_seedance_prompt(shot, state) == "plain"


def test_build_seedance_prompt_plan_exposes_stable_metadata():
    shot = Shot(
        segment_id="seg_opinion",
        order=1,
        duration=4,
        visual_engine="ai_gen",
        visual_prompt="AI search workflow, product manager and researcher roles rearranging",
    )

    plan = build_seedance_prompt_plan(shot, _state())

    assert plan.changed is True
    assert plan.scene_type == "workflow"
    assert plan.purpose == "opinion"
    assert plan.duration_seconds == 5
    assert plan.prompt_version == "seedance_prompt.stable_v2"
    assert "single continuous shot" in plan.positive_controls
    assert "human_anatomy" in plan.risk_flags
    assert "no identifiable brand logos" in plan.constraints
    assert plan.decision_payload()["prompt"] == plan.prompt


def test_seedance_prompt_preserves_constraints_when_compacted():
    state = _state()
    state.config["visual_generation"]["seedance_prompt"]["max_chars"] = 420
    shot = Shot(
        segment_id="seg_opinion",
        order=1,
        duration=12,
        visual_engine="ai_gen",
        visual_prompt=" ".join(["very detailed AI workflow transformation"] * 30),
    )

    prompt = expand_seedance_prompt(shot, state)

    assert len(prompt) <= 420
    assert "Constraints:" in prompt
    assert "no fake UI" in prompt


def test_seedance_prompt_uses_narration_as_fallback_without_visual_hint():
    script = Script(
        topic_id="topic_1",
        title="AI daily",
        hook="hook",
        outro="outro",
        segments=[
            Segment(
                seg_id="seg_hook",
                order=1,
                purpose="hook",
                text="这次模型升级真正影响的是企业内部的搜索流程。",
                visual_hint="",
            )
        ],
    )
    state = PipiState(config={"visual_generation": {"seedance_prompt": {"enabled": True}}}, final_script=script)
    shot = Shot(segment_id="seg_hook", order=1, duration=5, visual_engine="ai_gen", visual_prompt="")

    prompt = expand_seedance_prompt(shot, state)

    assert "narration idea" in prompt
    assert "搜索流程" in prompt


def test_seedance_prompt_adds_risk_controls_for_text_and_brand_terms():
    shot = Shot(
        segment_id="seg_opinion",
        order=1,
        duration=5,
        visual_engine="ai_gen",
        visual_prompt="OpenAI product UI screen with benchmark numbers",
    )

    plan = build_seedance_prompt_plan(shot, _state())

    assert "brand_or_ip" in plan.risk_flags
    assert "text_rendering" in plan.risk_flags
    assert "data_literalness" in plan.risk_flags
    assert "generic non-branded objects" in plan.prompt
    assert "represent information through shapes" in plan.prompt


def test_seedance_prompt_preserves_detailed_camera_prompt():
    state = _state()
    detailed = (
        "A realistic vertical documentary shot shows a glass desk filled with abstract AI workflow objects. "
        "The camera begins with a static medium shot, then uses a very slow dolly push-in while the objects "
        "move smoothly into three lanes. Soft cinematic lighting creates warm highlights and cool shadows. "
        "The motion is gentle, physically plausible, and continuous, with a calm studio background and no cuts. "
        "The final frame holds on a balanced composition with clear empty space for subtitles."
    )
    shot = Shot(segment_id="seg_opinion", order=1, duration=5, visual_engine="ai_gen", visual_prompt=detailed)

    plan = build_seedance_prompt_plan(shot, state)

    assert plan.changed is True
    assert plan.prompt.startswith("A realistic vertical documentary shot")
    assert "Constraints:" in plan.prompt
    assert "single continuous shot" in plan.prompt


def test_ai_gen_render_passes_expanded_prompt_to_pool(monkeypatch, tmp_path: Path):
    captured = {}

    def fake_call_with_pool(generators, prompt, out_path, **kwargs):
        captured["prompt"] = prompt
        Path(out_path).write_bytes(b"video")
        return out_path, "seedance"

    monkeypatch.setattr(ai_gen, "call_with_pool", fake_call_with_pool)
    state = _state()
    shot = Shot(segment_id="seg_opinion", order=1, duration=5, visual_engine="ai_gen", visual_prompt="plain")

    ai_gen.render(shot, str(tmp_path / "shot.mp4"), state)

    assert "The camera should" in captured["prompt"]
    assert "no readable text" in captured["prompt"]
    assert state.decisions[-2].decision_type == "prompt_expanded"
    assert state.decisions[-1].decision_type == "video_api_chosen"


def test_ai_gen_render_prefers_configured_seedance_provider(monkeypatch, tmp_path: Path):
    captured = {}

    def fake_call_with_pool(generators, prompt, out_path, **kwargs):
        captured["pool_names"] = sorted((kwargs.get("pool") or {}).keys())
        Path(out_path).write_bytes(b"video")
        return out_path, "seedance"

    monkeypatch.setattr(ai_gen, "call_with_pool", fake_call_with_pool)
    state = _state()
    state.config.setdefault("director", {})["ai_gen_policy"] = {"provider": "seedance"}
    shot = Shot(segment_id="seg_opinion", order=1, duration=5, visual_engine="ai_gen", visual_prompt="plain")

    ai_gen.render(shot, str(tmp_path / "shot.mp4"), state)

    assert captured["pool_names"] == ["seedance"]
