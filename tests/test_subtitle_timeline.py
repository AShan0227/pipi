from pathlib import Path

import pysubs2

from core.state import PipiState, Script, Segment, Shot, Speaker, Storyboard, VoiceClip
from rendering import subtitle
from rendering.subtitle import (
    _alignment_language_for_clip,
    _chunk_caption_text,
    _script_caption_events_from_word_timings,
    _visible_len,
    _word_caption_events,
    build_ass_from_state,
    inter_segment_gap_seconds,
)
from rendering.timeline import _shots_by_segment


def test_ass_uses_voice_timeline_and_safe_mid_low_position(tmp_path: Path):
    seg_1 = Segment(
        seg_id="seg_1",
        order=1,
        purpose="hook",
        text="OpenAI 这次融资材料很长，字幕不能越界。",
        speaker=Speaker.NARRATOR,
    )
    missing_voice = Segment(
        seg_id="seg_2",
        order=2,
        purpose="skip",
        text="这个脚本段没有配音，不能推进字幕时间轴。",
        speaker=Speaker.NARRATOR,
    )
    seg_3 = Segment(
        seg_id="seg_3",
        order=3,
        purpose="detail",
        text="二十四秒到一分钟那种长时间空白，通常是字幕时间轴错位。",
        speaker=Speaker.NARRATOR,
    )
    state = PipiState(
        final_script=Script(
            topic_id="topic",
            title="title",
            hook="hook",
            segments=[seg_1, missing_voice, seg_3],
            outro="",
        ),
        storyboard=Storyboard(
            script_id="script",
            shots=[
                Shot(segment_id=seg_1.seg_id, order=1, duration=3.0, visual_engine="code_video"),
                Shot(segment_id=seg_3.seg_id, order=2, duration=4.0, visual_engine="code_video"),
            ],
        ),
        voice_clips=[
            VoiceClip(
                segment_id=seg_1.seg_id,
                speaker=Speaker.NARRATOR,
                text=seg_1.text,
                audio_path="/tmp/seg_1.wav",
                duration=3.0,
            ),
            VoiceClip(
                segment_id=seg_3.seg_id,
                speaker=Speaker.NARRATOR,
                text=seg_3.text,
                audio_path="/tmp/seg_3.wav",
                duration=4.0,
            ),
        ],
    )

    ass_path = build_ass_from_state(state, tmp_path / "subs.ass")
    subs = pysubs2.load(str(ass_path))

    assert subs.info["PlayResX"] == "1080"
    assert subs.info["PlayResY"] == "1920"
    assert subs.info["WrapStyle"] == "2"
    assert "default" not in subs.styles
    assert subs.styles["Default"].alignment == 5
    assert subs.styles["Default"].fontsize >= 84
    assert subs.styles["Default"].marginl >= 90
    assert subs.styles["Default"].marginr >= 90
    assert subs.events
    assert r"\pos(540,1440)" in subs.events[0].text
    assert "没有配音" not in "".join(event.plaintext for event in subs.events)

    max_gap_ms = max(
        (next_event.start - event.end for event, next_event in zip(subs.events, subs.events[1:])),
        default=0,
    )
    assert max_gap_ms <= 80
    assert subs.events[-1].end == 7080


def test_alignment_language_follows_voice_clip_language():
    zh = VoiceClip(segment_id="s1", speaker=Speaker.NARRATOR, text="中文", audio_path="/tmp/a.wav", duration=1, tts_language="zh")
    en = VoiceClip(segment_id="s2", speaker=Speaker.NARRATOR, text="English", audio_path="/tmp/b.wav", duration=1, tts_language="en")
    mixed = VoiceClip(segment_id="s3", speaker=Speaker.NARRATOR, text="OpenAI 发布", audio_path="/tmp/c.wav", duration=1, tts_language="mixed")

    assert _alignment_language_for_clip(zh, "auto_mixed") == "zh"
    assert _alignment_language_for_clip(en, "auto_mixed") == "en"
    assert _alignment_language_for_clip(mixed, "auto_mixed") is None


