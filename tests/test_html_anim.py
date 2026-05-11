from core.visual_spec import dump_visual_spec, parse_visual_spec
from expression.visual.html_anim import _legacy_visual_spec, build_visual_spec_html


def test_build_visual_spec_html_contains_canvas_and_safe_payload():
    raw = dump_visual_spec(
        "data_card",
        kicker="本地动画",
        title="VisualSpec 本地模板",
        metrics={"素材片段": "12"},
        items=["HTML/Canvas", "本地录帧", "ffmpeg 合成"],
    )
    spec = parse_visual_spec(raw)

    html = build_visual_spec_html(spec, width=1080, height=1920, brand={})

    assert '<canvas id="stage"' in html
    assert "window.setProgress" in html
    assert "VisualSpec 本地模板" in html
    assert "ffmpeg 合成" in html


def test_build_visual_spec_html_supports_material_gap_bridge_template():
    raw = dump_visual_spec(
        "material_gap_card",
        kicker="转场补位",
        title="缺素材先承接",
        subtitle="二次补抓之后再替换真实素材",
        items=["资料缺口", "二次补抓", "导演重排"],
    )
    spec = parse_visual_spec(raw)

    html = build_visual_spec_html(spec, width=1080, height=1920, brand={})

    assert "drawBridge" in html
    assert "material_gap_card" not in html
    assert "转场补位" not in html
    assert "资料缺口" not in html
    assert "二次补抓" not in html
    assert "导演重排" not in html
    assert "信息补充" in html


def test_bridge_template_rejects_full_narration_text():
    long_line = "但今天真正的信号是：AI行业从谁能做出最强模型进入谁能把模型塞进业务里赚钱。"
    raw = dump_visual_spec(
        "process_card",
        kicker="我的判断",
        title=long_line,
        subtitle="这一句的重点",
        items=[long_line, "这一句的重点"],
    )
    spec = parse_visual_spec(raw)

    html = build_visual_spec_html(spec, width=1080, height=1920, brand={})

    assert "但今天真正的信号" not in html
    assert "这一句的重点" not in html
    assert "谁能做出最强模型" not in html
    assert "换个角度看" in html


def test_legacy_html_anim_prompt_is_converted_to_visual_spec():
    spec = _legacy_visual_spec(
        '{"kind":"process_card","title":"AI 安全清单","steps":["检查监控阈值","设置回滚策略"]}'
    )

    assert spec is not None
    assert spec.component == "process_card"
    assert spec.title == "AI 安全清单"
    assert spec.items == ["检查监控阈值", "设置回滚策略"]


def test_legacy_template_prompt_is_converted_to_visual_spec():
    spec = _legacy_visual_spec(
        '{"schema":"pipi.v1","template":"compare_matrix","title":"追平 Benchmark ≠ 追平系统",'
        '"columns":["模型分数","系统能力"],'
        '"rows":[["回答更强","工具链"],["跑分接近","部署能力"]]}'
    )

    assert spec is not None
    assert spec.component == "compare_card"
    assert spec.title == "追平 Benchmark ≠ 追平系统"
    assert spec.items == [["回答更强", "工具链"], ["跑分接近", "部署能力"]]
