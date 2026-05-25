import itertools
import re

from core.segment_alignment import build_script_action_units, phrase_pace_tts_text
from core.state import PipiState, Script, Segment, Speaker, VoiceClip
from expression.voice.preprocess import for_subtitle, for_tts
from rendering.subtitle import (
    _caption_tokens,
    _script_caption_events_from_word_timings,
    _strip_caption_output_punctuation,
    _visible_len,
)
from rendering.subtitle_segmenter import SubtitleSegmenterConfig, readability_issues, segment_subtitles


def _stress_texts() -> list[str]:
    subjects = [
        "OpenAI", "Google", "DeepSeek", "Claude Code", "Perplexity", "Nvidia",
        "SpaceX", "Anthropic", "字幕模块", "剪辑系统", "医疗AI团队", "自动驾驶模型",
    ]
    actions = [
        "不是简单更新而是把真实素材放到时间线上",
        "把搜索写成答案引擎Google会被卡到广告模式里",
        "把停顿放到但是前面会比放到但是后面自然",
        "把推理成本压到每百万token几毛钱",
        "ARR到了2.4亿美元但净留存率只有98%",
        "把网页滚动放进主窗口",
        "把镜头切成半截动作然后声音和字幕对不上",
        "不是生成图片而是生成能继续编辑的文档",
    ]
    starts = ["所以问题来了", "表面看", "但真正的问题是", "如果你认真看", "先看真实来源", "最后记住"]
    texts = [
        f"{start}，{subject}这次{action}。"
        for start, subject, action in itertools.product(starts, subjects, actions)
    ][:320]
    texts.extend([
        "Google DeepMind and Microsoft test LLM safety, but OpenAI keeps Google readable.",
        "Nvidia reports 50B tokens and 1.2T parameters, while ARR hits 2.4B dollars.",
        "你把停顿放到但是前面，会比放到但是后面自然。",
        "DeepSeek V4 Drops这件事，不该被写成又一次参数大战。",
        "所以问题来了，企业客户为什么会把37,671次对比交给产品入口，而不是只讲模型参数。",
        "Anthropic不是简单更新，而是把10倍增长放到新的判断框架里。这一段必须和画面对上，否则观众会立刻出戏。",
    ])
    return texts


def _stress_texts_500() -> list[str]:
    subjects = [
        "OpenAI", "Google DeepMind", "Claude Code", "GPT-5.5-Cyber", "DeepSeek V4 Drops",
        "GCP Vertex AI", "Azure OpenAI", "huggingface/transformers", "openai/codex",
        "PIPI字幕模块", "FunASR精修模式", "stable-ts时间轴", "WhisperX强制对齐",
        "医疗AI团队", "自动驾驶模型", "金融智能体", "开源社区", "企业客户",
        "模型发布会", "开发者入口",
    ]
    actions = [
        "不是简单更新而是把真实素材放到时间线上",
        "虽然参数更大但是产品入口没有真正迁移",
        "如果词级时间戳漏掉首词就会让字幕晚半拍",
        "把搜索写成答案引擎Google会被卡到广告模式里",
        "把停顿放到但是前面会比放到但是后面自然",
        "把推理成本压到每百万token几毛钱",
        "ARR到了2.4亿美元但净留存率只有98%",
        "把37,671次对比交给产品入口而不是只讲模型参数",
        "把网页滚动放进主窗口但不能遮住字幕",
        "把镜头切成半截动作然后声音和字幕对不上",
        "不是生成图片而是生成能继续编辑的文档",
        "但是这个词在这里是字段名不是转折词",
        "反复调用之后字幕还是会断在奇怪的位置",
        "GCP Vertex AI和Azure OpenAI都在抢企业基础设施",
        "OpenAI推出SDK之后开发者入口开始迁移",
    ]
    starts = [
        "所以问题来了", "表面看", "但真正的问题是", "如果你认真看", "先看真实来源",
        "最后记住", "换句话说", "这不是小更新", "关键不是热闹", "真正刺眼的是",
    ]
    texts = [f"{start}，{subject}这次{action}。" for start, subject, action in itertools.product(starts, subjects, actions)]
    extras = [
        "Google reports 50B tokens and 1.2T parameters, while ARR hits 2.4B dollars.",
        "Nvidia reports 80.9% utilization, but OpenAI keeps Google readable.",
        "DeepSeek V4 Drops这件事，不该被写成又一次参数大战。",
        "ClaudeOpus4.7发布之后，Claude Code的开发者入口迁移到主窗口。",
        "不是说FunASR一定更准，而是它能把中文标点和停顿补回来。",
        "stable-ts如果把静音压掉，字幕窗口就必须重新桥接。",
        "WhisperX强制对齐适合精修，但不能让它拖慢批量出片。",
    ]
    out = texts + extras
    return out[:500]


