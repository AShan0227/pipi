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

import json
import os
import subprocess
import wave
from pathlib import Path

from audio.bgm.library import pick_bgm
from audio.mixer import mix_voice_and_bgm, mix_voice_bgm_and_source
from core.segment_alignment import action_units_by_segment
from core.state import PipiState, RenderOutput
from rendering.layout import apply_editorial_layout
from rendering.montage import montage_video_filter
from rendering.subtitle import build_ass_from_state, inter_segment_gap_seconds


def _ffmpeg_with_libass() -> str:
    """优先用 imageio-ffmpeg 自带的 binary（带 libass）"""
    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).exists():
            return exe
    except ImportError:
        pass
    return "ffmpeg"


def _wav_duration(path: str) -> float:
    try:
        with wave.open(path, "rb") as w:
            return w.getnframes() / w.getframerate()
    except Exception:
        return 0.0


def _media_duration(path: Path) -> float:
    proc = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=nw=1:nk=1",
            str(path),
        ],
        capture_output=True,
        text=True,
        timeout=20,
    )
    if proc.returncode != 0:
        return 0.0
    try:
        return max(0.0, float(proc.stdout.strip()))
    except Exception:
        return 0.0


def _subtitle_config(state: PipiState) -> dict:
    output_cfg = ((state.config or {}).get("output", {}) if state and state.config else {}) or {}
    return dict(output_cfg.get("subtitles") or (state.config or {}).get("subtitles", {}) or {})


def _subtitle_video_filter(state: PipiState, rel_ass: str) -> str:
    cfg = _subtitle_config(state)
    filters: list[str] = []
    mask_cfg = cfg.get("source_subtitle_mask") or cfg.get("hard_subtitle_mask") or {}
    if not isinstance(mask_cfg, dict):
        mask_cfg = {}
    should_mask = bool(
        cfg.get("mask_source_subtitles")
        or cfg.get("cover_source_subtitles")
        or mask_cfg.get("enabled")
    )
    if should_mask:
        _width, height = state.storyboard.resolution if state.storyboard else (1080, 1920)
        try:
            y = float(mask_cfg.get("y", cfg.get("mask_y", 0.835)))
        except Exception:
            y = 0.835
        try:
            h = float(mask_cfg.get("height", cfg.get("mask_height", 0.165)))
        except Exception:
            h = 0.165
        if 0 < y < 1:
            y = height * y
        if 0 < h <= 1:
            h = height * h
        y_px = max(0, min(height - 1, round(y)))
        h_px = max(1, min(height - y_px, round(h)))
        color = str(mask_cfg.get("color", cfg.get("mask_color", "black")) or "black")
        try:
            alpha = float(mask_cfg.get("alpha", cfg.get("mask_alpha", 1.0)) or 1.0)
        except Exception:
            alpha = 1.0
        alpha = max(0.0, min(1.0, alpha))
        filters.append(f"drawbox=x=0:y={y_px}:w=iw:h={h_px}:color={color}@{alpha}:t=fill")
    filters.append(f"subtitles={rel_ass}")
    return ",".join(filters)


def timeline_transition_config(state: PipiState | None) -> dict:
    output_cfg = ((state.config or {}).get("output", {}) if state and state.config else {}) or {}
    cfg = dict(output_cfg.get("timeline_transitions") or {})
    cfg.setdefault("enabled", False)
    cfg.setdefault("mode", "fade_handles")
    cfg.setdefault("duration_seconds", 0.12)
    cfg.setdefault("apply_to_engines", ["broll", "clip_search", "screenshot", "screen_capture", "code_video"])
    return cfg


def timeline_transitions_enabled(state: PipiState | None) -> bool:
    cfg = timeline_transition_config(state)
    return bool(cfg.get("enabled", False)) and str(cfg.get("mode", "fade_handles")) != "hard_cut"


def _transition_engine_set(value: object) -> set[str]:
    if isinstance(value, (list, tuple, set)):
        return {str(item).strip() for item in value if str(item).strip()}
    if isinstance(value, str):
        return {item.strip() for item in value.split(",") if item.strip()}
    return set()


