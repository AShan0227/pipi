"""双人对话配音 - 用两种 edge-tts 音色模拟，PersonaPlex 接入待 Phase 2"""
from __future__ import annotations

from core.state import PipiState, Speaker
from expression.voice.single import _delivery_settings, _edge_synth, _local_tts_fallback_enabled, _macos_say_synth

# 两个性格鲜明的音色
DUO_VOICES = {
    Speaker.OLD_P: ("zh-CN-YunxiNeural", "+0%"),       # 稳重技术派
    Speaker.XIAO_PI: ("zh-CN-YunjianNeural", "+15%"),  # 节奏快吐槽派
    Speaker.NARRATOR: ("zh-CN-YunyangNeural", "+5%"),
}


def synth_duo(text: str, speaker: Speaker, out_path: str, state: PipiState, segment=None, *, preprocessed: bool = False) -> float:
    if not preprocessed:
        from expression.voice.preprocess import for_tts
        from expression.voice.single import target_language_for_tts
        text = for_tts(text, purpose=getattr(segment, "purpose", None), target_language=target_language_for_tts(text, state))

    voice, rate = DUO_VOICES.get(speaker, DUO_VOICES[Speaker.NARRATOR])
    cfg = state.config.get("expression", {}).get("voices", {}).get("duo", {})
    voice = cfg.get(speaker.value, voice)
    rate, pitch = _delivery_settings(state, segment, rate, "+0Hz")
    from expression.voice.cosyvoice import provider_failure_should_raise, synth_cosyvoice, wants_cosyvoice
    if wants_cosyvoice(state):
        try:
            return synth_cosyvoice(text, out_path, state, speaker=speaker, segment=segment)
        except Exception as e:
            if hasattr(state, "add_error"):
                state.add_error(
                    agent="voice",
                    severity="warning",
                    message=f"CosyVoice 本地配音失败，回落 edge-tts: {e}",
                )
            if provider_failure_should_raise(state):
                raise
    try:
        return _edge_synth(text, voice, rate, pitch, out_path)
    except Exception as edge_error:
        if _local_tts_fallback_enabled(state):
            if hasattr(state, "add_error"):
                state.add_error(
                    agent="voice",
                    severity="warning",
                    message=f"duo edge-tts 配音失败，回落本地 macOS say: {edge_error}",
                )
            return _macos_say_synth(text, out_path, state, rate=rate)
        raise
