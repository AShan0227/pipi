"""Optional ASR subtitle extraction for film_explainer.

The node is intentionally best-effort. If a subtitle file is already supplied it
does nothing. If ASR dependencies are unavailable it records a warning and lets
the visual-only path continue.
"""
from __future__ import annotations

import subprocess
import os
from pathlib import Path
from typing import Any

from core.state import PipiState


def _run_dir(state: PipiState) -> Path:
    return state.to_run_dir(Path(state.config.get("data_dir", "./data")))


def _film_cfg(state: PipiState) -> dict[str, Any]:
    return dict(((state.config or {}).get("film_explainer") or {}))


def _srt_time(seconds: float) -> str:
    ms = int(round(max(0.0, seconds) * 1000))
    millis = ms % 1000
    total = ms // 1000
    s = total % 60
    m = (total // 60) % 60
    h = total // 3600
    return f"{h:02d}:{m:02d}:{s:02d},{millis:03d}"


def _write_srt(segments: list[dict[str, Any]], path: Path) -> None:
    lines: list[str] = []
    for index, segment in enumerate(segments, start=1):
        text = str(segment.get("text") or "").strip()
        if not text:
            continue
        start = float(segment.get("start") or 0.0)
        end = max(start + 0.2, float(segment.get("end") or start + 2.0))
        lines.extend([str(index), f"{_srt_time(start)} --> {_srt_time(end)}", text, ""])
    path.write_text("\n".join(lines), encoding="utf-8")


def _extract_audio(video: Path, out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(video),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(out_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if proc.returncode != 0:
        raise RuntimeError(f"film ASR audio extract failed: {proc.stderr[:300]}")
    return out_path


def _run_faster_whisper(audio: Path, *, language: str, model_size: str) -> list[dict[str, Any]]:
    os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
    from faster_whisper import WhisperModel  # type: ignore

    model = WhisperModel(model_size, device="auto", compute_type="int8")
    language_arg = None if not language or language.lower() in {"auto", "detect"} else language
    segments, _info = model.transcribe(str(audio), language=language_arg, vad_filter=True)
    return [
        {"start": float(seg.start), "end": float(seg.end), "text": str(seg.text or "").strip()}
        for seg in segments
    ]


def run(state: PipiState) -> PipiState:
    cfg = _film_cfg(state)
    subtitle_path = str(cfg.get("subtitle_path") or "").strip()
    if subtitle_path and Path(subtitle_path).expanduser().exists():
        return state
    asr_cfg = dict(cfg.get("asr") or {})
    if not bool(asr_cfg.get("enabled", False)):
        return state
    raw_video = str(cfg.get("input_video") or cfg.get("video_path") or "").strip()
    if not raw_video:
        state.add_error(agent="film_asr_subtitle_extractor", severity="warning", message="缺少 input_video，跳过 ASR")
        return state
    video = Path(raw_video).expanduser().resolve()
    if not video.exists():
        state.add_error(agent="film_asr_subtitle_extractor", severity="warning", message=f"片源不存在，跳过 ASR: {video}")
        return state

    run_dir = _run_dir(state)
    asr_dir = run_dir / "asr"
    audio = asr_dir / "film_audio.wav"
    srt = asr_dir / "film_asr.srt"
    try:
        _extract_audio(video, audio)
        backend = str(asr_cfg.get("backend") or "faster_whisper").lower()
        if backend != "faster_whisper":
            raise RuntimeError(f"unsupported ASR backend: {backend}")
        segments = _run_faster_whisper(
            audio,
            language=str(asr_cfg.get("language") or "zh"),
            model_size=str(asr_cfg.get("model_size") or "small"),
        )
        _write_srt(segments, srt)
    except Exception as exc:
        state.add_error(
            agent="film_asr_subtitle_extractor",
            severity="warning",
            message=f"ASR 字幕生成失败，继续走无字幕路径: {exc}",
        )
        return state

    state.config.setdefault("film_explainer", {})["subtitle_path"] = str(srt)
    state.story_package = dict(state.story_package or {})
    state.story_package["film_asr_subtitle_path"] = str(srt)
    state.add_decision(
        agent="film_asr_subtitle_extractor",
        decision_type="film_asr_subtitles",
        chosen={"subtitle_path": str(srt), "audio_path": str(audio)},
        rationale="没有本地字幕时，先用可选 ASR 生成带时间码字幕供剧情理解使用。",
        confidence=0.65,
    )
    return state
