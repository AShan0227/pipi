"""Voice 主流程 - 根据脚本生成所有 segment 的配音"""
from __future__ import annotations

from pathlib import Path

from core.state import PipiState, Speaker, VoiceClip
from expression.voice.single import synth_single
from expression.voice.duo import synth_duo
from expression.voice.clone import synth_cloned


def voice_pipeline(state: PipiState) -> PipiState:
    if not state.final_script:
        return state

    out_dir = Path(state.config.get("data_dir", "./data")) / "runs" / state.run_id / "voice"
    out_dir.mkdir(parents=True, exist_ok=True)

    use_clone = state.config.get("expression", {}).get("use_voice_clone", False)

    voice_clips: list[VoiceClip] = []
    for seg in state.final_script.segments:
        out_path = out_dir / f"{seg.seg_id}.wav"
        try:
            if use_clone:
                duration = synth_cloned(seg.text, seg.speaker, str(out_path), state)
            elif state.dialogue_mode == "duo":
                duration = synth_duo(seg.text, seg.speaker, str(out_path), state)
            else:
                duration = synth_single(seg.text, str(out_path), state)
        except Exception as e:
            state.add_error(
                agent="voice", severity="warning",
                message=f"seg {seg.seg_id} 配音失败: {e}",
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
        chosen={"clips": len(voice_clips), "engine": "clone" if use_clone else state.dialogue_mode},
    )
    return state
