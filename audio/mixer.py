"""音频混音 - voice + bgm，电平平衡"""
from __future__ import annotations

import subprocess
from pathlib import Path


def mix_voice_and_bgm(
    voice_path: str,
    bgm_path: str,
    out_path: str,
    voice_duration: float,
    voice_target_lufs: float = -16.0,
    bgm_db_below_voice: float = 14.0,
) -> str:
    """混音

    voice 拉到 -16 LUFS，BGM 在 voice 下 -14dB（即约 -30 LUFS）
    BGM 长度：voice_duration + 1s 淡入淡出
    """
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        "ffmpeg", "-y",
        "-i", voice_path,
        "-stream_loop", "-1",
        "-i", bgm_path,
        "-filter_complex",
        # voice loudnorm
        f"[0:a]loudnorm=I={voice_target_lufs}:LRA=11:TP=-1.5[voice];"
        # BGM trim + 淡入淡出 + 降低音量
        f"[1:a]atrim=duration={voice_duration:.2f},"
        f"afade=t=in:d=1,afade=t=out:st={max(voice_duration - 1, 0):.2f}:d=1,"
        f"volume={-bgm_db_below_voice}dB[bgm];"
        # mix
        f"[voice][bgm]amix=inputs=2:duration=first:dropout_transition=0[out]",
        "-map", "[out]",
        "-c:a", "aac", "-b:a", "192k",
        out_path,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if proc.returncode != 0:
        # 简化版 fallback
        cmd2 = [
            "ffmpeg", "-y",
            "-i", voice_path,
            "-stream_loop", "-1",
            "-i", bgm_path,
            "-filter_complex",
            f"[1:a]volume=0.15,atrim=duration={voice_duration:.2f}[bgm];"
            f"[0:a][bgm]amix=inputs=2:duration=first[out]",
            "-map", "[out]",
            "-c:a", "aac", "-b:a", "192k",
            out_path,
        ]
        proc2 = subprocess.run(cmd2, capture_output=True, text=True, timeout=180)
        if proc2.returncode != 0:
            raise RuntimeError(f"mix failed: {proc2.stderr[:500]}")
    return out_path


def overlay_sfx(
    base_audio: str,
    sfx_path: str,
    at_time: float,
    out_path: str,
    sfx_volume: float = 0.6,
) -> str:
    """在某时刻叠加一个 SFX"""
    cmd = [
        "ffmpeg", "-y",
        "-i", base_audio,
        "-i", sfx_path,
        "-filter_complex",
        f"[1:a]adelay={int(at_time * 1000)}|{int(at_time * 1000)},volume={sfx_volume}[sfx];"
        f"[0:a][sfx]amix=inputs=2:duration=first:dropout_transition=0[out]",
        "-map", "[out]",
        "-c:a", "aac", "-b:a", "192k",
        out_path,
    ]
    subprocess.run(cmd, capture_output=True, check=True, timeout=120)
    return out_path