def test_ass_keeps_caption_styles_same_size_and_position(tmp_path: Path):
    seg_1 = Segment(
        seg_id="seg_1",
        order=1,
        purpose="hook",
        text="OpenAI 今天又放了一个大消息。",
        speaker=Speaker.NARRATOR,
        caption_style="fullscreen",
    )
    seg_2 = Segment(
        seg_id="seg_2",
        order=2,
        purpose="punchline",
        text="关键不是模型更聪明，而是产品开始进流程。",
        speaker=Speaker.NARRATOR,
        caption_style="golden_quote",
    )
    state = PipiState(
        final_script=Script(
            topic_id="topic",
            title="title",
            hook="hook",
            segments=[seg_1, seg_2],
            outro="",
        ),
        storyboard=Storyboard(
            script_id="script",
            shots=[
                Shot(segment_id=seg_1.seg_id, order=1, duration=2.0, visual_engine="freeze_frame"),
                Shot(segment_id=seg_2.seg_id, order=2, duration=2.0, visual_engine="reaction"),
            ],
        ),
        voice_clips=[
            VoiceClip(segment_id=seg_1.seg_id, speaker=Speaker.NARRATOR, text=seg_1.text, audio_path="/tmp/a.wav", duration=2.0),
            VoiceClip(segment_id=seg_2.seg_id, speaker=Speaker.NARRATOR, text=seg_2.text, audio_path="/tmp/b.wav", duration=2.0),
        ],
    )

    ass_path = build_ass_from_state(state, tmp_path / "styled.ass")
    subs = pysubs2.load(str(ass_path))

    assert "default" not in subs.styles
    assert subs.styles["fullscreen"].fontsize == subs.styles["Default"].fontsize
    assert subs.styles["golden_quote"].fontsize == subs.styles["Default"].fontsize
    assert subs.styles["fullscreen"].primarycolor == subs.styles["Default"].primarycolor
    assert subs.styles["golden_quote"].primarycolor == subs.styles["Default"].primarycolor
    assert subs.styles["old_p"].primarycolor != subs.styles["Default"].primarycolor
    assert subs.styles["xiao_pi"].primarycolor != subs.styles["Default"].primarycolor
    assert subs.styles["old_p"].primarycolor != subs.styles["xiao_pi"].primarycolor
    assert all(r"\pos(540,1440)" in event.text for event in subs.events)
    assert all(r"\1c" not in event.text for event in subs.events)
    assert all(r"\fscx112" not in event.text and r"\fscy112" not in event.text for event in subs.events)


def test_ass_moves_caption_into_layout_band(tmp_path: Path):
    seg = Segment(
        seg_id="seg_1",
        order=1,
        purpose="detail",
        text="字幕应该在主体视频和底部大标题之间。",
        speaker=Speaker.NARRATOR,
    )
    state = PipiState(
        config={"output": {"layout": {"enabled": True, "subtitle_y_ratio": 0.735}}},
        final_script=Script(
            topic_id="topic",
            title="title",
            hook="hook",
            segments=[seg],
            outro="",
        ),
        storyboard=Storyboard(
            script_id="script",
            shots=[Shot(segment_id=seg.seg_id, order=1, duration=2.0, visual_engine="image_motion")],
        ),
        voice_clips=[
            VoiceClip(segment_id=seg.seg_id, speaker=Speaker.NARRATOR, text=seg.text, audio_path="/tmp/a.wav", duration=2.0),
        ],
    )

    ass_path = build_ass_from_state(state, tmp_path / "layout.ass")
    subs = pysubs2.load(str(ass_path))

    assert subs.events
    assert r"\pos(540,1411)" in subs.events[0].text


