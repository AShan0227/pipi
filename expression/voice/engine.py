"""Voice 主流程 - 根据脚本生成所有 segment 的配音"""
from __future__ import annotations

from pathlib import Path
import subprocess

from core.quality_guards import enforce_script_guards
from core.state import PipiState, Speaker, VoiceClip
from expression.voice.single import synth_single
from expression.voice.duo import synth_duo
from expression.voice.clone import synth_cloned


def _engine_label(state: PipiState, use_clone: bool) -> str:
    if use_clone:
        return "clone"
    tts = ((state.config or {}).get("expression", {}) or {}).get("tts", {}) or {}
    engine = str(tts.get("engine", "edge")).lower()
    if engine in {"auto", "cosyvoice", "local"} and ((tts.get("cosyvoice", {}) or {}).get("enabled")):
        return "cosyvoice+edge_fallback"
    return state.dialogue_mode


def _estimate_duration(text: str, fallback: float = 4.0) -> float:
    # Chinese narration is usually 4-6 chars/sec. Keep it conservative.
    return max(fallback, min(18.0, len(text.strip()) / 4.5))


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
    no_fallback_mode = bool(((state.config or {}).get("pipeline", {}) or {}).get("no_fallback_mode", False))

    voice_clips: list[VoiceClip] = []
    for seg in state.final_script.segments:
        out_path = out_dir / f"{seg.seg_id}.wav"
        try:
            if use_clone:
                duration = synth_cloned(seg.text, seg.speaker, str(out_path), state)
            elif state.dialogue_mode == "duo":
                duration = synth_duo(seg.text, seg.speaker, str(out_path), state, segment=seg)
            else:
                duration = synth_single(seg.text, str(out_path), state, segment=seg)
        except Exception as e:
            duration = seg.estimated_duration or _estimate_duration(seg.text)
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
        voice_clips.append(VoiceClip(
            segment_id=seg.seg_id,
            speaker=seg.speaker,
            text=seg.text,
            audio_path=str(out_path),
            duration=duration,
        ))

    state.voice_clips = voice_clips
    state.add_decision(
        agent="voice",
        decision_type="voice_synth",
        chosen={"clips": len(voice_clips), "engine": _engine_label(state, use_clone)},
    )
    return state