def _synthetic_words(text: str) -> tuple[list[dict], int]:
    tokens = [tok for tok in _caption_tokens(text) if tok.strip()]
    words: list[dict] = []
    cursor = 0.06
    for idx, token in enumerate(tokens):
        if token in "，。！？、：；,.!?;:":
            cursor += 0.24
            continue
        duration = max(0.12, min(0.46, 0.07 * _visible_len(token) + 0.08))
        if idx and tokens[idx - 1] in {"，", "。", "！", "？", ",", ".", "!", "?"}:
            cursor += 0.34
        words.append({"word": token, "start": round(cursor, 3), "end": round(cursor + duration, 3)})
        cursor += duration + 0.035
    return words, int(max(2200, (cursor + 0.25) * 1000))


def test_voice_break_pressure_cases_have_no_bad_pause_insertions():
    issues = []
    for idx, text in enumerate(_stress_texts(), 1):
        language = "en" if re.fullmatch(r"[A-Za-z0-9 .,%-]+", text) else None
        spoken = for_tts(text, purpose="evidence", target_language=language)
        for bad in ("，，", ",,", "而，是", "放到，但是前面", "放到，但是后面", "真，不是", "重点，不是", "不，是"):
            if bad in spoken:
                issues.append((idx, bad, text, spoken))
        if language == "en" and any("\u4e00" <= ch <= "\u9fff" for ch in spoken):
            issues.append((idx, "english_mode_contains_cjk", text, spoken))

    assert issues == []


def test_voice_subtitle_alignment_pressure_cases_are_monotonic_and_covered():
    config = SubtitleSegmenterConfig(max_chars=10, pause_ms=300, min_event_ms=520, max_event_ms=2200)
    issues = []
    bridged = 0
    for idx, text in enumerate(_stress_texts(), 1):
        subtitle_text = for_subtitle(for_tts(text, purpose="evidence"))
        words, duration_ms = _synthetic_words(subtitle_text)
        cues = segment_subtitles(
            script_text=subtitle_text,
            word_timestamps=words,
            segment_start_ms=0,
            segment_duration_ms=duration_ms,
            config=config,
            visual_context="default",
        )
        bridged += sum("gap_bridge" in cue.reason for cue in cues)
        if not cues:
            issues.append((idx, "no_cues", text))
            continue
        for left, right in zip(cues, cues[1:]):
            if left.end_ms > right.start_ms:
                issues.append((idx, "overlap", text, left, right))
            if right.start_ms - left.end_ms > 900:
                issues.append((idx, "large_gap", text, left, right))
        for issue in readability_issues(cues, config):
            if issue["type"] in {"orphan", "too_short_duration", "too_long_duration"}:
                issues.append((idx, issue["type"], text, issue))
        cue_text = "".join(_strip_caption_output_punctuation(cue.text).replace(" ", "") for cue in cues)
        target = _strip_caption_output_punctuation(subtitle_text).replace(" ", "")
        if target and not (target[:8] in cue_text and target[-8:] in cue_text):
            issues.append((idx, "text_coverage", text, cue_text, target))
        if "而是" in target and any(cue.text.endswith("而") or cue.text.startswith("是") for cue in cues):
            issues.append((idx, "er_shi_split", text, [cue.text for cue in cues]))

    assert issues == []
    assert bridged > 0


def test_chinese_subtitle_segmentation_500_pressure_cases():
    config = SubtitleSegmenterConfig(max_chars=10, pause_ms=300, min_event_ms=520, max_event_ms=2200)
    texts = _stress_texts_500()
    assert len(texts) == 500
    issues = []
    bad_fragments = (
        "而，是", "放到，但是", "断， 在", "断在，", "真，不是", "重点，不是",
        "Claude Opus 4.7".replace(" ", ""), "GCPVertex", "AzureOpenAI",
    )
    protected_pairs = ("而是", "断在", "卡到", "放进", "切成", "交给", "GCP Vertex AI", "Azure OpenAI")
    for idx, text in enumerate(texts, 1):
        subtitle_text = for_subtitle(for_tts(text, purpose="evidence"))
        words, duration_ms = _synthetic_words(subtitle_text)
        cues = segment_subtitles(
            script_text=subtitle_text,
            word_timestamps=words,
            segment_start_ms=0,
            segment_duration_ms=duration_ms,
            config=config,
            visual_context=["default", "screenshot", "video", "data-card"][idx % 4],
        )
        if not cues:
            issues.append((idx, "no_cues", text))
            continue
        cue_texts = [cue.text for cue in cues]
        compact = "".join(_strip_caption_output_punctuation(cue.text).replace(" ", "") for cue in cues)
        target = _strip_caption_output_punctuation(subtitle_text).replace(" ", "")
        if target and compact != target:
            issues.append((idx, "text_coverage", text, cue_texts, target, compact))
        for left, right in zip(cues, cues[1:]):
            if left.end_ms > right.start_ms:
                issues.append((idx, "overlap", text, left, right))
            if right.start_ms - left.end_ms > 900:
                issues.append((idx, "large_gap", text, left, right))
            boundary = left.text[-1:] + right.text[:1]
            if boundary in {"而是", "断在", "卡到", "切成", "放进", "交给"}:
                issues.append((idx, "protected_pair_split", text, cue_texts, boundary))
        for bad in bad_fragments:
            if bad and bad in " / ".join(cue_texts):
                issues.append((idx, "bad_fragment", bad, text, cue_texts))
        for pair in protected_pairs:
            compact_pair = pair.replace(" ", "")
            if compact_pair in target and any(
                cue.text.endswith(compact_pair[:1]) or cue.text.startswith(compact_pair[-1:])
                for cue in cues
            ):
                # Only flag when the adjacent boundary actually splits the known pair.
                for left, right in zip(cues, cues[1:]):
                    if (left.text + right.text).replace(" ", "").find(compact_pair) >= 0:
                        left_tail = left.text.replace(" ", "")[-len(compact_pair):]
                        right_head = right.text.replace(" ", "")[:len(compact_pair)]
                        if (left_tail + right_head).find(compact_pair) >= 0:
                            issues.append((idx, "protected_phrase_boundary", pair, text, cue_texts))
                            break
        for issue in readability_issues(cues, config):
            if issue["type"] in {"orphan", "too_short_duration", "too_long_duration", "fast_cps"}:
                issues.append((idx, issue["type"], text, issue, cue_texts))
    assert issues == []