def test_configured_inter_segment_gap_is_shared_by_subtitle_and_timeline(tmp_path: Path):
    seg_1 = Segment(seg_id="seg_1", order=1, purpose="setup", text="第一段字幕", speaker=Speaker.NARRATOR)
    seg_2 = Segment(seg_id="seg_2", order=2, purpose="evidence", text="第二段字幕", speaker=Speaker.NARRATOR)
    storyboard = Storyboard(
        script_id="script",
        shots=[
            Shot(segment_id=seg_1.seg_id, order=1, duration=1.0, visual_engine="image_motion"),
            Shot(segment_id=seg_2.seg_id, order=2, duration=1.0, visual_engine="image_motion"),
        ],
    )
    state = PipiState(
        config={"output": {"subtitles": {"inter_segment_gap_seconds": 0.12}}},
        final_script=Script(topic_id="topic", title="title", hook="hook", segments=[seg_1, seg_2], outro=""),
        storyboard=storyboard,
        voice_clips=[
            VoiceClip(segment_id=seg_1.seg_id, speaker=Speaker.NARRATOR, text=seg_1.text, audio_path="/tmp/a.wav", duration=1.0),
            VoiceClip(segment_id=seg_2.seg_id, speaker=Speaker.NARRATOR, text=seg_2.text, audio_path="/tmp/b.wav", duration=1.0),
        ],
    )

    ass_path = build_ass_from_state(state, tmp_path / "gap.ass")
    subs = pysubs2.load(str(ass_path))
    grouped = _shots_by_segment(storyboard)

    assert inter_segment_gap_seconds(state) == 0.12
    assert len(grouped[seg_1.seg_id]) == 1
    assert subs.events[1].start - subs.events[0].end == 120


def test_caption_chunker_keeps_domain_terms_and_chinese_phrases_together():
    chunks = _chunk_caption_text(
        "OpenAI推出GPT-5.5-Cyber，只给验证过的安全研究员用。Claude搞自我改进智能体。Anthropic和SpaceX签了50亿美元大单。",
        max_len=14,
    )

    assert any("GPT-5.5-Cyber" in chunk for chunk in chunks)
    assert "只给验证过的安全研究员用" in chunks
    assert any("自我改进智能体" in chunk for chunk in chunks)
    assert not any("GPT-5.5-" == chunk or "Cyber" == chunk for chunk in chunks)
    assert not any(chunk.endswith("安全研究") or chunk == "员用" for chunk in chunks)


def test_caption_chunker_prefers_semantic_breaks_over_hard_length():
    chunks = _chunk_caption_text(
        "所以结论：别再看模型参数了。接下来半年，谁先解决‘可信部署’——安全访问、自我评估、可控生成——谁才是赢家。但开源社区呢？",
        max_len=14,
    )

    assert any("别再看模型参数了".replace("。", "") in chunk for chunk in chunks)
    assert "谁先解决可信部署" in chunks
    assert any("谁才是赢家" in chunk for chunk in chunks)
    assert not any(chunk in {"赢", "家"} for chunk in chunks)


def test_caption_chunker_merges_short_orphan_fragments():
    chunks = _chunk_caption_text(
        "所以问题来了：你是站Anthropic这种10倍增长的能力派",
        max_len=10,
    )

    assert "这种10" not in chunks
    assert any("10倍增长" in chunk for chunk in chunks)


def test_caption_chunker_splits_run_together_english_titles():
    text = "Anthropicgrowing10xyearwhileeveryoneelseislayingoff10oftheirworkforce"
    chunks = _chunk_caption_text(text, max_len=10)

    assert not any("Anthropicgrowing" in chunk for chunk in chunks)
    assert all(_visible_len(chunk) <= 12 for chunk in chunks)
    assert any("Anthropic" in chunk for chunk in chunks)


def test_caption_chunker_keeps_repaired_source_titles_readable():
    chunks = _chunk_caption_text(
        "但这条来源也提醒我们：GPT 5.5 Arrives，DeepSeek V4 Drops，and the Compute War Intensifies",
        max_len=14,
    )

    assert not any("GPT5.5Arrives" in chunk for chunk in chunks)
    assert any("GPT 5.5 Arrives" in chunk for chunk in chunks)
    assert any("DeepSeek V4 Drops" in chunk for chunk in chunks)


