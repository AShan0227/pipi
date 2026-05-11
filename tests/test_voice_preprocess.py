from core.state import Segment
from expression.voice.preprocess import for_tts
from expression.voice.single import _delivery_settings


def test_for_tts_adds_spacing_and_natural_breaks_for_mixed_model_names():
    text = for_tts("先看模型。ClaudeOpus4.7发布，ChatGPT5.4也来了。", purpose="evidence")

    assert "Claude Opus 4.7" in text
    assert "ChatGPT 5.4" in text
    assert text.startswith("先看，模型")


def test_for_tts_adds_breaks_before_turning_point_words():
    text = for_tts("但真正的问题是模型不够稳所以要看来源", purpose="opinion")

    assert "但，真正的问题是，模型" in text
    assert "，所以" in text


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
