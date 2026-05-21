import itertools
import re

from expression.voice.preprocess import for_subtitle, for_tts
from rendering.subtitle import _caption_tokens, _strip_caption_output_punctuation, _visible_len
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