def test_caption_chunker_splits_long_protected_english_phrase():
    chunks = _chunk_caption_text("看 Claude Code on your Phone 这个来源", max_len=11)

    assert all(_visible_len(chunk) <= 13 for chunk in chunks)
    assert any("Claude Code" in chunk or "Claude" in chunk for chunk in chunks)
    assert not any("Claude Code on your Phone" == chunk for chunk in chunks)
    assert all(not chunk.endswith(("Anthr", "Comput")) for chunk in chunks)


def test_caption_chunker_does_not_split_common_chinese_terms():
    chunks = _chunk_caption_text("注意，不是说模型能力一年强10倍", max_len=14)

    assert not any(chunk.endswith("模型能") for chunk in chunks)
    assert not any(chunk.startswith("力") for chunk in chunks)
    assert any("模型能力" in chunk for chunk in chunks)


def test_caption_chunker_keeps_short_video_sense_groups_readable():
    chunks = _chunk_caption_text(
        "AI真不是一个模型发布会，而是一次产品入口迁移。",
        max_len=10,
    )

    assert "AI真不是一" not in chunks
    assert "个模型发布会" not in chunks
    assert "一个模型发布会" in chunks
    assert any(chunk.startswith("而是一次产品入口") for chunk in chunks)


def test_caption_chunker_repairs_mixed_brand_and_particle_boundaries():
    chunks = _chunk_caption_text(
        "OpenAI和Google都在抢开发者入口，但Claude Code的故事更像基础设施。",
        max_len=10,
    )

    assert not any(chunk == "OpenAI" for chunk in chunks)
    assert not any(chunk.startswith(("和", "的")) for chunk in chunks)
    assert any("OpenAI和Google" in chunk for chunk in chunks)
    assert any("Claude Code的故事" in chunk for chunk in chunks)


def test_caption_chunker_keeps_shinning_style_academic_terms_together():
    chunks = _chunk_caption_text(
        "如果原文格式很复杂，翻译后也要尽量保留版式。PPT制作工具不是生成图片，而是生成能继续编辑的文档。",
        max_len=10,
    )

    assert not any(chunk.endswith("尽") or chunk.startswith("量") for chunk in chunks)
    assert any("尽量保留版式" in chunk for chunk in chunks)
    assert not any(chunk.endswith("能") or chunk.startswith("继续") for chunk in chunks)
    assert any("继续编辑" in chunk for chunk in chunks)
    assert all(_visible_len(chunk) <= 12 for chunk in chunks)


def test_caption_chunker_keeps_verb_zai_complements_together():
    chunks = _chunk_caption_text(
        "所以问题来了，为什么反复调用之后，字幕还是会断在奇怪的位置。",
        max_len=10,
    )

    assert "字幕还是会断" not in chunks
    assert "在奇怪的位置" not in chunks
    assert any("断在奇怪的位置" in chunk for chunk in chunks)


def test_caption_chunker_keeps_visual_position_phrases_together():
    cases = [
        "这段字幕会卡在画面边缘，看起来很不舒服。",
        "字幕应该放在视频外一点，不要挡住主体画面。",
    ]

    for text in cases:
        chunks = _chunk_caption_text(text, max_len=10)
        assert not any(chunk.endswith(("卡", "放")) for chunk in chunks)
        assert not any(chunk.startswith("在") for chunk in chunks)


def test_caption_chunker_repairs_contrast_marker_after_boundary_repair():
    chunks = _chunk_caption_text(
        "医疗AI团队这次不是简单更新，而是把口播做成完整段落。",
        max_len=10,
    )

    assert not any("简单更新而是" in chunk for chunk in chunks)
    assert any(chunk.startswith("而是") for chunk in chunks)
    assert any("做成完整段落" in chunk for chunk in chunks)


def test_caption_chunker_keeps_result_complements_with_objects():
    chunks = _chunk_caption_text(
        "Perplexity把搜索写成答案引擎，Google会被卡到广告模式里。",
        max_len=10,
    )

    assert not any(chunk == "Google" for chunk in chunks)
    assert not any(chunk.startswith("被") for chunk in chunks)
    assert any("写成答案引擎" in chunk for chunk in chunks)
    assert any("卡到广告模式里" in chunk for chunk in chunks)


