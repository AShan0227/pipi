"""BGM 节拍检测 - 返回每一拍的时间戳（秒）

简化实现：用 librosa 之类的（可选依赖）。当前给个均匀 BPM 估计的占位
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


def detect_beats(audio_path: str, bpm_hint: float | None = None) -> list[float]:
    """返回拍点列表（秒）"""
    try:
        import librosa  # type: ignore
        y, sr = librosa.load(audio_path, sr=None, mono=True)
        tempo, beats = librosa.beat.beat_track(y=y, sr=sr)
        return librosa.frames_to_time(beats, sr=sr).tolist()
    except ImportError:
        pass

    # 兜底：用 ffprobe 拿时长，按 bpm_hint 等距
    bpm = bpm_hint or 120.0
    interval = 60.0 / bpm
    duration = _ffprobe_duration(audio_path)
    if duration <= 0:
        return []
    beats = []
    t = 0.0
    while t < duration:
        beats.append(t)
        t += interval
    return beats


def _ffprobe_duration(path: str) -> float:
    if not shutil.which("ffprobe"):
        return 0.0
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", path],
        capture_output=True, text=True,
    )
    try:
        return float(proc.stdout.strip())
    except Exception:
        return 0.0