def test_tts_native_phrase_action_unit_pressure_cases():
    texts = _stress_texts_500()
    issues = []
    for idx, text in enumerate(texts, 1):
        tts_text = for_tts(text, purpose="evidence")
        paced = phrase_pace_tts_text(tts_text, state=PipiState(), target_language=None)
        subtitle_text = for_subtitle(paced)
        words, duration_ms = _synthetic_words(subtitle_text)
        seg = Segment(
            seg_id=f"seg_{idx}",
            order=1,
            purpose="evidence",
            text=text,
            estimated_duration=duration_ms / 1000,
        )
        state = PipiState(
            config={"alignment": {"action_units": {"max_units_per_segment": 4, "max_chars": 20}}},
            final_script=Script(
                topic_id="topic",
                title="stress",
                hook="stress",
                outro="",
                segments=[seg],
            ),
            voice_clips=[
                VoiceClip(
                    segment_id=seg.seg_id,
                    speaker=Speaker.NARRATOR,
                    text=text,
                    subtitle_text=subtitle_text,
                    tts_text=paced,
                    audio_path="/tmp/native.wav",
                    duration=duration_ms / 1000,
                    word_timestamps=words,
                    word_timestamp_source="tts_native",
                    alignment_backend="edge_word_boundary",
                )
            ],
        )
        units = build_script_action_units(state)
        if not units:
            issues.append((idx, "no_units", text))
            continue
        if len(units) > 4:
            issues.append((idx, "too_many_units", text, len(units)))
        if {unit.timing_source for unit in units} != {"tts_native"}:
            issues.append((idx, "timing_source", text, [unit.timing_source for unit in units]))
        for left, right in zip(units, units[1:]):
            if left.end_ms > right.start_ms:
                issues.append((idx, "unit_overlap", text, left, right))
        target = _strip_caption_output_punctuation(subtitle_text).replace(" ", "")
        unit_text = "".join(_strip_caption_output_punctuation(unit.text).replace(" ", "") for unit in units)
        if target and unit_text != target:
            issues.append((idx, "unit_text_coverage", text, [unit.text for unit in units], target, unit_text))

    assert issues == []


def test_coarse_or_missing_asr_windows_do_not_fake_precise_alignment():
    events = _script_caption_events_from_word_timings(
        "网页滚动放进主窗口",
        [(0, 1600, "网页滚动放进"), (1700, 2200, "主窗口")],
        segment_start_ms=0,
        segment_duration_ms=2600,
        max_len=5,
        min_event_ms=520,
    )

    assert events
    # Coarse ASR windows should use duration fallback from segment start instead
    # of moving "放进主窗口" to the second ASR window at 1.7s.
    assert events[1][0] < 1700
    assert "".join(item[2] for item in events) == "网页滚动放进主窗口"


def test_missing_middle_asr_text_uses_conservative_duration_mapping():
    events = _script_caption_events_from_word_timings(
        "企业客户把产品入口交给模型参数",
        [(0, 600, "企业客户"), (2400, 3000, "模型参数")],
        segment_start_ms=0,
        segment_duration_ms=3600,
        max_len=6,
        min_event_ms=520,
    )

    assert events
    assert events[1][0] < 2000
    assert "".join(item[2] for item in events) == "企业客户把产品入口交给模型参数"