def test_caption_chunker_avoids_weak_connector_line_starts():
    chunks = _chunk_caption_text(
        "这句如果被断成把AI和做成基础设施，就会很别扭。",
        max_len=10,
    )

    assert not any(chunk.startswith("和") for chunk in chunks)
    assert any(chunk.endswith("和") for chunk in chunks)
    assert any("做成基础设施" in chunk for chunk in chunks)


def test_caption_chunker_handles_danshi_as_content_not_connector():
    chunks = _chunk_caption_text(
        "你把停顿放到但是前面，会比放到但是后面自然。",
        max_len=10,
    )

    assert any("但是前面" in chunk for chunk in chunks)
    assert any("但是后面" in chunk for chunk in chunks)
    assert not any(chunk.endswith("放到") for chunk in chunks)


def test_caption_chunker_keeps_money_latency_and_business_units_together():
    chunks = _chunk_caption_text(
        "这家公司ARR到了2.4亿美元，但净留存率只有98%。SpaceX签了50亿美元大单，Anthropic的云成本也会跟着涨。",
        max_len=10,
    )

    assert any("2.4亿美元" in chunk for chunk in chunks)
    assert any("50亿美元" in chunk for chunk in chunks)
    assert not any(chunk == "亿美元" or chunk.startswith("亿美元") for chunk in chunks)
    assert any("云成本" in chunk for chunk in chunks)


def test_caption_chunker_repairs_common_chinese_word_boundaries_from_audit():
    chunks = _chunk_caption_text(
        "画面里已经有文字，字幕就不要再写成第二层标题。这个反派不是坏，而是被困在自己的执念里。",
        max_len=10,
    )

    assert not any(chunk.endswith("文") or chunk.startswith("字") for chunk in chunks)
    assert any("文字" in chunk for chunk in chunks)
    assert not any(chunk.endswith("自") or chunk.startswith("己") for chunk in chunks)
    assert any("自己的" in chunk for chunk in chunks)


def test_caption_chunker_repairs_common_word_boundaries_in_tight_screenshot_mode():
    chunks = _chunk_caption_text(
        "真正的信号是：模型发布开始从炫智商，转向算成本",
        max_len=9,
    )

    assert "模型发布开" not in chunks
    assert "始从炫智商" not in chunks
    assert any("开始" in chunk for chunk in chunks)
    assert any("转向" in chunk for chunk in chunks)


def test_word_caption_events_keep_english_word_spaces():
    words = [
        {"word": "Anthropic", "start": 0.0, "end": 0.22},
        {"word": "growing", "start": 0.23, "end": 0.42},
        {"word": "10x", "start": 0.43, "end": 0.58},
        {"word": "year", "start": 0.59, "end": 0.74},
        {"word": "while", "start": 0.75, "end": 0.9},
        {"word": "everyone", "start": 0.91, "end": 1.12},
    ]

    events = _word_caption_events(
        words,
        segment_start_ms=0,
        segment_duration_ms=1800,
        max_len=10,
        pause_ms=360,
    )

    texts = [text for _start, _end, text in events]
    assert texts
    assert not any("Anthropicgrowing" in text for text in texts)
    assert all(_visible_len(text) <= 12 for text in texts)


def test_word_caption_events_follow_real_speech_pauses():
    events = _word_caption_events(
        [
            {"word": "OpenAI", "start": 0.10, "end": 0.42},
            {"word": "推出", "start": 0.43, "end": 0.72},
            {"word": "GPT-5.5-Cyber", "start": 1.35, "end": 1.95},
            {"word": "安全研究员", "start": 1.98, "end": 2.40},
        ],
        segment_start_ms=1000,
        segment_duration_ms=4000,
        max_len=10,
        pause_ms=360,
    )

    assert events[0][0] == 1100
    assert events[0][2] == "OpenAI推出"
    assert events[1][0] == 2350
    assert events[1][2] == "GPT-5.5-Cyber"
    assert events[2][2] == "安全研究员"


