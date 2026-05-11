"""state schema 健全性测试"""
import json

from core.state import PipiState, Topic, TopicScore


def test_state_creates():
    s = PipiState(target_length_seconds=120)
    assert s.run_id.startswith("run_")
    assert s.target_aspect == "portrait"
    assert s.dialogue_mode_locked is False


def test_decision_trace_appends():
    s = PipiState()
    s.add_decision(agent="test", decision_type="x", chosen="a")
    s.add_decision(agent="test", decision_type="y", chosen="b")
    assert len(s.decisions) == 2


def test_state_serializable():
    s = PipiState()
    s.candidate_topics = [
        Topic(title="t1", angle="a", category="c", score=TopicScore(total=0.5))
    ]
    j = s.model_dump_json()
    parsed = json.loads(j)
    assert parsed["candidate_topics"][0]["title"] == "t1"


def test_phase_transition():
    s = PipiState()
    s.transition("scout")
    s.transition("trend")
    assert s.current_phase == "trend"
    assert len(s.phase_history) == 2
