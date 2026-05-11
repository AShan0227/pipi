from core.state import PipiState
from agents import producer


def test_producer_does_not_override_locked_duo(monkeypatch):
    def fake_call_llm_json(*args, **kwargs):
        return (
            {
                "north_star": "测试",
                "format": {
                    "aspect": "portrait",
                    "length_seconds": 90,
                    "dialogue_mode": "single",
                },
            },
            {},
        )

    monkeypatch.setattr(producer, "call_llm_json", fake_call_llm_json)
    monkeypatch.setattr(producer, "load_prompt", lambda name: "")
    monkeypatch.setattr(producer, "render_brand_block", lambda brand: "")

    state = PipiState(dialogue_mode="duo", dialogue_mode_locked=True)

    producer.run(state)

    assert state.dialogue_mode == "duo"
    assert state.target_length_seconds == 90
