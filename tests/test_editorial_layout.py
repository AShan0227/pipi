from pathlib import Path

from core.state import PipiState, Script, Segment, Shot, Speaker, Storyboard, VoiceClip
from rendering import layout


def test_layout_enabled_only_for_portrait_config():
    state = PipiState(
        config={"output": {"layout": {"enabled": True, "preset": "frontier"}}},
        target_aspect="portrait",
    )

    assert layout.is_layout_enabled(state)
    assert layout.subtitle_y_ratio(state, 0.75) == 0.75

    state.target_aspect = "landscape"
    assert not layout.is_layout_enabled(state)


def test_layout_uses_fixed_pipi_podcast_logo():
    state = PipiState(
        config={"output": {"layout": {"enabled": True, "logo_text": "不要用这个"}}},
        brand={"channel_name": "Other Brand"},
    )

    assert layout.LOGO_TEXT == "PIPI 播客"
    assert layout_config_label_for_test(state) == "PIPI 播客"


def layout_config_label_for_test(state: PipiState) -> str:
    return layout.LOGO_TEXT


def test_draw_bottom_title_creates_template_png(tmp_path: Path):
    seg = Segment(order=1, purpose="hook", text="三条 AI 新闻，一个信号！")
    state = PipiState(
        brand={"channel_name": "Pipi"},
        final_script=Script(
            topic_id="topic",
            title="AI 正在从参数竞赛转向可信流程",
            hook=seg.text,
            segments=[seg],
            outro="",
        ),
        storyboard=Storyboard(
            script_id="script",
            shots=[Shot(segment_id=seg.seg_id, order=1, duration=2.0, visual_engine="freeze_frame")],
        ),
    )

    out = tmp_path / "title.png"
    layout._draw_bottom_title(state, out, width=1080, height=360)

    assert out.exists()
    assert out.stat().st_size > 1000


def test_bottom_title_uses_refined_core_summary_not_truncated_script_title():
    state = PipiState(
        final_script=Script(
            topic_id="topic",
            title="AI 行业冰火两重天：Anthropic 10倍增长 vs信任危机",
            hook="Anthropic一年翻10倍！",
            segments=[
                Segment(order=1, purpose="hook", text="Anthropic一年翻10倍！"),
                Segment(
                    order=2,
                    purpose="opinion",
                    text="所以问题来了。模型迭代再快，用户不敢用就是白搭。Anthropic增长10倍，说明信任能换来增长。",
                ),
            ],
            outro="",
        ),
    )

    assert layout._best_title(state) == "AI增长的分水岭，是信任"


def test_bottom_title_condenses_reliability_battle_summary():
    state = PipiState(
        story_package={"title": "5月9日 AI圈速览：模型大战是假象，可靠性才是真战场"},
    )

    assert layout._best_title(state) == "可靠性才是真战场"


def test_bottom_title_prefers_whole_video_title_over_long_package_sentence():
    state = PipiState(
        story_package={"title": "真正原因更尴尬：它只是没见过一定时batchjob"},
        final_script=Script(
            topic_id="topic",
            title="5月9日AI最吓人的不是新模型，是Agent开始动生产系统",
            hook="5月9日AI圈最吓人的！",
            segments=[],
            outro="",
        ),
    )

    assert layout._best_title(state) == "Agent开始动生产系统"


def test_bottom_title_drops_metric_noise_from_story_package():
    state = PipiState(
        story_package={
            "title": "AI行业最分裂的一天：Anthropic狂飙10倍，Meta员工却在痛苦",
            "core_conflict": "一边是 Anthropic 10x 增长，另一边是 Meta 员工因 AI 转型而痛苦，关键数字是NYT 报道 HN 热度: 413points",
        },
    )

    assert layout._best_title(state) == "AI行业冰火两重天"


def test_clean_title_text_removes_hn_points_tail():
    text = "泡沫与真实价值并存，关键数字是NYT 报道 HN 热度: 413points"

    assert layout._clean_title_text(text) == "泡沫与真实价值并存"


