"""CosyVoice local-service adapter.

Pipi treats CosyVoice as an optional local provider: if a CosyVoice
FastAPI server is running, use it for natural Chinese narration; otherwise
the caller can fall back to edge-tts.
"""
from __future__ import annotations

from pathlib import Path
import time
import wave

import httpx

from core.state import PipiState, Segment, Speaker


DEFAULT_BASE_URL = "http://127.0.0.1:50000"
DEFAULT_SAMPLE_RATE = 22050
_UNAVAILABLE_UNTIL: dict[str, float] = {}

_DEFAULT_INSTRUCTIONS = {
    "default": "自然、清楚、有短视频新闻感，停顿干净，不要拖腔。",
    "hook": "短促、有悬念、第一句话要抓人，语气更有冲击力。",
    "setup": "像新闻主播一样交代背景，清楚但不要平。",
    "evidence": "客观、清晰、稍微克制，重点数字读准。",
    "opinion": "笃定、有判断力，像在给出结论。",
    "counter": "放慢一点，带一点提醒和反转感。",
    "utility": "实用、直接，像在告诉观众下一步该看什么。",
    "outro": "收束、坚定，留一点余味。",
}


class CosyVoiceUnavailable(RuntimeError):
    """Raised when the configured CosyVoice service cannot synthesize audio."""


def cosyvoice_config(state: PipiState | None) -> dict:
    expression = (state.config.get("expression", {}) if state is not None else {}) or {}
    tts = expression.get("tts", {}) or {}
    cfg = dict(tts.get("cosyvoice", {}) or {})
    cfg.setdefault("enabled", False)
    cfg.setdefault("base_url", DEFAULT_BASE_URL)
    cfg.setdefault("mode", "instruct")
    cfg.setdefault("speaker", "中文男")
    cfg.setdefault("sample_rate", DEFAULT_SAMPLE_RATE)
    cfg.setdefault("timeout_seconds", 180)
    cfg.setdefault("connect_timeout_seconds", 2)
    cfg.setdefault("cooldown_seconds", 60)
    return cfg


def wants_cosyvoice(state: PipiState | None) -> bool:
    expression = (state.config.get("expression", {}) if state is not None else {}) or {}
    tts = expression.get("tts", {}) or {}
    engine = str(tts.get("engine", "edge")).lower()
    cfg = cosyvoice_config(state)
    if not cfg.get("enabled", False):
        return False
    return engine in {"auto", "cosyvoice", "local"}


def provider_failure_should_raise(state: PipiState | None) -> bool:
    cfg = cosyvoice_config(state)
    expression = (state.config.get("expression", {}) if state is not None else {}) or {}
    tts = expression.get("tts", {}) or {}
    engine = str(tts.get("engine", "edge")).lower()
    fallback_to_edge = bool(tts.get("fallback_to_edge", True))
    no_fallback = bool(((state.config or {}).get("pipeline", {}) or {}).get("no_fallback_mode", False)) if state is not None else False
    return no_fallback or (engine == "cosyvoice" and not fallback_to_edge) or bool(cfg.get("required", False))


def _speaker_for(cfg: dict, speaker: Speaker) -> str:
    role_map = cfg.get("speaker_by_role", {}) or {}
    return str(role_map.get(speaker.value) or cfg.get("speaker") or "中文男")


def _instruction_for(cfg: dict, segment: Segment | None) -> str:
    purpose = str(getattr(segment, "purpose", "") or "default").lower()
    profile = _DEFAULT_INSTRUCTIONS.get(purpose, _DEFAULT_INSTRUCTIONS["default"])
    overrides = cfg.get("instruction_by_purpose", {}) or {}
    profile = str(overrides.get(purpose) or overrides.get("default") or profile)
    intensity = float(getattr(segment, "intensity", 0.5) or 0.5)
    if intensity >= 0.8 and "短促" not in profile:
        profile = f"{profile} 节奏更紧一点。"
    return profile.strip()


def _write_pcm_wav(raw: bytes, out_path: str, sample_rate: int) -> float:
    if len(raw) < 1024:
        raise CosyVoiceUnavailable("CosyVoice returned empty audio")
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(raw)
    with wave.open(str(path), "rb") as wav:
        return wav.getnframes() / wav.getframerate()


def _mark_unavailable(base_url: str, cooldown: float) -> None:
    _UNAVAILABLE_UNTIL[base_url] = time.monotonic() + max(0.0, cooldown)


def _is_cooling_down(base_url: str) -> bool:
    return _UNAVAILABLE_UNTIL.get(base_url, 0.0) > time.monotonic()


def synth_cosyvoice(
    text: str,
    out_path: str,
    state: PipiState,
    *,
    speaker: Speaker = Speaker.NARRATOR,
    segment: Segment | None = None,
) -> float:
    """Synthesize through a local CosyVoice FastAPI server and return duration."""
    cfg = cosyvoice_config(state)
    base_url = str(cfg.get("base_url") or DEFAULT_BASE_URL).rstrip("/")
    if _is_cooling_down(base_url):
        raise CosyVoiceUnavailable(f"CosyVoice cooldown active for {base_url}")

    mode = str(cfg.get("mode", "instruct")).lower()
    spk_id = _speaker_for(cfg, speaker)
    data = {"tts_text": text, "spk_id": spk_id}
    endpoint = "/inference_instruct"
    if mode == "sft":
        endpoint = "/inference_sft"
    elif mode == "instruct":
        data["instruct_text"] = _instruction_for(cfg, segment)
    else:
        raise CosyVoiceUnavailable(f"Unsupported CosyVoice mode: {mode}")

    timeout = httpx.Timeout(
        float(cfg.get("timeout_seconds", 180)),
        connect=float(cfg.get("connect_timeout_seconds", 2)),
    )
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True) as client:
            response = client.post(f"{base_url}{endpoint}", data=data)
            response.raise_for_status()
    except Exception as exc:
        _mark_unavailable(base_url, float(cfg.get("cooldown_seconds", 60)))
        raise CosyVoiceUnavailable(str(exc)) from exc

    sample_rate = int(cfg.get("sample_rate", DEFAULT_SAMPLE_RATE))
    return _write_pcm_wav(response.content, out_path, sample_rate)
