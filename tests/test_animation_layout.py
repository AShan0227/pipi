from expression.visual.animation import (
    _bar_label_font,
    _clean_anim_title,
    _clean_label,
    _counter_font_size,
    _parse_data,
    _timeline_event_font,
    _wrap_bar_label,
    _wrap_compare_label,
    _wrap_timeline_text,
)


def test_counter_font_size_shrinks_long_numbers_to_fit_pipi_frame():
    assert _counter_font_size("89,000次", width=1080) <= 138
    assert _counter_font_size("137,671次", width=1080) <= 138
    assert _counter_font_size("137,671次", width=1080) >= 82


def test_compare_label_wraps_mixed_product_and_chinese_text():
    assert _wrap_compare_label("UniPool随机路由") == "UniPool\n随机路由"
    assert "\n" in _wrap_compare_label("非常长的中文对比标签")


def test_bar_labels_wrap_and_shrink_for_safe_frame():
    assert "\n" in _wrap_bar_label("TerminalBench-Google官方")
    assert _bar_label_font(["TerminalBench-Google官方", "Junie CLI"]) <= 22


def test_process_animation_data_keeps_list_shape_for_timeline_renderer():
    data = _parse_data('{"chart":"process","data":["视频生成","闪烁 bug","定位修复"],"title":"修复链路"}')

    assert data["chart"] == "process"
    assert isinstance(data["data"], list)


def test_timeline_labels_wrap_before_they_hit_frame_edge():
    wrapped = _wrap_timeline_text("Claude Code / OpenClaw / observability agent", max_chars=20)

    assert "\n" in wrapped
    assert _timeline_event_font(["Claude Code / OpenClaw / observability agent"]) <= 28


def test_animation_labels_are_localized_and_title_leadin_removed():
    assert _clean_label("Government adoption") == "政府采用"
    assert _clean_label("awesome-ChatGPT-repos") == "ChatGPT\nRepos"
    assert _clean_anim_title("先看：开发者判断框架") == "开发者判断框架"


def test_animation_title_cleans_slashy_date_metric_noise():
    assert _clean_anim_title("5 / 月 / 13 / 日 / AI / 热门仓库 stars…") == "5月13日 AI热门仓库"
