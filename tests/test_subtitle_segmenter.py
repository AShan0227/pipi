from rendering.subtitle_segmenter import (
    SubtitleSegmenterConfig,
    readability_issues,
    segment_subtitles,
    visible_len,
)


def test_segmenter_uses_word_timestamps_and_explains_reason():
    cues = segment_subtitles(
        script_text="OpenAI推出GPT-5.5-Cyber",
        word_timestamps=[
            {"word": "OpenAI", "start": 0.10, "end": 0.42},
            {"word": "推出", "start": 0.43, "end": 0.72},
            {"word": "GPT-5.5-Cyber", "start": 1.35, "end": 1.95},
        ],
        segment_start_ms=0,
        segment_duration_ms=2500,
        config=SubtitleSegmenterConfig(max_chars=10, pause_ms=300, min_event_ms=520),
        visual_context="video",
    )

    assert [cue.text for cue in cues] == ["OpenAI推出", "GPT-5.5-Cyber"]
    assert cues[0].start_ms == 100
    assert "word_timestamps" in cues[0].reason
    assert cues[0].cps > 0
    assert not readability_issues(cues, SubtitleSegmenterConfig(max_chars=10, min_event_ms=520))


def test_segmenter_shortens_screenshot_captions_and_avoids_orphans():
    cues = segment_subtitles(
        script_text="截图里真正重要的是OpenAI企业客户开始进入真实业务流程",
        word_timestamps=[],
        segment_start_ms=0,
        segment_duration_ms=3600,
        config=SubtitleSegmenterConfig(max_chars=10, pause_ms=300, min_event_ms=520),
        visual_context="screenshot",
    )

    assert cues
    assert all(visible_len(cue.text) <= 11 for cue in cues)
    assert all(visible_len(cue.text) >= 4 for cue in cues)
    assert all(cue.end_ms - cue.start_ms <= 1900 for cue in cues)
    assert not any(issue["type"] == "orphan" for issue in readability_issues(cues, SubtitleSegmenterConfig(max_chars=10)))


def test_segmenter_bridges_cap_gap_to_keep_voice_and_subtitle_continuous():
    words = [
        {"word": "所以", "start": 0.06, "end": 0.40},
        {"word": "问题来了", "start": 1.01, "end": 1.72},
        {"word": "OpenAI", "start": 2.33, "end": 2.76},
        {"word": "这次", "start": 2.80, "end": 3.13},
        {"word": "把停顿", "start": 3.16, "end": 3.69},
        {"word": "放到但是前面会比", "start": 3.72, "end": 5.17},
        {"word": "放到但是后面自然", "start": 5.57, "end": 6.65},
    ]

    cues = segment_subtitles(
        script_text="所以，问题来了，OpenAI这次把停顿放到但是前面会比放到但是后面自然。",
        word_timestamps=words,
        segment_start_ms=0,
        segment_duration_ms=7170,
        config=SubtitleSegmenterConfig(max_chars=10, min_event_ms=520, max_event_ms=2200),
    )

    assert cues
    bridged_idx = next(idx for idx, cue in enumerate(cues) if "gap_bridge" in cue.reason)
    assert cues[bridged_idx + 1].start_ms - cues[bridged_idx].end_ms <= 360
    assert not any(issue["type"] == "too_long_duration" for issue in readability_issues(cues, SubtitleSegmenterConfig(max_chars=10, max_event_ms=2200)))


def test_segmenter_never_extends_min_duration_past_next_cue_start():
    cues = segment_subtitles(
        script_text="成本压到每百万token几毛钱，所以OpenAI推出GPT-5.5-Cyber的字幕必须跟上语音",
        word_timestamps=[
            {"word": "成本压到", "start": 0.00, "end": 0.40},
            {"word": "每百万token", "start": 0.42, "end": 0.82},
            {"word": "几毛钱", "start": 0.84, "end": 1.10},
            {"word": "所以OpenAI", "start": 1.12, "end": 1.46},
            {"word": "推出GPT 5.5", "start": 3.70, "end": 3.93},
            {"word": "-Cyber的字幕", "start": 3.96, "end": 4.20},
            {"word": "必须跟上语音", "start": 4.24, "end": 4.72},
        ],
        segment_start_ms=0,
        segment_duration_ms=5000,
        config=SubtitleSegmenterConfig(max_chars=10, pause_ms=300, min_event_ms=520, max_event_ms=2200),
    )

    assert cues
    assert all(left.end_ms <= right.start_ms for left, right in zip(cues, cues[1:]))


def test_readability_allows_complete_short_money_phrase():
    cues = segment_subtitles(
        script_text="表面看，英伟达这次把推理成本压到每百万 token 几毛钱。",
        word_timestamps=[
            {"word": "表面看", "start": 0.06, "end": 0.50},
            {"word": "英伟达这次把", "start": 0.84, "end": 1.60},
            {"word": "推理成本压到每百万token", "start": 1.67, "end": 3.73},
            {"word": "几毛钱", "start": 4.01, "end": 4.58},
        ],
        segment_start_ms=0,
        segment_duration_ms=5064,
        config=SubtitleSegmenterConfig(max_chars=10, pause_ms=300, min_event_ms=520, max_event_ms=2200),
    )

    issues = readability_issues(cues, SubtitleSegmenterConfig(max_chars=10, min_event_ms=520))
    assert not any(issue["type"] == "orphan" and issue["text"] == "几毛钱" for issue in issues)
