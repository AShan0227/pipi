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
    dynamic_ducking: bool = True,
    duck_threshold: float = 0.045,
    duck_ratio: float = 8.0,
    duck_attack_ms: int = 25,
    duck_release_ms: int = 420,
) -> str:
    """混音

    voice 拉到 -16 LUFS，BGM 在 voice 下 -14dB（即约 -30 LUFS）
    BGM 长度：voice_duration + 1s 淡入淡出
    """
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)

    if dynamic_ducking:
        filter_complex = (
            f"[0:a]loudnorm=I={voice_target_lufs}:LRA=11:TP=-1.5,asplit=2[voice][voice_sc];"
            f"[1:a]atrim=duration={voice_duration:.2f},"
            f"afade=t=in:d=1,afade=t=out:st={max(voice_duration - 1, 0):.2f}:d=1,"
            f"volume={-max(0.0, bgm_db_below_voice - 6.0):.2f}dB[bgm_pre];"
            f"[bgm_pre][voice_sc]sidechaincompress=threshold={duck_threshold}:ratio={duck_ratio}:"
            f"attack={duck_attack_ms}:release={duck_release_ms}[bgm];"
            f"[voice][bgm]amix=inputs=2:duration=first:dropout_transition=0[out]"
        )
    else:
        filter_complex = (
            f"[0:a]loudnorm=I={voice_target_lufs}:LRA=11:TP=-1.5[voice];"
            f"[1:a]atrim=duration={voice_duration:.2f},"
            f"afade=t=in:d=1,afade=t=out:st={max(voice_duration - 1, 0):.2f}:d=1,"
            f"volume={-bgm_db_below_voice}dB[bgm];"
            f"[voice][bgm]amix=inputs=2:duration=first:dropout_transition=0[out]"
        )
    cmd = [
        "ffmpeg", "-y",
        "-i", voice_path,
        "-stream_loop", "-1",
        "-i", bgm_path,
        "-filter_complex", filter_complex,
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


def mix_voice_bgm_and_source(
    voice_path: str,
    bgm_path: str | None,
    source_audio_path: str | None,
    out_path: str,
    voice_duration: float,
    voice_target_lufs: float = -16.0,
    bgm_db_below_voice: float = 14.0,
    source_db_below_voice: float = 22.0,
    dynamic_ducking: bool = True,
    duck_threshold: float = 0.045,
    duck_ratio: float = 8.0,
    duck_attack_ms: int = 25,
    duck_release_ms: int = 420,
) -> str:
    """Mix narration with optional BGM and low-level original source audio."""
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)

    inputs = ["-i", voice_path]
    filters: list[str] = []
    next_input = 1
    duck_targets = int(bool(source_audio_path and Path(source_audio_path).exists())) + int(bool(bgm_path and Path(bgm_path).exists()))
    if dynamic_ducking and duck_targets:
        split_labels = ["[voice]"] + [f"[voice_sc_{idx}]" for idx in range(duck_targets)]
        filters.append(f"[0:a]loudnorm=I={voice_target_lufs}:LRA=11:TP=-1.5,asplit={duck_targets + 1}{''.join(split_labels)}")
    else:
        filters.append(f"[0:a]loudnorm=I={voice_target_lufs}:LRA=11:TP=-1.5[voice]")
    labels = ["[voice]"]
    sidechain_index = 0

    if source_audio_path and Path(source_audio_path).exists():
        source_idx = next_input
        next_input += 1
        inputs.extend(["-i", source_audio_path])
        source_pre = (
            f"[{source_idx}:a]atrim=duration={voice_duration:.2f},"
            f"afade=t=in:d=0.25,afade=t=out:st={max(voice_duration - 0.35, 0):.2f}:d=0.35,"
            f"volume={-max(0.0, source_db_below_voice - (6.0 if dynamic_ducking else 0.0)):.2f}dB[source_pre]"
        )
        filters.append(source_pre)
        if dynamic_ducking:
            filters.append(
                f"[source_pre][voice_sc_{sidechain_index}]sidechaincompress=threshold={duck_threshold}:ratio={duck_ratio}:"
                f"attack={duck_attack_ms}:release={duck_release_ms}[source]"
            )
            sidechain_index += 1
        else:
            filters.append("[source_pre]anull[source]")
        labels.append("[source]")

    if bgm_path and Path(bgm_path).exists():
        bgm_idx = next_input
        inputs.extend(["-stream_loop", "-1", "-i", bgm_path])
        filters.append(
            f"[{bgm_idx}:a]atrim=duration={voice_duration:.2f},"
            f"afade=t=in:d=1,afade=t=out:st={max(voice_duration - 1, 0):.2f}:d=1,"
            f"volume={-max(0.0, bgm_db_below_voice - (6.0 if dynamic_ducking else 0.0)):.2f}dB[bgm_pre]"
        )
        if dynamic_ducking:
            filters.append(
                f"[bgm_pre][voice_sc_{sidechain_index}]sidechaincompress=threshold={duck_threshold}:ratio={duck_ratio}:"
                f"attack={duck_attack_ms}:release={duck_release_ms}[bgm]"
            )
            sidechain_index += 1
        else:
            filters.append("[bgm_pre]anull[bgm]")
        labels.append("[bgm]")

    if len(labels) == 1:
        cmd = ["ffmpeg", "-y", "-i", voice_path, "-c:a", "aac", "-b:a", "192k", out_path]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if proc.returncode != 0:
            raise RuntimeError(f"mix failed: {proc.stderr[:500]}")
        return out_path

    filters.append(
        "".join(labels)
        + f"amix=inputs={len(labels)}:duration=first:dropout_transition=0[out]"
    )
    cmd = [
        "ffmpeg", "-y",
        *inputs,
        "-filter_complex", ";".join(filters),
        "-map", "[out]",
        "-c:a", "aac", "-b:a", "192k",
        out_path,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if proc.returncode != 0:
        if bgm_path and Path(bgm_path).exists() and not source_audio_path:
            return mix_voice_and_bgm(
                voice_path,
                bgm_path,
                out_path,
                voice_duration,
                voice_target_lufs=voice_target_lufs,
                bgm_db_below_voice=bgm_db_below_voice,
                dynamic_ducking=False,
            )
        cmd2 = ["ffmpeg", "-y", "-i", voice_path, "-c:a", "aac", "-b:a", "192k", out_path]
        proc2 = subprocess.run(cmd2, capture_output=True, text=True, timeout=120)
        if proc2.returncode != 0:
            raise RuntimeError(f"mix failed: {proc.stderr[:500]}")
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
