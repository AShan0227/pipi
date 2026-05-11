import json

from apis.open_design_adapter import export_manifest_for_shot, repo_available, visual_spec_manifest
from core.state import PipiState, Shot, Storyboard
from core.visual_spec import dump_visual_spec, parse_visual_spec


def test_visual_spec_manifest_keeps_real_material_boundary():
    state = PipiState(
        brand={
            "channel_name": "PIPI 播客",
            "visual_brand": {"colors": {"accent": "#6EE7D8", "primary": "#FFD60A"}},
        },
        storyboard=Storyboard(script_id="script_1", resolution=(1080, 1920), fps=30, shots=[]),
    )
    spec = parse_visual_spec(
        dump_visual_spec(
            "data_card",
            kicker="数字证据",
            title="52 个模型对比",
            metrics={"模型数": "52", "调用量": "890000"},
        )
    )
    shot = Shot(segment_id="seg_1", order=1, duration=2.0, visual_engine="html_anim")

    manifest = visual_spec_manifest(spec, state=state, shot=shot)

    assert manifest["schema"] == "pipi.open_design.v1"
    assert manifest["target"]["kind"] == "hyperframes"
    assert manifest["component"]["name"] == "data_card"
    assert manifest["component"]["title"] == "52 个模型对比"
    assert manifest["rules"]["real_material_remains_primary"] is True
    assert manifest["rules"]["do_not_present_generated_visuals_as_evidence"] is True


def test_export_manifest_for_shot_writes_when_enabled(tmp_path):
    state = PipiState(
        config={
            "visual_generation": {
                "open_design": {
                    "enabled": True,
                    "manifests_dir": str(tmp_path / "manifests"),
                }
            }
        },
        storyboard=Storyboard(script_id="script_1", resolution=(720, 1280), fps=24, shots=[]),
    )
    shot = Shot(
        shot_id="shot_open_design",
        segment_id="seg_1",
        order=1,
        duration=2.0,
        visual_engine="html_anim",
        visual_prompt=dump_visual_spec("compare_card", title="UniPool vs 传统 MoE"),
    )

    path = export_manifest_for_shot(state, shot)

    assert path is not None
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["shot"]["shot_id"] == "shot_open_design"
    assert data["target"]["width"] == 720
    assert data["target"]["height"] == 1280
    assert data["component"]["title"] == "UniPool vs 传统 MoE"


def test_export_manifest_for_shot_is_noop_when_disabled(tmp_path):
    state = PipiState(config={}, storyboard=Storyboard(script_id="script_1", shots=[]))
    shot = Shot(
        segment_id="seg_1",
        order=1,
        duration=2.0,
        visual_engine="html_anim",
        visual_prompt=dump_visual_spec("data_card", title="不会导出"),
    )

    assert export_manifest_for_shot(state, shot, out_dir=tmp_path) is None
    assert list(tmp_path.iterdir()) == []


def test_repo_available_checks_package_json(tmp_path):
    repo = tmp_path / "open-design"
    repo.mkdir()
    assert repo_available(repo) is False

    (repo / "package.json").write_text("{}", encoding="utf-8")
    assert repo_available(repo) is True
