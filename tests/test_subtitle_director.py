from rendering.subtitle_director import build_subtitle_cues, subtitle_hard_issues
from rendering.subtitle_segmenter import SubtitleCue, SubtitleSegmenterConfig
from rendering.subtitle_terms import compact_for_compare, normalize_ai_terms, protected_terms_in_text


def test_ai_term_normalizer_is_shared_by_voice_and_subtitle_layers():
    text = "promptfoo Git Hubtrending 提到 Gemini3.5Flash 和 Chain-of-T hought"

    normalized = normalize_ai_terms(text)

    assert "GitHub trending" in normalized
    assert "Gemini 3.5 Flash" in normalized
    assert "Chain-of-Thought" in normalized
    assert protected_terms_in_text(normalized)[:3]


def test_director_keeps_protected_mixed_terms_and_full_text_coverage():
    script = "表面看20260519 AI大事里，promptfoo GitHub trending，这次把网页滚动放进主窗口但不能遮住字幕"
    words = [
        {"word": "表面看20260519", "start": 0.06, "end": 0.96},
        {"word": "AI大事里", "start": 0.99, "end": 1.65},
        {"word": "promptfoo", "start": 2.27, "end": 2.73},
        {"word": "GitHub trending", "start": 2.76, "end": 3.22},
        {"word": "这次把网页滚动放进", "start": 3.84, "end": 5.01},
        {"word": "主窗口但不能遮住字幕", "start": 5.04, "end": 6.28},
    ]

    result = build_subtitle_cues(
        script_text=script,
        word_timestamps=words,
        segment_start_ms=0,
        segment_duration_ms=6600,
        config=SubtitleSegmenterConfig(max_chars=10, pause_ms=300, min_event_ms=520),
        visual_context="screenshot",
    )

    assert result.passed
    assert result.issues == []
    assert any("GitHub trending" in cue.text for cue in result.cues)
    assert compact_for_compare(script) == "".join(compact_for_compare(cue.text) for cue in result.cues)


def test_director_hard_gate_catches_dropped_or_split_terms():
    cues = [
        SubtitleCue("表面看20260519", 0, 800, "test", 8.0),
        SubtitleCue("promptfoo这次把网页", 900, 1600, "test", 8.0),
    ]

    issues = subtitle_hard_issues(
        script_text="表面看20260519 AI大事里，promptfoo GitHub trending，这次把网页滚动放进主窗口",
        cues=cues,
        config=SubtitleSegmenterConfig(max_chars=10),
    )

    issue_types = {issue.type for issue in issues}
    assert "text_coverage" in issue_types
    assert "protected_term_split" in issue_types
