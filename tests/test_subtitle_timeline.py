from pathlib import Path

import pysubs2

from core.state import PipiState, Script, Segment, Shot, Speaker, Storyboard, VoiceClip
from rendering import subtitle
from rendering.subtitle import (
    _chunk_caption_text,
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
    assert subs.styles["Default"].fontsize >= 90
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
