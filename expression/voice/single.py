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
import shutil
import subprocess
import time
import wave
from typing import Any

DEFAULT_VOICE = "zh-CN-YunjianNeural"
DEFAULT_RATE = "+10%"
DEFAULT_PITCH = "+0Hz"
DEFAULT_EN_VOICE = "en-US-GuyNeural"
_LAST_SYNTH_METADATA: dict[str, dict[str, Any]] = {}


def _store_synthesis_metadata(out_path: str, metadata: dict[str, Any]) -> None:
    path = str(Path(out_path))
    _LAST_SYNTH_METADATA[path] = dict(metadata)
    _LAST_SYNTH_METADATA[str(Path(path).with_suffix(".mp3"))] = dict(metadata)


def last_synthesis_metadata(out_path: str) -> dict[str, Any]:
    """Return metadata emitted by the most recent local TTS call for a path."""
    return dict(_LAST_SYNTH_METADATA.get(str(Path(out_path)), {}))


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


def _english_ratio(text: str) -> float:
    letters = sum(1 for ch in text if ("A" <= ch <= "Z") or ("a" <= ch <= "z"))
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    return letters / max(1, letters + cjk)


def language_for_tts(text: str) -> str:
    ratio = _english_ratio(text)
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    if cjk > 0:
        if ratio >= 0.18:
            return "mixed"
        return "zh"
    if ratio >= 0.72:
        return "en"
    return "zh"


def target_language_for_tts(text: str, state=None) -> str:
    inferred = language_for_tts(text)
    if state is not None:
        try:
            from core.language import content_language
            run_language = content_language(state)
            if run_language == "en" and inferred != "en":
                return inferred
            if run_language in {"en", "zh"}:
                return run_language
        except Exception:
            pass
    return inferred


def synth_single(text: str, out_path: str, state=None, segment=None, *, preprocessed: bool = False) -> float:
    """生成 mp3/wav，返回时长（秒）"""
    if not preprocessed:
        from expression.voice.preprocess import for_tts
        text = for_tts(text, purpose=getattr(segment, "purpose", None), target_language=target_language_for_tts(text, state))

    voice = DEFAULT_VOICE
    rate = DEFAULT_RATE
    pitch = DEFAULT_PITCH
    tts_engine = "edge"
    if state is not None:
        single_cfg = state.config.get("expression", {}).get("voices", {}).get("single", {})
        voice = single_cfg.get("voice", DEFAULT_VOICE)
        rate = single_cfg.get("rate", DEFAULT_RATE)
        pitch = single_cfg.get("pitch", DEFAULT_PITCH)
        if target_language_for_tts(text, state) == "en":
            en_cfg = state.config.get("expression", {}).get("voices", {}).get("en", {})
            voice = en_cfg.get("voice", DEFAULT_EN_VOICE)
            rate = en_cfg.get("rate", rate)
            pitch = en_cfg.get("pitch", pitch)
        rate, pitch = _delivery_settings(state, segment, rate, pitch)
        tts_engine = str((((state.config or {}).get("expression", {}) or {}).get("tts", {}) or {}).get("engine", "edge")).lower()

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

    if tts_engine in {"say", "macos_say", "local_say"}:
        return _macos_say_synth(text, out_path, state, rate=rate)

    try:
        return _edge_synth(text, voice, rate, pitch, out_path)
    except Exception as edge_error:
        if _local_tts_fallback_enabled(state):
            if hasattr(state, "add_error"):
                state.add_error(
                    agent="voice",
                    severity="warning",
                    message=f"edge-tts 配音失败，回落本地 macOS say: {edge_error}",
                )
            return _macos_say_synth(text, out_path, state, rate=rate)
        raise


def _local_tts_fallback_enabled(state=None) -> bool:
    if state is None:
        return bool(shutil.which("say"))
    cfg = (((state.config or {}).get("expression", {}) or {}).get("tts", {}) or {}).get("local_fallback", {}) or {}
    return bool(cfg.get("enabled", True)) and bool(shutil.which(str(cfg.get("command", "say"))))


def _edge_rate_to_wpm(rate: str, base: int) -> int:
    try:
        delta = float(str(rate or "0").strip().replace("%", ""))
    except Exception:
        delta = 0.0
    return int(max(120, min(260, base * (1 + delta / 100.0))))


