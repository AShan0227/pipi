from core.visual_spec import dump_motion_spec, dump_visual_spec, parse_motion_spec, parse_visual_spec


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


def test_motion_spec_roundtrip_and_public_sanitization():
    raw = dump_motion_spec(
        "asset_focus",
        preset="evidence_focus",
        source_asset={
            "kind": "web_screenshot",
            "asset_id": "mat_1",
            "path": "/tmp/source.png",
            "url": "https://example.com/source",
            "title": "Pipi 自动资料补位 Client error '403' for url 'https://secret.example'",
        },
        focus_rect={"x": 0.12, "y": 0.2, "w": 0.5, "h": 0.3},
        callouts=[
            {
                "label": "素材缺口 placeholder",
                "text": "Traceback internal stack",
                "target_rect": {"x": 0.2, "y": 0.22, "w": 0.2, "h": 0.12},
                "style": "arrow",
            }
        ],
        beats=[{"at": 0.3, "action": "zoom", "target": "focus_rect", "text": "导演重排"}],
        duration=2.4,
        accent="#6EE7D8",
    )

    spec = parse_motion_spec(raw)

    assert spec is not None
    assert spec.visual_spec == "pipi.motion.v1"
    assert spec.component == "asset_focus"
    assert spec.source_asset.path == "/tmp/source.png"
    assert spec.focus_rect.x == 0.12
    assert spec.callouts[0].style == "arrow"
    assert "Client error" not in raw
    assert "placeholder" not in raw
    assert "Traceback" not in raw
    assert "导演重排" not in raw


def test_motion_spec_is_separate_from_visual_spec_parser():
    raw = dump_motion_spec("transition_bridge", preset="bridge_pulse")

    assert parse_motion_spec(raw) is not None
    assert parse_visual_spec(raw) is None
    assert parse_motion_spec("plain prompt") is None


def test_motion_spec_accepts_short_video_effect_presets():
    raw = dump_motion_spec("metric_pop", preset="number_hit", duration=1.8)

    spec = parse_motion_spec(raw)

    assert spec is not None
    assert spec.component == "metric_pop"
    assert spec.preset == "number_hit"
