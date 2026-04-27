"""单人配音 - 默认 edge-tts (免费、不需要 API key)

中文音色推荐:
- zh-CN-YunxiNeural    男声，自然
- zh-CN-YunyangNeural  男声，新闻感
- zh-CN-XiaoxiaoNeural 女声，活泼
- zh-CN-YunjianNeural  男声，运动解说式（节奏感强，适合 Pipi）
"""
from __future__ import annotations

import asyncio
import wave

DEFAULT_VOICE = "zh-CN-YunjianNeural"
DEFAULT_RATE = "+10%"
DEFAULT_PITCH = "+0Hz"


def synth_single(text: str, out_path: str, state=None) -> float:
    """生成 mp3/wav，返回时长（秒）"""
    from expression.voice.preprocess import for_tts
    text = for_tts(text)

    voice = DEFAULT_VOICE
    rate = DEFAULT_RATE
    if state is not None:
        single_cfg = state.config.get("expression", {}).get("voices", {}).get("single", {})
        voice = single_cfg.get("voice", DEFAULT_VOICE)
        rate = single_cfg.get("rate", DEFAULT_RATE)

    return _edge_synth(text, voice, rate, DEFAULT_PITCH, out_path)


def _edge_synth(text: str, voice: str, rate: str, pitch: str, out_path: str) -> float:
    import edge_tts
    out_mp3 = out_path
    if out_mp3.endswith(".wav"):
        out_mp3 = out_mp3[:-4] + ".mp3"

    async def _run():
        com = edge_tts.Communicate(text=text, voice=voice, rate=rate, pitch=pitch)
        await com.save(out_mp3)

    asyncio.run(_run())

    if out_mp3 != out_path:
        # 转 wav (用 ffmpeg)
        import subprocess
        subprocess.run(
            ["ffmpeg", "-y", "-i", out_mp3, "-ar", "44100", "-ac", "1", out_path],
            capture_output=True, check=True,
        )

    # 测时长
    try:
        with wave.open(out_path, "rb") as w:
            return w.getnframes() / w.getframerate()
    except Exception:
        # mp3 fallback
        from moviepy.editor import AudioFileClip
        clip = AudioFileClip(out_mp3)
        d = clip.duration
        clip.close()
        return d