def test_title_fitter_keeps_complete_short_summary():
    from PIL import Image, ImageDraw

    image = Image.new("RGBA", (1080, 360), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    title = "Agent上生产前，先做混沌测试"

    _font, lines, _line_step = layout._fit_title(title, draw, 920, 250, max_lines=4)

    assert "".join(lines) == title
    assert _font.size <= 78
    assert _line_step <= int(_font.size * 1.08)


def test_title_fitter_splits_overwide_english_token_inside_safe_width():
    from PIL import Image, ImageDraw

    image = Image.new("RGBA", (1080, 360), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    title = "看ClaudeCodeonyourPhone这个来源为什么重要"

    font, lines, line_step = layout._fit_title(title, draw, 520, 190, max_lines=4)

    assert len(lines) <= 4
    assert len(lines) * line_step <= 190
    assert all(layout._text_w(line, font, draw) <= 520 for line in lines)


def test_segment_title_timeline_switches_bottom_title_by_voice_segments():
    first = Segment(order=1, purpose="hook", text="今天 AI 圈有个反常信号")
    second = Segment(order=2, purpose="evidence", text="Anthropic 增长很快，但 Meta 员工正在痛苦适应")
    third = Segment(order=3, purpose="takeaway", text="真正的信号是 AI 行业开始分化")
    state = PipiState(
        final_script=Script(
            topic_id="topic",
            title="AI行业分裂：增长和痛苦同台",
            hook=first.text,
            segments=[first, second, third],
            outro="",
        ),
        voice_clips=[
            VoiceClip(segment_id=first.seg_id, speaker=Speaker.NARRATOR, text=first.text, audio_path="a.wav", duration=2.0),
            VoiceClip(segment_id=second.seg_id, speaker=Speaker.NARRATOR, text=second.text, audio_path="b.wav", duration=3.0),
            VoiceClip(segment_id=third.seg_id, speaker=Speaker.NARRATOR, text=third.text, audio_path="c.wav", duration=2.5),
        ],
    )

    rows = layout._segment_title_timeline(state, 8.0)

    assert len(rows) == 3
    assert rows[0]["start"] == 0.0
    assert rows[-1]["end"] == 8.0
    assert len({row["title"] for row in rows}) >= 2
    assert any("分化" in str(row["title"]) for row in rows)


def test_draw_dynamic_title_overlay_creates_transparent_title_png(tmp_path: Path):
    state = PipiState(
        brand={"channel_name": "Pipi"},
        final_script=Script(
            topic_id="topic",
            title="AI增长的分水岭，是信任",
            hook="钩子",
            segments=[Segment(order=1, purpose="hook", text="钩子")],
            outro="",
        ),
    )
    rects = layout._layout_rects({"title_height": 430, "main_y": 142, "main_x": 46, "main_height": 1060}, 1080, 1920)
    out = tmp_path / "dynamic_title.png"

    layout._draw_dynamic_title_overlay(
        state,
        out,
        title="真正的信号是信任",
        width=1080,
        height=1920,
        rects=rects,
    )

    assert out.exists()
    assert out.stat().st_size > 1000


def test_layout_defaults_to_static_whole_video_title(tmp_path: Path):
    state = PipiState(
        config={"output": {"layout": {"enabled": True, "preset": "frontier"}}},
        target_aspect="portrait",
        final_script=Script(
            topic_id="topic",
            title="AI增长的分水岭，是信任",
            hook="钩子",
            segments=[Segment(order=1, purpose="hook", text="钩子")],
            outro="",
        ),
    )

    assert layout.layout_config(state).get("dynamic_segment_title") is None


def test_main_window_filter_fills_the_show_window_like_the_reference():
    rects = {"main_w": 988, "main_h": 1064}

    vf = layout._main_window_filter(rects)

    assert "force_original_aspect_ratio=increase" in vf
    assert "crop=988:1064" in vf
    assert "split=2" not in vf


def test_segment_title_compresses_source_sentence_into_hook():
    state = PipiState()
    seg = Segment(
        order=1,
        purpose="evidence",
        text="VentureBeat今天报道了一种叫基于意图的混沌测试的新方法，听起来像噱头。",
    )

    assert layout._segment_title_text(state, seg) == "Agent先过混沌测试"