def test_ass_uses_word_timestamps_when_enabled(tmp_path: Path, monkeypatch):
    seg = Segment(
        seg_id="seg_1",
        order=1,
        purpose="detail",
        text="OpenAI推出GPT-5.5-Cyber",
        speaker=Speaker.NARRATOR,
    )
    state = PipiState(
        config={"output": {"subtitles": {"word_timestamps": True, "max_chars": 10, "pause_ms": 360}}},
        final_script=Script(topic_id="topic", title="title", hook="hook", segments=[seg], outro=""),
        storyboard=Storyboard(
            script_id="script",
            shots=[Shot(segment_id=seg.seg_id, order=1, duration=2.5, visual_engine="image_motion")],
        ),
        voice_clips=[
            VoiceClip(segment_id=seg.seg_id, speaker=Speaker.NARRATOR, text=seg.text, audio_path="/tmp/a.wav", duration=2.5),
        ],
    )
    monkeypatch.setattr(
        subtitle,
        "_word_timestamps_whisper",
        lambda *args, **kwargs: [
            {"word": "OpenAI", "start": 0.10, "end": 0.42},
            {"word": "推出", "start": 0.43, "end": 0.72},
            {"word": "GPT-5.5-Cyber", "start": 1.35, "end": 1.95},
        ],
    )

    ass_path = build_ass_from_state(state, tmp_path / "word.ass")
    subs = pysubs2.load(str(ass_path))

    assert subs.events[0].start == 100
    assert subs.events[0].plaintext == "OpenAI推出"
    assert subs.events[1].start == 1350
    assert subs.events[1].plaintext == "GPT-5.5-Cyber"
    assert state.decisions[-1].chosen["word_timestamp_segments"] == 1


def test_ass_reuses_cached_voice_word_timestamps(tmp_path: Path, monkeypatch):
    seg = Segment(
        seg_id="seg_1",
        order=1,
        purpose="detail",
        text="OpenAI真正卖的是工作流入口",
        speaker=Speaker.NARRATOR,
    )
    cached_words = [
        {"word": "OpenAI", "start": 0.08, "end": 0.32},
        {"word": "真正", "start": 0.33, "end": 0.58},
        {"word": "卖的", "start": 0.59, "end": 0.82},
        {"word": "是", "start": 0.83, "end": 0.96},
        {"word": "工作流入口", "start": 1.10, "end": 1.72},
    ]
    state = PipiState(
        config={"output": {"subtitles": {"word_timestamps": True, "max_chars": 10, "pause_ms": 300}}},
        final_script=Script(topic_id="topic", title="title", hook="hook", segments=[seg], outro=""),
        storyboard=Storyboard(
            script_id="script",
            shots=[Shot(segment_id=seg.seg_id, order=1, duration=2.0, visual_engine="broll")],
        ),
        voice_clips=[
            VoiceClip(
                segment_id=seg.seg_id,
                speaker=Speaker.NARRATOR,
                text=seg.text,
                audio_path="/tmp/a.wav",
                duration=2.0,
                word_timestamps=cached_words,
            ),
        ],
    )

    def fail_if_called(*args, **kwargs):
        raise AssertionError("cached word timestamps should avoid whisper")

    monkeypatch.setattr(subtitle, "_word_timestamps_whisper", fail_if_called)
    ass_path = build_ass_from_state(state, tmp_path / "cached.ass")
    subs = pysubs2.load(str(ass_path))

    assert subs.events
    assert state.decisions[-1].chosen["cached_word_timestamp_segments"] == 1
    assert state.voice_clips[0].word_timestamps == cached_words


def test_script_caption_timing_rebalances_implausibly_short_windows():
    events = _script_caption_events_from_word_timings(
        "注意，这不是公开审计财报。它更像一个标题级信号。",
        [
            (0, 520, "注意"),
            (700, 3400, "它更像一个标题级信号"),
        ],
        segment_start_ms=0,
        segment_duration_ms=4200,
        max_len=14,
        min_event_ms=520,
    )

    assert events
    first = events[0]
    assert first[2] == "注意这不是公开审计财报"
    assert first[1] - first[0] > 900