def _timeline_transition_filter(base_filter: str, *, shot, state: PipiState | None, duration: float) -> str:
    """Consume transition_in/out without changing total duration.

    We intentionally start with fade handles instead of overlapping xfade so
    narration/subtitle timing remains locked to the segment timeline.
    """
    if not shot or not timeline_transitions_enabled(state) or duration <= 0.35:
        return base_filter
    cfg = timeline_transition_config(state)
    engines = _transition_engine_set(cfg.get("apply_to_engines"))
    if engines and str(getattr(shot, "visual_engine", "") or "") not in engines:
        return base_filter
    try:
        fade = float(cfg.get("duration_seconds", 0.12))
    except Exception:
        fade = 0.12
    fade = max(0.04, min(0.24, fade, duration / 5))
    filters = [base_filter]
    transition_in = str(getattr(shot, "transition_in", "") or "").lower()
    transition_out = str(getattr(shot, "transition_out", "") or "").lower()
    if transition_in in {"fade", "slide", "wipe", "zoom"}:
        filters.append(f"fade=t=in:st=0:d={fade:.3f}")
    if transition_out in {"fade", "slide", "wipe", "zoom"}:
        filters.append(f"fade=t=out:st={max(0.0, duration - fade):.3f}:d={fade:.3f}")
    return ",".join(filters)


