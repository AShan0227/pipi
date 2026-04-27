"""时间线合成 - 把 voice + shots + bgm + subtitle 拼成最终 mp4

用 ffmpeg 直接 concat + mix，避免 moviepy 的依赖问题。

策略：
1. 把每个 shot 视频 (静音) 调整到与对应 segment 配音的时长一致
2. 顺序 concat 所有 shot
3. 把所有 voice 拼成一条音轨（每条 segment 后接一小段静音）
4. mix BGM (音量 -15dB) + voice
5. 烧字幕（ASS）
"""
from __future__ import annotations

import subprocess
import wave
from pathlib import Path

from core.state import PipiState, RenderOutput
from rendering.subtitle import build_ass_from_state
from audio.mixer import mix_voice_and_bgm
from audio.bgm.library import pick_bgm


def _wav_duration(path: str) -> float:
    try:
        with wave.open(path, "rb") as w:
            return w.getnframes() / w.getframerate()
    except Exception:
        return 0.0


def _adjust_clip(in_path: str, target_duration: float, out_path: str) -> str:
    """把视频时长调整到 target_duration（loop 或截断）"""
    cmd = [
        "ffmpeg", "-y",
        "-stream_loop", "-1",
        "-i", in_path,
        "-t", f"{target_duration:.3f}",
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-an",
        out_path,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if proc.returncode != 0:
        raise RuntimeError(f"adjust_clip failed: {proc.stderr[:500]}")
    return out_path


def _concat_videos(parts: list[str], out_path: str, work_dir: Path) -> str:
    """concat demuxer"""
    list_file = work_dir / "concat_list.txt"
    list_file.write_text("\n".join(f"file '{Path(p).resolve()}'" for p in parts))
    cmd = [
        "ffmpeg", "-y",
        "-f", "concat", "-safe", "0",
        "-i", str(list_file),
        "-c", "copy",
        out_path,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    if proc.returncode != 0:
        # fallback - 重编码
        cmd2 = [
            "ffmpeg", "-y",
            "-f", "concat", "-safe", "0",
            "-i", str(list_file),
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-an",
            out_path,
        ]
        proc2 = subprocess.run(cmd2, capture_output=True, text=True, timeout=300)
        if proc2.returncode != 0:
            raise RuntimeError(f"concat failed: {proc2.stderr[:500]}")
    return out_path


def _concat_audios(parts: list[str], out_path: str, work_dir: Path) -> str:
    """音频 concat"""
    list_file = work_dir / "audio_concat.txt"
    list_file.write_text("\n".join(f"file '{Path(p).resolve()}'" for p in parts))
    cmd = [
        "ffmpeg", "-y",
        "-f", "concat", "-safe", "0",
        "-i", str(list_file),
        "-c:a", "aac", "-b:a", "192k",
        out_path,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if proc.returncode != 0:
        raise RuntimeError(f"audio concat failed: {proc.stderr[:500]}")
    return out_path


def _silence(duration: float, out_path: str) -> str:
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", "anullsrc=channel_layout=mono:sample_rate=44100",
        "-t", f"{duration:.3f}",
        out_path,
    ]
    subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=True)
    return out_path


def compose_video(state: PipiState, out_path: Path) -> RenderOutput:
    sb = state.storyboard
    if sb is None:
        raise RuntimeError("缺少 storyboard")

    work_dir = out_path.parent / "_work"
    work_dir.mkdir(parents=True, exist_ok=True)

    # 1) voice clips by segment_id
    voice_by_seg = {vc.segment_id: vc for vc in state.voice_clips}

    # 2) 给每个 segment 生成对应的合成视频段
    # storyboard.shots 可能多个 shot 对应一个 segment - 我们按 segment 聚合
    from collections import defaultdict
    shots_by_seg: dict[str, list] = defaultdict(list)
    for sh in sb.shots:
        shots_by_seg[sh.segment_id].append(sh)

    segment_videos: list[str] = []
    voice_parts: list[str] = []
    total_duration = 0.0

    for seg in state.final_script.segments:
        vc = voice_by_seg.get(seg.seg_id)
        if vc is None:
            continue
        seg_duration = vc.duration + 0.2  # 段间小停顿
        seg_shots = shots_by_seg.get(seg.seg_id, [])
        if not seg_shots:
            # 没分镜，用 code_video 兜底（应该不会发生，但稳一点）
            from expression.visual.code_video import render as cv
            from core.state import Shot
            fake_shot = Shot(
                segment_id=seg.seg_id, order=0, duration=seg_duration,
                visual_engine="code_video", visual_prompt=seg.text[:50],
            )
            tmp_path = work_dir / f"seg_{seg.seg_id}_fallback.mp4"
            cv(fake_shot, str(tmp_path), state)
            seg_shots = [fake_shot]
            fake_shot.asset_path = str(tmp_path)

        # 按 shot 的相对时长分配 segment 内时长
        shot_dur_total = sum(sh.duration for sh in seg_shots) or seg_duration
        per_shot: list[str] = []
        accum = 0.0
        for i, sh in enumerate(seg_shots):
            if not sh.asset_path:
                continue
            ratio = sh.duration / shot_dur_total
            target = seg_duration * ratio if i < len(seg_shots) - 1 else (seg_duration - accum)
            target = max(target, 0.4)
            accum += target
            adjusted = work_dir / f"adj_{sh.shot_id}.mp4"
            _adjust_clip(sh.asset_path, target, str(adjusted))
            per_shot.append(str(adjusted))

        if not per_shot:
            continue
        seg_video = work_dir / f"seg_{seg.seg_id}.mp4"
        if len(per_shot) == 1:
            # 复制 即可
            subprocess.run(["cp", per_shot[0], str(seg_video)], check=True)
        else:
            _concat_videos(per_shot, str(seg_video), work_dir)

        segment_videos.append(str(seg_video))
        # voice 后加 0.2s 静音
        voice_parts.append(vc.audio_path)
        sil = work_dir / f"sil_{seg.seg_id}.wav"
        _silence(0.2, str(sil))
        voice_parts.append(str(sil))
        total_duration += seg_duration

    if not segment_videos:
        raise RuntimeError("没有可合成的 segment")

    # 3) concat 所有 segment 视频
    concat_video = work_dir / "concat_video.mp4"
    _concat_videos(segment_videos, str(concat_video), work_dir)

    # 4) concat 所有 voice
    concat_voice = work_dir / "concat_voice.m4a"
    _concat_audios(voice_parts, str(concat_voice), work_dir)

    # 5) 找 BGM 并 mix
    bgm_path = None
    try:
        bgm_path = pick_bgm(state)
    except Exception:
        bgm_path = None

    final_audio = work_dir / "final_audio.m4a"
    if bgm_path and Path(bgm_path).exists():
        mix_voice_and_bgm(str(concat_voice), bgm_path, str(final_audio), total_duration)
    else:
        # 直接用 voice 作为最终音频
        subprocess.run(["cp", str(concat_voice), str(final_audio)], check=True)

    # 6) 合视频+音频
    pre_subtitle = work_dir / "pre_sub.mp4"
    cmd = [
        "ffmpeg", "-y",
        "-i", str(concat_video),
        "-i", str(final_audio),
        "-c:v", "copy",
        "-c:a", "aac", "-b:a", "192k",
        "-shortest",
        str(pre_subtitle),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    if proc.returncode != 0:
        raise RuntimeError(f"merge a/v failed: {proc.stderr[:500]}")

    # 7) 烧字幕（如果生成了 ASS）
    ass_path = work_dir / "subs.ass"
    has_subs = False
    try:
        build_ass_from_state(state, ass_path)
        has_subs = ass_path.exists() and ass_path.stat().st_size > 0
    except Exception as e:
        state.add_error(agent="render", severity="warning", message=f"ass build: {e}")

    if has_subs:
        cmd = [
            "ffmpeg", "-y",
            "-i", str(pre_subtitle),
            "-vf", f"ass={ass_path}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "copy",
            str(out_path),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        if proc.returncode != 0:
            # 字幕烧失败就直接用 pre_subtitle
            subprocess.run(["cp", str(pre_subtitle), str(out_path)], check=True)
            has_subs = False
    else:
        subprocess.run(["cp", str(pre_subtitle), str(out_path)], check=True)

    # 元信息
    size_b = out_path.stat().st_size if out_path.exists() else 0
    aspect = state.target_aspect
    res = sb.resolution
    return RenderOutput(
        video_path=str(out_path),
        duration=total_duration,
        resolution=res,
        aspect=aspect,
        file_size_bytes=size_b,
        has_subtitles=has_subs,
        subtitle_path=str(ass_path) if has_subs else None,
    )