def _macos_say_synth(text: str, out_path: str, state=None, *, rate: str = "+0%") -> float:
    cfg = (((state.config or {}).get("expression", {}) or {}).get("tts", {}) or {}).get("local_fallback", {}) or {}
    command = str(cfg.get("command", "say"))
    say_bin = shutil.which(command)
    if not say_bin:
        raise RuntimeError("macOS say command not available for local TTS fallback")

    voice = str(cfg.get("voice", "Tingting"))
    base_wpm = int(cfg.get("rate_wpm", 185))
    timeout = int(cfg.get("timeout_seconds", 90))
    wpm = _edge_rate_to_wpm(rate, base_wpm)

    out_file = Path(out_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    tmp_aiff = out_file.with_suffix(".say.aiff")
    if tmp_aiff.exists():
        tmp_aiff.unlink()
    if out_file.exists():
        out_file.unlink()

    say_cmd = [say_bin, "-v", voice, "-r", str(wpm), "-o", str(tmp_aiff), text]
    proc = subprocess.run(say_cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0 or not tmp_aiff.exists() or tmp_aiff.stat().st_size < 1024:
        raise RuntimeError(f"macOS say failed: {(proc.stderr or proc.stdout)[:240]}")

    ffmpeg_cmd = [
        "ffmpeg", "-y",
        "-i", str(tmp_aiff),
        "-ar", "44100",
        "-ac", "1",
        str(out_file),
    ]
    proc = subprocess.run(ffmpeg_cmd, capture_output=True, text=True, timeout=timeout)
    try:
        tmp_aiff.unlink()
    except Exception:
        pass
    if proc.returncode != 0 or not out_file.exists() or out_file.stat().st_size < 1024:
        raise RuntimeError(f"macOS say ffmpeg convert failed: {proc.stderr[:240]}")
    duration = _audio_duration(str(out_file), str(out_file))
    _store_synthesis_metadata(out_path, {
        "duration": duration,
        "word_timestamps": [],
        "word_timestamp_source": "duration_fallback",
        "alignment_backend": "macos_say",
    })
    return duration


def _edge_time_to_seconds(value: object) -> float:
    try:
        raw = float(value or 0.0)
    except Exception:
        return 0.0
    # edge-tts currently reports offsets/durations in 100ns ticks. Keep a small
    # compatibility guard in case a future version switches to seconds.
    if raw > 10_000:
        return raw / 10_000_000.0
    return raw


def _normalize_edge_word_boundary(chunk: dict[str, Any]) -> dict[str, Any] | None:
    text = str(chunk.get("text") or "").strip()
    if not text:
        return None
    start = _edge_time_to_seconds(chunk.get("offset"))
    duration = max(0.0, _edge_time_to_seconds(chunk.get("duration")))
    end = start + duration
    if end <= start:
        end = start + 0.08
    return {
        "word": text,
        "start": round(max(0.0, start), 3),
        "end": round(max(0.0, end), 3),
        "source": "edge_word_boundary",
    }


def _edge_synth(text: str, voice: str, rate: str, pitch: str, out_path: str) -> float:
    import edge_tts
    out_mp3 = out_path
    if out_mp3.endswith(".wav"):
        out_mp3 = out_mp3[:-4] + ".mp3"

    async def _run(try_voice: str) -> list[dict[str, Any]]:
        com = edge_tts.Communicate(
            text=text,
            voice=try_voice,
            rate=rate,
            pitch=pitch,
            boundary="WordBoundary",
        )
        boundaries: list[dict[str, Any]] = []
        with open(out_mp3, "wb") as audio_file:
            async for chunk in com.stream():
                chunk_type = chunk.get("type")
                if chunk_type == "audio":
                    audio_file.write(chunk.get("data", b""))
                elif chunk_type == "WordBoundary":
                    if boundary := _normalize_edge_word_boundary(chunk):
                        boundaries.append(boundary)
        return boundaries

    fallback_voices = [
        voice,
        "zh-CN-YunyangNeural",
        "zh-CN-YunxiNeural",
        "zh-CN-XiaoxiaoNeural",
    ]
    voices = list(dict.fromkeys(fallback_voices))
    max_attempts = max(1, int(os.getenv("PIPI_TTS_MAX_ATTEMPTS", "3")))
    last_error: Exception | None = None
    word_boundaries: list[dict[str, Any]] = []
    used_voice = voice
    for attempt in range(max_attempts):
        try_voice = voices[min(attempt, len(voices) - 1)]
        try:
            out_file = Path(out_mp3)
            if out_file.exists():
                out_file.unlink()
            word_boundaries = asyncio.run(_run(try_voice))
            if not out_file.exists() or out_file.stat().st_size < 1024:
                raise RuntimeError(f"No audio was received from edge-tts voice={try_voice}")
            used_voice = try_voice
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

    duration = _audio_duration(out_path, out_mp3)
    usable_boundaries = [
        item for item in word_boundaries
        if float(item.get("end") or 0.0) <= duration + 0.5
    ]
    _store_synthesis_metadata(out_path, {
        "duration": duration,
        "word_timestamps": usable_boundaries,
        "word_timestamp_source": "tts_native" if usable_boundaries else "duration_fallback",
        "alignment_backend": "edge_word_boundary" if usable_boundaries else "edge",
        "voice": used_voice,
        "boundary_count": len(usable_boundaries),
    })
    return duration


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