def test_script_caption_timing_repairs_word_boundary_after_word_timestamps():
    events = _script_caption_events_from_word_timings(
        "走审批每一步都在反复调用模型",
        [
            (0, 700, "走审批"),
            (700, 1420, "每一步"),
            (1420, 1980, "都在反"),
            (1980, 2500, "复调用模型"),
        ],
        segment_start_ms=0,
        segment_duration_ms=2600,
        max_len=10,
        min_event_ms=520,
    )

    texts = [event[2] for event in events]
    assert "复调用模型" not in texts
    assert any("反复调用模型" in text for text in texts)


def test_caption_chunker_keeps_short_lead_in_with_not_phrase():
    chunks = _chunk_caption_text("注意这不是说每家公司都能省出同样的钱", max_len=10)

    assert "注意这" not in chunks
    assert "不是说每家公司都能" not in chunks
    assert any(chunk.startswith("注意这不是说") for chunk in chunks)


def test_caption_chunker_splits_contrast_marker_without_breaking_press_event():
    chunks = _chunk_caption_text(
        "下一轮赢家，可能，不是最会开发布会的那家，而是最会把AI做成基础设施的那家",
        max_len=10,
    )

    assert "会的那家而是最会把AI" not in chunks
    assert any("发布会" in chunk for chunk in chunks)
    assert any(chunk.startswith("而是") for chunk in chunks)


def test_caption_chunker_respects_chinese_sense_groups():
    chunks = _chunk_caption_text("我们提出了一种基于注意力机制的方法", max_len=10)

    assert chunks == ["我们提出了一种", "基于注意力机制的方法"]
    assert not any(chunk.endswith("基于") for chunk in chunks)
    assert not any(chunk.startswith("注意力") for chunk in chunks)


def test_caption_chunker_prefers_condition_clause_boundary():
    chunks = _chunk_caption_text("如果训练数据不足模型就容易过拟合", max_len=10)

    assert chunks == ["如果训练数据不足", "模型就容易过拟合"]
    assert not any(chunk.endswith("训练数据") for chunk in chunks)
    assert not any(chunk.startswith("不足") for chunk in chunks)


def test_caption_chunker_repairs_pressure_test_bad_boundaries():
    chunks = _chunk_caption_text(
        "所以问题来了，企业客户为什么会把37,671次对比交给产品入口，而不是只讲模型参数。",
        max_len=10,
    )

    assert not any(chunk.endswith("为什") or chunk.startswith("么") for chunk in chunks)
    assert not any(chunk in {"37", "671次"} for chunk in chunks)
    assert any("为什么" in chunk for chunk in chunks)
    assert any("37671次" in chunk or "37,671次" in chunk for chunk in chunks)


def test_caption_chunker_keeps_short_closing_phrases_from_becoming_orphans():
    chunks = _chunk_caption_text(
        "Anthropic不是简单更新，而是把10倍增长放到新的判断框架里。这一段必须和画面对上，否则观众会立刻出戏。",
        max_len=10,
    )

    assert not any(chunk == "刻出戏" for chunk in chunks)
    assert any("判断框架" in chunk for chunk in chunks)
    assert any("画面对上" in chunk for chunk in chunks)
    assert any("立刻出戏" in chunk for chunk in chunks)


def test_caption_chunker_moves_leading_location_phrase_back_to_subject():
    chunks = _chunk_caption_text(
        "开发者社区在现金流上踩了刹车，这句话断在奇怪的位置就会影响口播和字幕对齐。",
        max_len=10,
    )

    assert not any(chunk.startswith("在现金流上") for chunk in chunks)
    assert any("开发者社区在现金流上" in chunk for chunk in chunks)
    assert any("影响口播和字幕对齐" in chunk for chunk in chunks)


def test_caption_chunker_keeps_parallel_english_brand_names_together():
    chunks = _chunk_caption_text(
        "DeepSeek让Google和Microsoft同时下场，不是说它马上赢，而是说它已经把成本压力推给了对手。",
        max_len=10,
    )

    assert not any(chunk.startswith("和Microsoft") for chunk in chunks)
    assert any("Google和Microsoft" in chunk for chunk in chunks)


