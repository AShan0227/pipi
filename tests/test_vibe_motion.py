from core.state import PipiState, Shot
from expression.visual.vibe_motion import build_vibe_motion_spec


def test_vibe_motion_builds_remotion_explainer_spec():
    state = PipiState(config={"visual_generation": {"vibe_motion": {"enabled": True}}})
    shot = Shot(
        segment_id="seg_hook",
        order=1,
        duration=5,
        visual_engine="vibe_motion",
        visual_prompt='{"title":"Seedance短板","steps":["脚本","对象","时间轴","本地渲染"],"keywords":["结构化","可调参","不烧token"]}',
    )

    spec = build_vibe_motion_spec(shot, state)

    assert spec.style_package == "vibe_motion_explainer"
    assert spec.component == "tech_hud"
    assert spec.preset == "process_steps"
    assert spec.source_asset.title == "Seedance短板"
    assert [layer.text for layer in spec.asset_layers if layer.type == "node"][:4] == ["脚本", "对象", "时间轴", "本地渲染"]
    assert all(len(layer.text) <= 16 for layer in spec.asset_layers if layer.type in {"headline", "node", "keyword"})
