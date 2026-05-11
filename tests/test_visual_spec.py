from core.visual_spec import dump_visual_spec, parse_visual_spec


def test_visual_spec_roundtrip():
    raw = dump_visual_spec(
        "data_card",
        kicker="数字别错过",
        title="40+ 次评估",
        body="CAISI 已完成多轮模型评估。",
        metrics={"评估": "40+"},
    )

    spec = parse_visual_spec(raw)

    assert spec is not None
    assert spec.component == "data_card"
    assert spec.metrics["评估"] == "40+"


def test_plain_prompt_is_not_visual_spec():
    assert parse_visual_spec("plain prompt") is None


def test_visual_spec_accepts_local_transition_components():
    raw = dump_visual_spec(
        "transition_card",
        kicker="节奏转场",
        title="下一条信号",
        items=["来源", "判断", "影响"],
    )

    spec = parse_visual_spec(raw)

    assert spec is not None
    assert spec.component == "transition_card"
