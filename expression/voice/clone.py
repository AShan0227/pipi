"""声音克隆 - IndexTTS-2 / GPT-SoVITS 接入

后续用户提供自己的声音样本时启用。
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from core.state import PipiState, Speaker


def synth_cloned(text: str, speaker: Speaker, out_path: str, state: PipiState) -> float:
    """优先 IndexTTS-2，回落 GPT-SoVITS，再回落 edge-tts"""
    indextts_path = os.getenv("INDEXTTS_MODEL_PATH")
    if indextts_path and Path(indextts_path).exists():
        return _indextts(text, speaker, indextts_path, out_path, state)

    sovits_path = os.getenv("GPT_SOVITS_MODEL_PATH")
    if sovits_path and Path(sovits_path).exists():
        return _sovits(text, speaker, sovits_path, out_path, state)

    # 兜底
    from expression.voice.single import synth_single
    return synth_single(text, out_path, state)


def _indextts(text: str, speaker: Speaker, model_path: str, out_path: str, state: PipiState) -> float:
    """通过 indextts CLI"""
    bin_path = shutil.which("indextts")
    if not bin_path:
        from expression.voice.single import synth_single
        return synth_single(text, out_path, state)

    voices_dir = Path(state.config.get("data_dir", "./data")) / "library" / "voices"
    ref_wav = voices_dir / f"{speaker.value}_ref.wav"
    if not ref_wav.exists():
        from expression.voice.single import synth_single
        return synth_single(text, out_path, state)

    cmd = [
        bin_path,
        "--text", text,
        "--ref", str(ref_wav),
        "--model", model_path,
        "--out", out_path,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if proc.returncode != 0:
        from expression.voice.single import synth_single
        return synth_single(text, out_path, state)

    import wave
    with wave.open(out_path, "rb") as w:
        return w.getnframes() / w.getframerate()


def _sovits(text: str, speaker: Speaker, model_path: str, out_path: str, state: PipiState) -> float:
    """GPT-SoVITS 占位"""
    from expression.voice.single import synth_single
    return synth_single(text, out_path, state)