def _adjust_clip(
    in_path: str,
    target_duration: float,
    out_path: str,
    *,
    fps: int = 30,
    width: int | None = None,
    height: int | None = None,
    shot=None,
    state: PipiState | None = None,
) -> str:
    """把视频时长调整到 target_duration（loop 或截断），强制统一 fps + sar
    统一参数对后续 concat 至关重要，否则会卡顿。
    """
    if width and height:
        vf = (
            f"fps={fps},"
            f"scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},setsar=1"
        )
    else:
        vf = f"fps={fps},setsar=1"
    vf = montage_video_filter(vf, shot=shot, state=state, duration=target_duration)
    vf = _timeline_transition_filter(vf, shot=shot, state=state, duration=target_duration)

    cmd = [
        "ffmpeg", "-y",
        "-stream_loop", "-1",
        "-i", in_path,
        "-t", f"{target_duration:.3f}",
        "-vf", vf,
        "-c:v", "libx264",
        "-preset", "fast",
        "-pix_fmt", "yuv420p",
        "-r", str(fps),
        "-g", str(fps),                   # 1s 一个 keyframe，concat 流畅
        "-an",
        out_path,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if proc.returncode != 0:
        raise RuntimeError(f"adjust_clip failed: {proc.stderr[:500]}")
    return out_path


def _concat_videos(parts: list[str], out_path: str, work_dir: Path, *, force_reencode: bool = True) -> str:
    """concat - 默认强制重编码以保证流畅（避免 PTS 跳跃）

    用 concat filter (filter_complex) 而不是 demuxer，时间戳重新生成
    """
    list_file = work_dir / "concat_list.txt"
    list_file.write_text("\n".join(f"file '{Path(p).resolve()}'" for p in parts))

    if force_reencode:
        # 用 concat filter，重新计算 PTS - 没有跳跃
        n = len(parts)
        inputs = []
        filter_parts = []
        for i, p in enumerate(parts):
            inputs.extend(["-i", p])
            filter_parts.append(f"[{i}:v]")
        filter_complex = "".join(filter_parts) + f"concat=n={n}:v=1:a=0[outv]"
        cmd = [
            "ffmpeg", "-y",
            *inputs,
            "-filter_complex", filter_complex,
            "-map", "[outv]",
            "-c:v", "libx264",
            "-preset", "fast",
            "-pix_fmt", "yuv420p",
            "-r", "30",
            out_path,
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        if proc.returncode == 0:
            return out_path
        # 失败回落到 demuxer copy
    cmd = [
        "ffmpeg", "-y",
        "-f", "concat", "-safe", "0",
        "-i", str(list_file),
        "-c", "copy",
        out_path,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    if proc.returncode != 0:
        cmd2 = [
            "ffmpeg", "-y",
            "-f", "concat", "-safe", "0",
            "-i", str(list_file),
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", "30", "-an",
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


def _source_audio_from_shot(shot) -> tuple[str | None, float | None, str | None]:
    for item in getattr(shot, "sfx_overlay", []) or []:
        if not isinstance(item, str):
            continue
        try:
            payload = json.loads(item)
        except Exception:
            continue
        if not isinstance(payload, dict) or payload.get("kind") != "source_audio":
            continue
        path = str(payload.get("path") or "")
        if not path or not Path(path).exists():
            continue
        try:
            db_below = float(payload.get("db_below_voice"))
        except Exception:
            db_below = None
        policy = str(payload.get("policy") or "")
        return path, db_below, policy
    return None, None, None


def _shot_script_action_unit_id(shot) -> str:
    explicit = str(getattr(shot, "action_unit_id", "") or "").strip()
    if explicit:
        return explicit
    raw = str(getattr(shot, "visual_prompt", "") or "").strip()
    if not raw.startswith("{"):
        return ""
    try:
        payload = json.loads(raw)
    except Exception:
        return ""
    if not isinstance(payload, dict):
        return ""
    return str(payload.get("script_action_unit_id") or "").strip()


def _shot_timing_weight(shot, script_units_by_id: dict[str, object]) -> float:
    unit_id = _shot_script_action_unit_id(shot)
    if unit_id and unit_id in script_units_by_id:
        unit = script_units_by_id[unit_id]
        try:
            duration_ms = float(getattr(unit, "duration_ms", 0) or 0)
        except Exception:
            duration_ms = 0.0
        if duration_ms > 0:
            return max(0.35, duration_ms / 1000.0)
    try:
        return max(0.35, float(getattr(shot, "duration", 0.0) or 0.0))
    except Exception:
        return 0.35


def _audio_mix_config(state: PipiState | None) -> dict:
    output_cfg = ((state.config or {}).get("output", {}) if state and state.config else {}) or {}
    cfg = dict(output_cfg.get("audio") or {})
    cfg.setdefault("dynamic_ducking", True)
    cfg.setdefault("duck_threshold", 0.045)
    cfg.setdefault("duck_ratio", 8.0)
    cfg.setdefault("duck_attack_ms", 25)
    cfg.setdefault("duck_release_ms", 420)
    return cfg


def _adjust_audio_clip(
    in_path: str,
    target_duration: float,
    out_path: str,
    *,
    db_below_voice: float | None = None,
    policy: str | None = None,
) -> str:
    """Trim or pad a source-audio stem to the final shot duration."""
    normalized_policy = str(policy or "duck").strip().lower()
    fade_in = 0.18
    fade_out = 0.26
    if normalized_policy == "ambience_under":
        fade_in, fade_out = 0.45, 0.55
    elif normalized_policy == "nat_pop":
        fade_in, fade_out = 0.06, 0.18
    elif normalized_policy in {"sot_quote", "voice_under", "feature"}:
        fade_in, fade_out = 0.10, 0.20
    fade_in = max(0.02, min(fade_in, target_duration / 4))
    fade_out = max(0.02, min(fade_out, target_duration / 4))
    filters = [
        "apad",
        f"atrim=duration={target_duration:.3f}",
        "asetpts=PTS-STARTPTS",
        f"afade=t=in:d={fade_in:.3f}",
        f"afade=t=out:st={max(0.0, target_duration - fade_out):.3f}:d={fade_out:.3f}",
    ]
    if db_below_voice is not None:
        filters.append(f"volume={-max(0.0, float(db_below_voice)):.2f}dB")
    cmd = [
        "ffmpeg", "-y",
        "-i", in_path,
        "-t", f"{target_duration:.3f}",
        "-af", ",".join(filters),
        "-c:a", "aac",
        "-b:a", "128k",
        out_path,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
    if proc.returncode != 0:
        raise RuntimeError(f"adjust_audio_clip failed: {proc.stderr[:500]}")
    return out_path


def _shots_by_segment(storyboard) -> dict[str, list]:
    from collections import defaultdict

    grouped: dict[str, list] = defaultdict(list)
    for shot in sorted(storyboard.shots, key=lambda item: item.order):
        grouped[shot.segment_id].append(shot)
    return grouped


def _encode_delivery_video(in_path: Path, out_path: Path, bitrate: str) -> None:
    cmd = [
        "ffmpeg", "-y",
        "-i", str(in_path),
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-b:v", bitrate,
        "-c:a", "copy",
        str(out_path),
    ]
    subprocess.run(cmd, capture_output=True, text=True, timeout=600, check=True)


def compose_video(state: PipiState, out_path: Path) -> RenderOutput:
    sb = state.storyboard
    if sb is None:
        raise RuntimeError("缺少 storyboard")
    width, height = sb.resolution

    work_dir = out_path.parent / "_work"
    work_dir.mkdir(parents=True, exist_ok=True)
    bitrate = str(state.config.get("output", {}).get("default_bitrate", "8M"))

    # 1) voice clips by segment_id
    voice_by_seg = {vc.segment_id: vc for vc in state.voice_clips}
    action_units_by_seg = action_units_by_segment(state.action_units)

    # 2) 给每个 segment 生成对应的合成视频段
    # storyboard.shots 可能多个 shot 对应一个 segment - 我们按 segment 聚合
    shots_by_seg = _shots_by_segment(sb)

    segment_videos: list[str] = []
    voice_parts: list[str] = []
    source_audio_parts: list[str] = []
    source_audio_db_values: list[float] = []
    has_source_audio = False
    total_duration = 0.0

    # 段间停顿：第一段不加，最后一段不加，中间段可配置（自然换气感）
    inter_gap = inter_segment_gap_seconds(state)
    segments = list(state.final_script.segments)
    for idx, seg in enumerate(segments):
        vc = voice_by_seg.get(seg.seg_id)
        if vc is None:
            continue
        is_last = idx == len(segments) - 1
        gap = 0.0 if is_last else inter_gap
        seg_duration = vc.duration + gap
        seg_shots = shots_by_seg.get(seg.seg_id, [])
        if not seg_shots:
            # 没分镜时用本地结构动画兜底，不再生成旧 code_video 文字卡。
            from core.state import Shot
            from expression.visual.vibe_motion import render as render_vibe_motion
            fake_shot = Shot(
                segment_id=seg.seg_id, order=0, duration=seg_duration,
                visual_engine="vibe_motion", visual_prompt=seg.text[:120],
            )
            tmp_path = work_dir / f"seg_{seg.seg_id}_fallback.mp4"
            render_vibe_motion(fake_shot, str(tmp_path), state)
            seg_shots = [fake_shot]
            fake_shot.asset_path = str(tmp_path)

        # 按 action-unit 的相对时长分配 segment 内多个 shot。没有 action-unit
        # 绑定时仍回落到原 shot.duration 权重，保持旧链路兼容。
        segment_units = {unit.unit_id: unit for unit in action_units_by_seg.get(seg.seg_id, [])}
        shot_weights = [_shot_timing_weight(sh, segment_units) for sh in seg_shots]
        shot_dur_total = sum(shot_weights) or seg_duration
        per_shot: list[str] = []
        per_shot_source_audio: list[str] = []
        accum = 0.0
        for i, sh in enumerate(seg_shots):
            if not sh.asset_path:
                continue
            ratio = shot_weights[i] / shot_dur_total
            target = seg_duration * ratio if i < len(seg_shots) - 1 else (seg_duration - accum)
            target = max(target, 0.4)
            accum += target
            adjusted = work_dir / f"adj_{sh.shot_id}.mp4"
            _adjust_clip(
                sh.asset_path,
                target,
                str(adjusted),
                fps=sb.fps,
                width=width,
                height=height,
                shot=sh,
                state=state,
            )
            per_shot.append(str(adjusted))

            source_path, db_below, policy = _source_audio_from_shot(sh)
            source_part = work_dir / f"srcaud_{sh.shot_id}.m4a"
            if source_path:
                try:
                    _adjust_audio_clip(source_path, target, str(source_part), db_below_voice=db_below, policy=policy)
                    has_source_audio = True
                    if db_below is not None:
                        source_audio_db_values.append(db_below)
                except Exception as e:
                    state.add_error(
                        agent="render",
                        severity="warning",
                        message=f"source audio align skipped for {sh.shot_id}: {e}",
                    )
                    _silence(target, str(source_part))
            else:
                _silence(target, str(source_part))
            per_shot_source_audio.append(str(source_part))

        if not per_shot:
            continue
        seg_video = work_dir / f"seg_{seg.seg_id}.mp4"
        if len(per_shot) == 1:
            # 复制 即可
            subprocess.run(["cp", per_shot[0], str(seg_video)], check=True)
        else:
            _concat_videos(per_shot, str(seg_video), work_dir)

        segment_videos.append(str(seg_video))
        source_audio_parts.extend(per_shot_source_audio)
        voice_parts.append(vc.audio_path)
        if gap > 0:
            sil = work_dir / f"sil_{seg.seg_id}.wav"
            _silence(gap, str(sil))
            voice_parts.append(str(sil))
            src_sil = work_dir / f"srcsil_{seg.seg_id}.wav"
            _silence(gap, str(src_sil))
            source_audio_parts.append(str(src_sil))
        total_duration += seg_duration

    if not segment_videos:
        raise RuntimeError("没有可合成的 segment")

    # 3) concat 所有 segment 视频
    concat_video = work_dir / "concat_video.mp4"
    _concat_videos(segment_videos, str(concat_video), work_dir)

    # 4) concat 所有 voice
    concat_voice = work_dir / "concat_voice.m4a"
    _concat_audios(voice_parts, str(concat_voice), work_dir)

    concat_source_audio: Path | None = None
    if source_audio_parts and has_source_audio:
        concat_source_audio = work_dir / "concat_source_audio.m4a"
        _concat_audios(source_audio_parts, str(concat_source_audio), work_dir)

    # 5) 找 BGM 并 mix
    bgm_path = None
    try:
        bgm_path = pick_bgm(state)
    except Exception:
        bgm_path = None

    final_audio = work_dir / "final_audio.m4a"
    audio_mix_cfg = _audio_mix_config(state)
    if concat_source_audio and concat_source_audio.exists():
        try:
            film_cfg = ((state.config or {}).get("film_explainer", {}) or {})
            output_audio_cfg = (((state.config or {}).get("output", {}) or {}).get("audio", {}) or {})
            source_db = float(
                output_audio_cfg.get(
                    "source_audio_db_below_voice",
                    film_cfg.get("source_audio_db_below_voice", 22.0),
                )
            )
        except Exception:
            source_db = 22.0
        mix_voice_bgm_and_source(
            str(concat_voice),
            bgm_path if bgm_path and Path(bgm_path).exists() else None,
            str(concat_source_audio),
            str(final_audio),
            total_duration,
            bgm_db_below_voice=float(audio_mix_cfg.get("bgm_db_below_voice", 14.0)),
            source_db_below_voice=source_db,
            dynamic_ducking=bool(audio_mix_cfg.get("dynamic_ducking", True)),
            duck_threshold=float(audio_mix_cfg.get("duck_threshold", 0.045)),
            duck_ratio=float(audio_mix_cfg.get("duck_ratio", 8.0)),
            duck_attack_ms=int(audio_mix_cfg.get("duck_attack_ms", 25)),
            duck_release_ms=int(audio_mix_cfg.get("duck_release_ms", 420)),
        )
    elif bgm_path and Path(bgm_path).exists():
        mix_voice_and_bgm(
            str(concat_voice),
            bgm_path,
            str(final_audio),
            total_duration,
            bgm_db_below_voice=float(audio_mix_cfg.get("bgm_db_below_voice", 14.0)),
            dynamic_ducking=bool(audio_mix_cfg.get("dynamic_ducking", True)),
            duck_threshold=float(audio_mix_cfg.get("duck_threshold", 0.045)),
            duck_ratio=float(audio_mix_cfg.get("duck_ratio", 8.0)),
            duck_attack_ms=int(audio_mix_cfg.get("duck_attack_ms", 25)),
            duck_release_ms=int(audio_mix_cfg.get("duck_release_ms", 420)),
        )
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

    # 6.5) Optional show layout: main video window + subtitle band + bottom title.
    # It must run before ASS subtitles so captions can sit between the video and title.
    subtitle_source = pre_subtitle
    layout_video = work_dir / "layout_pre_sub.mp4"
    if apply_editorial_layout(pre_subtitle, layout_video, state):
        subtitle_source = layout_video

    # 7) 烧字幕（如果生成了 ASS）
    ass_path = work_dir / "subs.ass"
    has_subs = False
    try:
        build_ass_from_state(state, ass_path)
        has_subs = ass_path.exists() and ass_path.stat().st_size > 0
    except Exception as e:
        state.add_error(agent="render", severity="warning", message=f"ass build: {e}")

    if has_subs:
        # 字幕烧字必须用带 libass 的 ffmpeg
        ff = _ffmpeg_with_libass()
        # ass filter 路径需要相对当前 cwd 或转义；用 chdir 简化
        rel_ass = os.path.relpath(ass_path, work_dir)
        cmd = [
            ff, "-y",
            "-i", os.path.relpath(subtitle_source, work_dir),
            "-vf", _subtitle_video_filter(state, rel_ass),
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-b:v", bitrate,
            "-c:a", "copy",
            os.path.relpath(out_path, work_dir),
        ]
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=600,
            cwd=str(work_dir),
        )
        if proc.returncode != 0:
            state.add_error(
                agent="render", severity="warning",
                message=f"subs burn failed (fallback to no-subs): {proc.stderr[:300]}",
            )
            _encode_delivery_video(subtitle_source, out_path, bitrate)
            has_subs = False
    else:
        _encode_delivery_video(subtitle_source, out_path, bitrate)

    # 元信息
    size_b = out_path.stat().st_size if out_path.exists() else 0
    aspect = state.target_aspect
    res = sb.resolution
    actual_duration = _media_duration(out_path) or total_duration
    return RenderOutput(
        video_path=str(out_path),
        audio_path=str(final_audio),
        duration=actual_duration,
        resolution=res,
        aspect=aspect,
        file_size_bytes=size_b,
        has_subtitles=has_subs,
        subtitle_path=str(ass_path) if has_subs else None,
    )