def test_caption_chunker_keeps_cloud_product_brand_phrase_together():
    chunks = _chunk_caption_text(
        "GCP Vertex AI这次有50B参数，但真正的问题不是热度而是交付。",
        max_len=10,
    )

    assert any("GCP Vertex AI" in chunk for chunk in chunks)
    assert not any(chunk == "AI这次有50B参数" for chunk in chunks)


def test_caption_chunker_merges_short_lead_in_before_long_brand():
    chunks = _chunk_caption_text(
        "今天先看GCP Vertex AI，Nvidia把推理成本压到一半。",
        max_len=10,
    )

    assert "今天先" not in chunks
    assert any(chunk.startswith("今天先看GCP Vertex AI") for chunk in chunks)


def test_caption_chunker_handles_literal_danshi_field_name():
    chunks = _chunk_caption_text("但是这个词在这里是字段名不是转折词", max_len=10)

    assert not any(chunk.startswith("是字段名") for chunk in chunks)
    assert any("但是这个词" in chunk for chunk in chunks)
    assert any("在这里" in chunk for chunk in chunks)


def test_caption_chunker_keeps_real_mixed_ai_topic_terms_together():
    chunks = _chunk_caption_text(
        "第一层信号，OpenAI for Singapore。OpenAI提到Content Credentials、SynthID和验证工具。",
        max_len=10,
    )

    assert any("OpenAI for Singapore" in chunk for chunk in chunks)
    assert any("Content Credentials" in chunk for chunk in chunks)
    assert not any(chunk.startswith("Singapore") for chunk in chunks)
    assert not any(chunk == "Credentials" for chunk in chunks)


def test_caption_chunker_keeps_real_model_release_phrase_together():
    chunks = _chunk_caption_text(
        "表面是Gemini 3.5 Flash刷屏，再把Qwen 3.7和Cursor Composer 2.5放回来。",
        max_len=10,
    )

    assert any("Gemini 3.5 Flash" in chunk for chunk in chunks)
    assert any("Qwen 3.7" in chunk for chunk in chunks)
    assert any("Cursor Composer 2.5" in chunk for chunk in chunks)
    assert not any(chunk.startswith("Flash") for chunk in chunks)


def test_caption_chunker_handles_real_date_regression_phrases():
    chunks = _chunk_caption_text("DeepSeek 新模型把推理成本打下来，但企业客户问的是 API 稳定性。", max_len=10)

    assert any("稳定性" in chunk for chunk in chunks)
    assert not any(chunk == "稳定性" for chunk in chunks)

    chunks = _chunk_caption_text("再往底层看，AWS和Hugging Face发的是foundation model buildingblocks", max_len=10)
    assert any("Hugging Face" in chunk for chunk in chunks)
    assert not any(chunk.startswith("Face") for chunk in chunks)

    chunks = _chunk_caption_text("这说明模型战场在下沉。遥感、气候、地理数据，不满足于通用 LLM 套壳了", max_len=10)
    assert not any(chunk == "套壳了" for chunk in chunks)

    chunks = _chunk_caption_text("强化学习到底把模型往哪儿推", max_len=10)
    assert chunks == ["强化学习到底", "把模型往哪儿推"]


def test_script_caption_events_do_not_drop_protected_middle_terms():
    script = "表面看20260519 AI大事里，promptfoo GitHub trending，这次把网页滚动放进主窗口但不能遮住字幕"
    timing_windows = [
        (60, 995, "表面看20260519"),
        (995, 1795, "AI大事里"),
        (2270, 2790, "promptfoo"),
        (2765, 3365, "GitHub trending"),
        (3840, 5045, "这次把网页滚动放进"),
        (5045, 6425, "主窗口但不能遮住字幕"),
    ]

    events = _script_caption_events_from_word_timings(
        script,
        timing_windows,
        segment_start_ms=0,
        segment_duration_ms=6600,
        max_len=10,
        min_event_ms=520,
    )

    event_text = "".join(text.replace(" ", "") for *_timing, text in events)
    assert "GitHubtrending" in event_text
