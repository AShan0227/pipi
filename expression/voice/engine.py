"""Voice 主流程 - 根据脚本生成所有 segment 的配音"""
from __future__ import annotations

from pathlib import Path
import subprocess

from core.language import content_language
from core.quality_guards import enforce_script_guards
from core.segment_alignment import phrase_pace_tts_text, refresh_script_action_units
from core.state import PipiState, Speaker, VoiceClip
from expression.voice.preprocess import for_subtitle, for_tts
from expression.voice.single import synth_single
from expression.voice.single import last_synthesis_metadata
from expression.voice.single import language_for_tts
from expression.voice.duo import synth_duo
from expression.voice.clone import synth_cloned


def _engine_label(state: PipiState, use_clone: bool) -> str:
    if use_clone:
        return "clone"
    if _force_single_voice(state):
        return "single_forced"
    tts = ((state.config or {}).get("expression", {}) or {}).get("tts", {}) or {}
    engine = str(tts.get("engine", "edge")).lower()
    if engine in {"auto", "cosyvoice", "local"} and ((tts.get("cosyvoice", {}) or {}).get("enabled")):
        return "cosyvoice+edge_fallback"
    return engine or state.dialogue_mode


def _force_single_voice(state: PipiState) -> bool:
    expression_cfg = ((state.config or {}).get("expression", {}) or {}) if state else {}
    voices_cfg = (expression_cfg.get("voices", {}) or {})
    tts_cfg = (expression_cfg.get("tts", {}) or {})
    return bool(
        voices_cfg.get("force_single_voice", False)
        or tts_cfg.get("force_single_voice", False)
    )


def _estimate_duration(text: str, fallback: float = 4.0) -> float:
    # Chinese narration is usually 4-6 chars/sec. Keep it conservative.
    return max(fallback, min(18.0, len(text.strip()) / 4.5))


def _voice_name_for_language(state: PipiState, language: str) -> str:
    voices = (((state.config or {}).get("expression", {}) or {}).get("voices", {}) or {})
    if language == "en":
        return str((voices.get("en", {}) or {}).get("voice") or "en-US-GuyNeural")
    return str((voices.get("single", {}) or {}).get("voice") or "zh-CN-YunyangNeural")


def _target_language_for_segment(state: PipiState, text: str) -> str:
    run_language = content_language(state)
    inferred = language_for_tts(text)
    if run_language == "en" and inferred != "en":
        return inferred
    if run_language in {"en", "zh"}:
        return run_language
    return inferred


def _silent_wav(out_path: Path, duration: float) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi",
        "-i", "anullsrc=channel_layout=mono:sample_rate=44100",
        "-t", f"{duration:.3f}",
        str(out_path),
    ]
    subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=True)


def voice_pipeline(state: PipiState) -> PipiState:
    if not state.final_script:
        return state
    state.final_script = enforce_script_guards(state.final_script, state.dialogue_mode)

    out_dir = Path(state.config.get("data_dir", "./data")) / "runs" / state.run_id / "voice"
    out_dir.mkdir(parents=True, exist_ok=True)

    use_clone = state.config.get("expression", {}).get("use_voice_clone", False)
    force_single = _force_single_voice(state)
    no_fallback_mode = bool(((state.config or {}).get("pipeline", {}) or {}).get("no_fallback_mode", False))

    voice_clips: list[VoiceClip] = []
    languages: dict[str, int] = {}
    for seg in state.final_script.segments:
        out_path = out_dir / f"{seg.seg_id}.wav"
        display_text = seg.text
        tts_language = _target_language_for_segment(state, display_text)
        tts_text = for_tts(
            display_text,
            purpose=getattr(seg, "purpose", None),
            target_language=tts_language,
        )
        tts_text = phrase_pace_tts_text(tts_text, state=state, target_language=tts_language)
        subtitle_text = for_subtitle(tts_text)
        if tts_language not in {"en", "zh"}:
            tts_language = language_for_tts(tts_text)
        languages[tts_language] = languages.get(tts_language, 0) + 1
        try:
            if use_clone:
                duration = synth_cloned(tts_text, seg.speaker, str(out_path), state)
            elif state.dialogue_mode == "duo" and not force_single:
                duration = synth_duo(tts_text, seg.speaker, str(out_path), state, segment=seg, preprocessed=True)
            else:
                if force_single:
                    seg.speaker = Speaker.NARRATOR
                duration = synth_single(tts_text, str(out_path), state, segment=seg, preprocessed=True)
        except Exception as e:
            duration = seg.estimated_duration or _estimate_duration(tts_text)
            if no_fallback_mode:
                state.add_error(
                    agent="voice",
                    severity="error",
                    message=f"seg {seg.seg_id} 配音失败，no_fallback_mode 阻止静音占位: {e}",
                )
                continue
            state.add_error(
                agent="voice", severity="warning",
                message=f"seg {seg.seg_id} 配音失败，使用静音占位继续: {e}",
            )
            try:
                _silent_wav(out_path, duration)
            except Exception as fallback_error:
                state.add_error(
                    agent="voice", severity="error",
                    message=f"seg {seg.seg_id} 静音占位也失败: {fallback_error}",
                )
                continue

        seg.estimated_duration = duration
        tts_meta = last_synthesis_metadata(str(out_path))
        native_words = [dict(word) for word in (tts_meta.get("word_timestamps") or []) if isinstance(word, dict)]
        voice_clips.append(VoiceClip(
            segment_id=seg.seg_id,
            speaker=Speaker.NARRATOR if force_single else seg.speaker,
            text=display_text,
            display_text=display_text,
            subtitle_text=subtitle_text,
            tts_text=tts_text,
            tts_language=tts_language,
            tts_voice=_voice_name_for_language(state, tts_language),
            audio_path=str(out_path),
            duration=duration,
            word_timestamps=native_words,
            word_timestamp_source=str(tts_meta.get("word_timestamp_source") or ("tts_native" if native_words else "")),
            alignment_backend=str(tts_meta.get("alignment_backend") or ("edge_word_boundary" if native_words else "")),
        ))

    state.voice_clips = voice_clips
    action_units = refresh_script_action_units(state, stage="voice", add_decision=False)
    action_unit_sources: dict[str, int] = {}
    for unit in action_units:
        action_unit_sources[unit.timing_source] = action_unit_sources.get(unit.timing_source, 0) + 1
    state.add_decision(
        agent="voice",
        decision_type="voice_synth",
        chosen={
            "clips": len(voice_clips),
            "engine": _engine_label(state, use_clone),
            "languages": languages,
            "action_units": len(action_units),
            "action_unit_timing_sources": action_unit_sources,
        },
    )
    return state
