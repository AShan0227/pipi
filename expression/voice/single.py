"""单人配音 - 默认 edge-tts (免费、不需要 API key)

中文音色推荐:
- zh-CN-YunxiNeural    男声，自然
- zh-CN-YunyangNeural  男声，新闻感
- zh-CN-XiaoxiaoNeural 女声，活泼
- zh-CN-YunjianNeural  男声，运动解说式（节奏感强，适合 Pipi）
"""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
import subprocess
import time
import wave

DEFAULT_VOICE = "zh-CN-YunjianNeural"
DEFAULT_RATE = "+10%"
DEFAULT_PITCH = "+0Hz"


def _offset_percent(value: str, delta: float) -> str:
    try:
        base = float(str(value).strip().replace("%", ""))
    except Exception:
        base = 0.0
    out = max(-50.0, min(50.0, base + delta))
    return f"{out:+.0f}%"


def _offset_pitch(value: str, delta_hz: float) -> str:
    try:
        base = float(str(value).strip().replace("Hz", ""))
    except Exception:
        base = 0.0
    out = max(-50.0, min(50.0, base + delta_hz))
    return f"{out:+.0f}Hz"


def _delivery_settings(state, segment, rate: str, pitch: str) -> tuple[str, str]:
    cfg = (state.config.get("expression", {}).get("voice_delivery", {}) if state is not None else {}) or {}
    if not cfg.get("enabled", True) or segment is None:
        return rate, pitch
    purpose = str(getattr(segment, "purpose", "") or "").lower()
    profiles = cfg.get("purpose_profiles", {}) or {}
    profile = profiles.get(purpose, profiles.get("default", {})) or {}
    rate = _offset_percent(rate, float(profile.get("rate_delta_percent", 0)))
    pitch = _offset_pitch(pitch, float(profile.get("pitch_delta_hz", 0)))
    intensity = float(getattr(segment, "intensity", 0.5) or 0.5)
    if intensity >= 0.8:
        rate = _offset_percent(rate, float(cfg.get("high_intensity_rate_delta", 2)))
    return rate, pitch


def synth_single(text: str, out_path: str, state=None, segment=None) -> float:
    """生成 mp3/wav，返回时长（秒）"""
    from expression.voice.preprocess import for_tts
    text = for_tts(text, purpose=getattr(segment, "purpose", None))

    voice = DEFAULT_VOICE
    rate = DEFAULT_RATE
    pitch = DEFAULT_PITCH
    if state is not None:
        single_cfg = state.config.get("expression", {}).get("voices", {}).get("single", {})
        voice = single_cfg.get("voice", DEFAULT_VOICE)
        rate = single_cfg.get("rate", DEFAULT_RATE)
        pitch = single_cfg.get("pitch", DEFAULT_PITCH)
        rate, pitch = _delivery_settings(state, segment, rate, pitch)

        from expression.voice.cosyvoice import provider_failure_should_raise, synth_cosyvoice, wants_cosyvoice
        if wants_cosyvoice(state):
            try:
                from core.state import Speaker
                return synth_cosyvoice(
                    text,
                    out_path,
                    state,
                    speaker=getattr(segment, "speaker", Speaker.NARRATOR),
                    segment=segment,
                )
            except Exception as e:
                if hasattr(state, "add_error"):
                    state.add_error(
                        agent="voice",
                        severity="warning",
                        message=f"CosyVoice 本地配音失败，回落 edge-tts: {e}",
                    )
                if provider_failure_should_raise(state):
                    raise

    return _edge_synth(text, voice, rate, pitch, out_path)


def _edge_synth(text: str, voice: str, rate: str, pitch: str, out_path: str) -> float:
    import edge_tts
    out_mp3 = out_path
    if out_mp3.endswith(".wav"):
        out_mp3 = out_mp3[:-4] + ".mp3"

    async def _run(try_voice: str):
        com = edge_tts.Communicate(text=text, voice=try_voice, rate=rate, pitch=pitch)
        await com.save(out_mp3)

    fallback_voices = [
        voice,
        "zh-CN-YunyangNeural",
        "zh-CN-YunxiNeural",
        "zh-CN-XiaoxiaoNeural",
    ]
    voices = list(dict.fromkeys(fallback_voices))
    max_attempts = max(1, int(os.getenv("PIPI_TTS_MAX_ATTEMPTS", "3")))
    last_error: Exception | None = None
    for attempt in range(max_attempts):
        try_voice = voices[min(attempt, len(voices) - 1)]
        try:
            out_file = Path(out_mp3)
            if out_file.exists():
                out_file.unlink()
            asyncio.run(_run(try_voice))
            if not out_file.exists() or out_file.stat().st_size < 1024:
                raise RuntimeError(f"No audio was received from edge-tts voice={try_voice}")
            last_error = None
            break
        except Exception as e:
            last_error = e
            if attempt < max_attempts - 1:
                time.sleep(min(1.5 * (attempt + 1), 4.0))
    if last_error is not None:
        raise last_error

    if out_mp3 != out_path:
        # 转 wav (用 ffmpeg)
        subprocess.run(
            ["ffmpeg", "-y", "-i", out_mp3, "-ar", "44100", "-ac", "1", out_path],
            capture_output=True, check=True,
        )

    return _audio_duration(out_path, out_mp3)


def _audio_duration(preferred_path: str, mp3_path: str) -> float:
    """Return duration for wav/mp3 across MoviePy 1.x and 2.x."""
    try:
        with wave.open(preferred_path, "rb") as w:
            return w.getnframes() / w.getframerate()
    except Exception:
        pass

    try:
        try:
            from moviepy import AudioFileClip
        except Exception:
            from moviepy.editor import AudioFileClip

        clip = AudioFileClip(mp3_path)
        d = clip.duration
        clip.close()
        if d:
            return float(d)
    except Exception:
        pass

    proc = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            mp3_path,
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return float(proc.stdout.strip())
