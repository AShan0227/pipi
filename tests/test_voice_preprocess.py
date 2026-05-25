from core.state import Segment
from expression.voice.preprocess import TERM_MAP, for_subtitle, for_tts
from expression.voice.single import _delivery_settings, language_for_tts, target_language_for_tts


def _contains_cjk(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in text)


def test_for_tts_adds_spacing_and_natural_breaks_for_mixed_model_names():
    text = for_tts("先看模型。ClaudeOpus4.7发布，ChatGPT5.4也来了。", purpose="evidence")

    assert "Claude Opus 4.7" in text
    assert "ChatGPT 5.4" in text
    assert text.startswith("先看，模型")


def test_for_tts_adds_breaks_before_turning_point_words():
    text = for_tts("但真正的问题是模型不够稳所以要看来源", purpose="opinion")

    assert "但，真正的问题是，模型" in text
    assert "，所以" in text


def test_for_tts_does_not_split_true_not_phrase():
    text = for_tts("因为企业用 AI，真不是买一个聊天框。重点不是又多了一个模型", purpose="main_info")

    assert "真，不是" not in text
    assert "真不是买一个聊天框" in text
    assert "重点，不是" not in text
    assert "重点不是又多了一个模型" in text


def test_for_tts_keeps_er_shi_contrast_and_literal_danshi_phrases():
    text = for_tts(
        "这次不是简单更新而是把真实素材放到时间线上。你把停顿放到但是前面，会比放到但是后面自然。",
        purpose="evidence",
    )

    assert "而，是" not in text
    assert "不是简单更新，而是" in text
    assert "放到，但是前面" not in text
    assert "放到但是前面" in text
    assert "放到，但是后面" not in text
    assert "放到但是后面" in text


def test_for_tts_does_not_pause_literal_danshi_or_zai_zheli():
    text = for_tts("但是这个词在这里是字段名不是转折词", purpose="evidence")

    assert "但是，这个词" not in text
    assert "在，这里" not in text
    assert "但是这个词" in text
    assert "在这里" in text


def test_for_subtitle_follows_tts_contract_but_restores_acronyms():
    text = for_subtitle("5 月 19 号这波 A I 新闻，G P T 5.5 和 S D K 都在变")

    assert "AI 新闻" in text
    assert "GPT 5.5" in text
    assert "SDK" in text
    assert "A I" not in text


def test_for_tts_handles_handles_suffixes_and_boundaries():
    text = for_tts("@openai 50B 参数、1.2T tokens、PRDDeepSeek --- 80.9% #AI", purpose="evidence")

    assert "@openai" not in text
    assert "#AI" not in text
    assert "500亿" in text
    assert "1.2万亿" in text
    assert "PRDDeepSeek" in text
    assert "P RD" not in text
    assert "——" in text
    assert "百分之80.9" in text


def test_for_tts_humanizes_repo_slugs_and_spells_sdk():
    text = for_tts("huggingface/transformers 和 openai/codex 都在抢 SDK 入口", purpose="evidence")

    assert "Hugging Face Transformers" in text
    assert "OpenAI Codex" in text
    assert "S D K" in text
    assert "/" not in text


def test_for_tts_preserves_english_brand_names_for_english_voice():
    text = for_tts(
        "Google DeepMind and Microsoft test LLM safety",
        purpose="evidence",
        target_language="en",
    )

    assert "Google DeepMind" in text
    assert "Microsoft" in text
    assert "谷歌" not in text
    assert "微软" not in text
    assert "大模型" not in text


def test_language_for_tts_keeps_chinese_sentences_with_many_terms_mixed():
    text = "再把Qwen3.7、Cursor Composer 2.5和Anthropic收购Stainless放回来"

    assert language_for_tts(text) == "mixed"


def test_english_run_does_not_force_chinese_source_leadin_to_english_voice():
    state = type("State", (), {"content_language": "en"})()
    text = "先看这条真实来源：Computer Science > Artificial Intelligence Title: Frontier Models"

    assert target_language_for_tts(text, state) == "mixed"


def test_for_tts_mixed_mode_preserves_english_product_names():
    text = for_tts(
        "别只盯 Qwen3.7，OpenAI for Singapore 和 Content Credentials 都是信号",
        purpose="evidence",
        target_language="mixed",
    )

    assert "Qwen 3.7" in text
    assert "OpenAI for Singapore" in text
    assert "Content Credentials" in text
    assert "通义千问" not in text


def test_phrase_pacing_does_not_split_acronyms_or_model_versions():
    from core.segment_alignment import phrase_pace_tts_text
    from core.state import PipiState

    api_text = for_tts("把API变成SDK入口", purpose="evidence", target_language="mixed")
    gemini_text = for_tts("Gemini 3 flashpreview 今天发布", purpose="evidence", target_language="mixed")

    api_paced = phrase_pace_tts_text(api_text, state=PipiState(), target_language="mixed")
    gemini_paced = phrase_pace_tts_text(gemini_text, state=PipiState(), target_language="mixed")

    assert "A P，I" not in api_paced
    assert "S D，K" not in api_paced
    assert "Gemini，3" not in gemini_paced
    assert "flash，preview" not in gemini_paced


def test_for_tts_english_mode_never_localizes_term_map_to_cjk():
    localized_terms = [key for key, value in TERM_MAP.items() if _contains_cjk(value)]

    assert localized_terms
    for term in localized_terms:
        text = for_tts(f"{term} launches a test", purpose="evidence", target_language="en")
        assert not _contains_cjk(text), term


def test_for_tts_english_mode_reads_numeric_units_in_english():
    text = for_tts(
        "Google reports 50B tokens, 1.2T parameters, 8M users, 4K samples, and 80.9% accuracy",
        purpose="evidence",
        target_language="en",
    )

    assert not _contains_cjk(text)
    assert "50 billion" in text
    assert "1.2 trillion" in text
    assert "8 million" in text
    assert "4 thousand" in text
    assert "80.9 percent" in text


def test_for_tts_english_mode_drops_or_translates_raw_cjk_fragments():
    text = for_tts(
        "Google DeepMind把Gemini 3 reports 2.4亿美元订单 while API SDK teams ship GPT-5 updates",
        purpose="evidence",
        target_language="en",
    )

    assert not _contains_cjk(text)
    assert "Google DeepMind" in text
    assert "Gemini 3" in text
    assert "dollars" in text


def test_delivery_settings_adjusts_hook_rate_and_pitch():
    state = type(
        "State",
        (),
        {
            "config": {
                "expression": {
                    "voice_delivery": {
                        "enabled": True,
                        "purpose_profiles": {"hook": {"rate_delta_percent": 8, "pitch_delta_hz": 2}},
                        "high_intensity_rate_delta": 2,
                    }
                }
            }
        },
    )()
    segment = Segment(order=1, purpose="hook", text="开头", intensity=0.9)

    rate, pitch = _delivery_settings(state, segment, "+10%", "+0Hz")

    assert rate == "+20%"
    assert pitch == "+2Hz"
