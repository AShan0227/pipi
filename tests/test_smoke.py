"""端到端 smoke - 不需要外部 API key，用纯本地路径

只验证：状态、配置、几个 agent 不需要 LLM 的部分能 import。
"""
from pathlib import Path


def test_imports():
    """所有模块都能 import"""
    import core.state
    import core.studio
    import core.checkpoint
    import core.decision_trace
    import agents
    import sources
    import apis
    import expression
    import rendering
    import audio.bgm.library
    import audio.sfx.library
    import audio.mixer
    import quality.pacing
    import quality.hook_frame
    import quality.consistency
    import publishing.douyin
    import telemetry


def test_config_loads():
    from core.studio import Studio
    s = Studio()
    assert s.brand_cfg.get("project") == "Pipi"
    assert s.studio_cfg.get("project") == "Pipi"


def test_pacing_no_segments():
    from quality.pacing import analyze_pacing
    from core.state import Script
    s = Script(topic_id="x", title="t", hook="h", segments=[], outro="o")
    r = analyze_pacing(s)
    assert "score" in r


def test_hook_strength_basic():
    from quality.hook_frame import hook_strength
    from core.state import Script, Segment
    s = Script(
        topic_id="x", title="t", hook="h",
        segments=[Segment(order=1, purpose="hook", text="震惊！3 秒钩子？！", intensity=0.9)],
        outro="o",
    )
    r = hook_strength(s)
    assert r["score"] > 0.5


def test_hook_strength_penalizes_vague_openers():
    from quality.hook_frame import hook_strength
    from core.state import Script, Segment

    vague = Script(
        topic_id="x",
        title="t",
        hook="h",
        segments=[Segment(order=1, purpose="hook", text="表面看，那天是", estimated_duration=2.0)],
        outro="o",
    )
    specific = Script(
        topic_id="x",
        title="t",
        hook="h",
        segments=[Segment(order=1, purpose="hook", text="AI排行榜可能要塌了！", intensity=0.9)],
        outro="o",
    )

    vague_score = hook_strength(vague)
    specific_score = hook_strength(specific)

    assert vague_score["score"] < 0.4
    assert "钩子太空泛" in vague_score["issues"]
    assert specific_score["score"] > vague_score["score"]
