"""双人对话配音 - 用两种 edge-tts 音色模拟，PersonaPlex 接入待 Phase 2"""
from __future__ import annotations

from core.state import PipiState, Speaker
from expression.voice.single import _edge_synth

# 两个性格鲜明的音色
DUO_VOICES = {
    Speaker.OLD_P: ("zh-CN-YunxiNeural", "+0%"),       # 稳重技术派
    Speaker.XIAO_PI: ("zh-CN-YunjianNeural", "+15%"),  # 节奏快吐槽派
    Speaker.NARRATOR: ("zh-CN-YunyangNeural", "+5%"),
}


def synth_duo(text: str, speaker: Speaker, out_path: str, state: PipiState) -> float:
    from expression.voice.preprocess import for_tts
    text = for_tts(text)

    voice, rate = DUO_VOICES.get(speaker, DUO_VOICES[Speaker.NARRATOR])
    cfg = state.config.get("expression", {}).get("voices", {}).get("duo", {})
    voice = cfg.get(speaker.value, voice)
    return _edge_synth(text, voice, rate, "+0Hz", out_path)
