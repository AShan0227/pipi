#!/usr/bin/env python3
"""Independent QC pass for the Ziying Feihua poetry/film montage prototype."""
from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
from pathlib import Path
from typing import Any

import yaml


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = ROOT / "config" / "ziying_feihua_qc.yaml"


def run(cmd: list[str], *, timeout: int = 240) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError(f"{cmd[0]} failed: {(proc.stderr or proc.stdout)[-1200:]}")
    return proc


def load_config(path: Path) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def ffprobe(path: Path) -> dict[str, Any]:
    proc = run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration,size,format_name,bit_rate:stream=index,codec_type,codec_name,width,height,avg_frame_rate,channels,sample_rate,bit_rate",
            "-of",
            "json",
            str(path),
        ]
    )
    return json.loads(proc.stdout)


def issue(issues: list[dict[str, Any]], severity: str, rule_id: str, message: str, **extra: Any) -> None:
    payload = {"severity": severity, "rule_id": rule_id, "message": message}
    payload.update(extra)
    issues.append(payload)


def ratio_label(width: int, height: int) -> str:
    if width <= 0 or height <= 0:
        return "unknown"
    gcd = math.gcd(width, height)
    return f"{width // gcd}:{height // gcd}"


def stream_value(stream: dict[str, Any], key: str, default: Any = None) -> Any:
    value = stream.get(key)
    return default if value in (None, "") else value


def parse_float(pattern: str, text: str) -> float | None:
    match = re.search(pattern, text)
    if not match:
        return None
    try:
        return float(match.group(1))
    except Exception:
        return None


def parse_last_float(pattern: str, text: str) -> float | None:
    matches = re.findall(pattern, text)
    if not matches:
        return None
    try:
        return float(matches[-1])
    except Exception:
        return None


def volumedetect(path: Path) -> dict[str, float | None]:
    proc = run(["ffmpeg", "-hide_banner", "-i", str(path), "-af", "volumedetect", "-f", "null", "-"], timeout=180)
    text = proc.stderr + proc.stdout
    return {
        "audio_sample_count": parse_last_float(r"n_samples:\s*([0-9.]+)", text),
        "mean_volume_dbfs": parse_last_float(r"mean_volume:\s*([-0-9.]+) dB", text),
        "max_volume_dbfs": parse_last_float(r"max_volume:\s*([-0-9.]+) dB", text),
    }


def detect_durations(path: Path, filter_args: list[str], pattern: str) -> tuple[float, float, list[float]]:
    proc = run(["ffmpeg", "-hide_banner", "-i", str(path), *filter_args, "-f", "null", "-"], timeout=240)
    text = proc.stderr + proc.stdout
    durations: list[float] = []
    for match in re.finditer(pattern, text):
        try:
            durations.append(float(match.group(1)))
        except Exception:
            pass
    return round(sum(durations), 3), round(max(durations, default=0.0), 3), durations


def subtitle_metrics(path: Path) -> dict[str, Any]:
    import pysubs2

    subs = pysubs2.load(str(path))
    events = sorted((event.start, event.end, event.plaintext.strip()) for event in subs.events if event.end > event.start)
    gaps: list[float] = []
    cursor = 0
    lengths: list[int] = []
    durations: list[float] = []
    for start, end, text in events:
        if start > cursor:
            gaps.append((start - cursor) / 1000)
        cursor = max(cursor, end)
        clean = re.sub(r"\s+", "", text)
        lengths.append(len(clean))
        durations.append((end - start) / 1000)
    return {
        "subtitle_event_count": len(events),
        "subtitle_max_visible_chars": max(lengths, default=0),
        "subtitle_min_duration_seconds": round(min(durations, default=0.0), 3),
        "subtitle_max_duration_seconds": round(max(durations, default=0.0), 3),
        "subtitle_max_gap_seconds": round(max(gaps, default=0.0), 3),
    }


def dialogue_lock_metrics(run_dir: Path, issues: list[dict[str, Any]]) -> dict[str, Any]:
    manifest = run_dir / "dialogue_lock_manifest.json"
    if not manifest.exists():
        return {"dialogue_lock_manifest": "", "dialogue_lock_segment_count": 0}
    try:
        payload = json.loads(manifest.read_text(encoding="utf-8"))
    except Exception as exc:
        issue(issues, "error", "dialogue_lock_manifest_invalid", f"台词锁定 manifest 不是有效 JSON：{exc}")
        return {"dialogue_lock_manifest": str(manifest), "dialogue_lock_segment_count": 0}

    segments = list(payload.get("segments") or [])
    required_keys = {"source", "start", "end", "line"}
    missing_required = 0
    missing_evidence = 0
    title_only_matches = 0
    for segment in segments:
        if not required_keys.issubset(segment):
            missing_required += 1
        if not str(segment.get("evidence") or "").strip():
            missing_evidence += 1
        evidence = str(segment.get("evidence") or "")
        if str(segment.get("match_kind") or "") == "title" or "标题命中" in evidence:
            title_only_matches += 1
    if not segments:
        issue(issues, "error", "dialogue_lock_empty", "台词锁定 manifest 没有片段")
    if missing_required:
        issue(issues, "error", "dialogue_lock_required_fields", f"有 {missing_required} 段缺少 source/start/end/line")
    if missing_evidence:
        issue(issues, "warn", "dialogue_lock_evidence", f"有 {missing_evidence} 段缺少台词/字幕来源证据")
    if title_only_matches:
        issue(issues, "error", "dialogue_lock_title_only", f"有 {title_only_matches} 段只是标题命中，不是台词命中")
    return {
        "dialogue_lock_manifest": str(manifest),
        "dialogue_lock_segment_count": len(segments),
        "dialogue_lock_missing_required_count": missing_required,
        "dialogue_lock_missing_evidence_count": missing_evidence,
        "dialogue_lock_title_only_count": title_only_matches,
    }


def find_manifest(run_dir: Path, cfg: dict[str, Any]) -> Path | None:
    for name in cfg.get("rights", {}).get("accepted_manifest_files", []):
        candidate = run_dir / str(name)
        if candidate.exists():
            return candidate
    return None


def check_video(args: argparse.Namespace) -> dict[str, Any]:
    cfg = load_config(args.config)
    video = args.video.resolve()
    run_dir = args.run_dir.resolve() if args.run_dir else video.parent
    ass = args.ass.resolve() if args.ass else run_dir / "poetry_overlay.ass"
    bgm = args.bgm.resolve() if args.bgm else run_dir / "bgm_track.m4a"
    voice = run_dir / "voice_track.m4a"

    issues: list[dict[str, Any]] = []
    metrics: dict[str, Any] = {
        "video": str(video),
        "run_dir": str(run_dir),
        "profile": cfg.get("profile"),
        "commercial_mode": bool(args.commercial),
    }

    probe = ffprobe(video)
    streams = probe.get("streams") or []
    video_stream = next((stream for stream in streams if stream.get("codec_type") == "video"), {})
    audio_streams = [stream for stream in streams if stream.get("codec_type") == "audio"]
    fmt = probe.get("format") or {}

    width = int(stream_value(video_stream, "width", 0) or 0)
    height = int(stream_value(video_stream, "height", 0) or 0)
    duration = float(stream_value(fmt, "duration", 0.0) or 0.0)
    aspect = ratio_label(width, height)
    format_name = str(fmt.get("format_name") or "")
    container = "mp4" if "mp4" in format_name or "mov" in format_name else format_name.split(",", 1)[0]
    video_codec = str(video_stream.get("codec_name") or "")
    audio_codec = str(audio_streams[0].get("codec_name") or "") if audio_streams else ""

    metrics.update(
        {
            "container": container,
            "video_codec": video_codec,
            "audio_codec": audio_codec,
            "width": width,
            "height": height,
            "aspect_ratio": aspect,
            "duration_seconds": round(duration, 3),
            "audio_stream_count": len(audio_streams),
        }
    )

    delivery = cfg.get("delivery", {})
    if container not in set(delivery.get("allowed_containers", [])):
        issue(issues, "error", "container", f"容器不是允许格式：{container}")
    if video_codec not in set(delivery.get("allowed_video_codecs", [])):
        issue(issues, "error", "video_codec", f"视频编码不是允许格式：{video_codec}")
    if delivery.get("require_audio") and not audio_streams:
        issue(issues, "error", "audio_required", "最终视频没有音轨")
    if audio_codec and audio_codec not in set(delivery.get("allowed_audio_codecs", [])):
        issue(issues, "warn", "audio_codec", f"音频编码不在推荐列表：{audio_codec}")
    if aspect not in set(delivery.get("allowed_aspect_ratios", [])):
        issue(issues, "warn", "aspect_ratio", f"画幅 {aspect} 不在当前允许列表")
    if width < int(delivery.get("min_width", 0)) or height < int(delivery.get("min_height", 0)):
        issue(issues, "error", "resolution", f"分辨率过低：{width}x{height}")
    if duration < float(delivery.get("min_duration_seconds", 0)):
        issue(issues, "error", "duration_short", f"时长过短：{duration:.2f}s")
    if duration > float(delivery.get("max_duration_seconds", 99999)):
        issue(issues, "warn", "duration_long", f"时长超过目标上限：{duration:.2f}s")

    visual = cfg.get("visual", {})
    black_total, black_max, _ = detect_durations(video, ["-vf", "blackdetect=d=0.30:pic_th=0.98", "-an"], r"black_duration:([0-9.]+)")
    freeze_total, freeze_max, _ = detect_durations(video, ["-vf", "freezedetect=n=-60dB:d=1.0", "-an"], r"freeze_duration:\s*([0-9.]+)")
    metrics.update(
        {
            "black_total_seconds": black_total,
            "black_max_seconds": black_max,
            "freeze_total_seconds": freeze_total,
            "freeze_max_seconds": freeze_max,
        }
    )
    if black_total > float(visual.get("max_total_black_seconds", 999)):
        issue(issues, "error", "black_total", f"黑屏累计过长：{black_total:.2f}s")
    if black_max > float(visual.get("max_single_black_seconds", 999)):
        issue(issues, "error", "black_single", f"单段黑屏过长：{black_max:.2f}s")
    if freeze_total > float(visual.get("max_total_freeze_seconds", 999)):
        issue(issues, "warn", "freeze_total", f"冻结画面累计偏长：{freeze_total:.2f}s")
    if freeze_max > float(visual.get("max_single_freeze_seconds", 999)):
        issue(issues, "warn", "freeze_single", f"单段冻结画面偏长：{freeze_max:.2f}s")

    audio = cfg.get("audio", {})
    if audio_streams:
        final_volume = volumedetect(video)
        silence_total, silence_max, _ = detect_durations(video, ["-af", "silencedetect=n=-35dB:d=1.0", "-vn"], r"silence_duration:\s*([0-9.]+)")
        metrics.update(final_volume)
        metrics["silence_total_seconds"] = silence_total
        metrics["silence_max_seconds"] = silence_max
        mean_volume = final_volume.get("mean_volume_dbfs")
        max_volume = final_volume.get("max_volume_dbfs")
        sample_count = final_volume.get("audio_sample_count")
        if sample_count is not None and sample_count <= 0:
            issue(issues, "error", "final_audio_empty", "最终音轨没有可检测采样")
        if max_volume is not None and max_volume < float(audio.get("final_max_volume_min_dbfs", -999)):
            issue(issues, "error", "final_audio_inaudible", f"最终音频峰值过低：{max_volume:.1f} dBFS")
        if mean_volume is not None and mean_volume < float(audio.get("final_mean_volume_min_dbfs", -999)):
            issue(issues, "warn", "final_audio_quiet", f"最终音频整体偏小：{mean_volume:.1f} dBFS")
        if max_volume is not None and max_volume > float(audio.get("final_max_volume_max_dbfs", 0)):
            issue(issues, "error", "final_audio_peak", f"最终音频峰值过高：{max_volume:.1f} dBFS")
        if silence_total > float(audio.get("max_total_silence_seconds", 999)):
            issue(issues, "warn", "audio_silence", f"静音累计偏长：{silence_total:.2f}s")

    base_montage = run_dir / "base_montage.mp4"
    if audio.get("source_audio_required", False):
        if not base_montage.exists():
            issue(issues, "error", "source_audio_missing", "没有找到用于检查影视原声的 base_montage.mp4")
        else:
            base_volume = volumedetect(base_montage)
            metrics["source_audio_mean_volume_dbfs"] = base_volume.get("mean_volume_dbfs")
            metrics["source_audio_max_volume_dbfs"] = base_volume.get("max_volume_dbfs")
            source_mean = base_volume.get("mean_volume_dbfs")
            source_max = base_volume.get("max_volume_dbfs")
            if source_max is not None and source_max < float(audio.get("source_max_volume_min_dbfs", -999)):
                issue(issues, "error", "source_audio_inaudible", f"影视原声峰值过低：{source_max:.1f} dBFS")
            if source_mean is not None and source_mean < float(audio.get("source_mean_volume_min_dbfs", -999)):
                issue(issues, "warn", "source_audio_quiet", f"影视原声整体偏小：{source_mean:.1f} dBFS")

    if audio.get("bgm_required") and not bgm.exists():
        issue(issues, "error", "bgm_missing", "没有找到 BGM 音轨文件")
    elif bgm.exists():
        bgm_volume = volumedetect(bgm)
        metrics["bgm_track"] = str(bgm)
        metrics["bgm_mean_volume_dbfs"] = bgm_volume.get("mean_volume_dbfs")
        metrics["bgm_max_volume_dbfs"] = bgm_volume.get("max_volume_dbfs")
        bgm_mean = bgm_volume.get("mean_volume_dbfs")
        if bgm_mean is not None and bgm_mean < float(audio.get("bgm_mean_volume_min_dbfs", -999)):
            issue(issues, "warn", "bgm_too_quiet", f"BGM 音轨偏小：{bgm_mean:.1f} dBFS")

    if voice.exists() and not audio.get("generated_voice_default_allowed", True):
        issue(issues, "warn", "generated_voice_present", "检测到 voice_track.m4a；当前风格默认不建议机械配音")
        metrics["voice_track"] = str(voice)

    subtitle = cfg.get("subtitle", {})
    if subtitle.get("required") and not ass.exists():
        issue(issues, "error", "subtitle_missing", "没有找到诗词字幕 ASS 文件")
    elif ass.exists():
        metrics.update(subtitle_metrics(ass))
        if metrics["subtitle_max_visible_chars"] > int(subtitle.get("max_visible_chars", 999)):
            issue(issues, "warn", "subtitle_long", f"单条字幕过长：{metrics['subtitle_max_visible_chars']} 字")
        if metrics["subtitle_min_duration_seconds"] < float(subtitle.get("min_event_duration_seconds", 0)):
            issue(issues, "warn", "subtitle_too_fast", f"最短字幕时长过短：{metrics['subtitle_min_duration_seconds']:.2f}s")
        if metrics["subtitle_max_duration_seconds"] > float(subtitle.get("max_event_duration_seconds", 999)):
            issue(issues, "warn", "subtitle_too_slow", f"最长字幕时长过长：{metrics['subtitle_max_duration_seconds']:.2f}s")
        if metrics["subtitle_max_gap_seconds"] > float(subtitle.get("max_gap_seconds", 999)):
            issue(issues, "warn", "subtitle_gap", f"字幕间隔过长：{metrics['subtitle_max_gap_seconds']:.2f}s")

    metrics.update(dialogue_lock_metrics(run_dir, issues))

    manifest = find_manifest(run_dir, cfg)
    metrics["rights_manifest"] = str(manifest) if manifest else ""
    rights_cfg = cfg.get("rights", {})
    if args.commercial and rights_cfg.get("require_manifest_for_commercial") and not manifest:
        issue(issues, "error", "rights_manifest_missing", "商用模式必须提供素材授权 manifest")
    elif not manifest and rights_cfg.get("warn_missing_manifest_in_local_test", False):
        issue(issues, "warn", "rights_manifest_missing", "本地测试未找到素材授权 manifest；不能直接商用")

    manual_items = cfg.get("manual_review", {}).get("required_items", [])
    report = {
        "status": "fail" if any(item["severity"] == "error" for item in issues) else "pass_with_warnings" if issues else "pass",
        "metrics": metrics,
        "issues": issues,
        "manual_review_required": manual_items,
    }
    return report


def write_markdown(report: dict[str, Any], path: Path) -> None:
    lines = [
        f"# 字影飞花 QC Report",
        "",
        f"- Status: `{report['status']}`",
        f"- Video: `{report['metrics']['video']}`",
        "",
        "## Metrics",
    ]
    for key, value in report["metrics"].items():
        lines.append(f"- `{key}`: {value}")
    lines.extend(["", "## Issues"])
    if report["issues"]:
        for item in report["issues"]:
            lines.append(f"- `{item['severity']}` `{item['rule_id']}`: {item['message']}")
    else:
        lines.append("- No machine-detected issues.")
    lines.extend(["", "## Manual Review"])
    for item in report.get("manual_review_required", []):
        lines.append(f"- `{item['id']}`: {item['description']}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("video", type=Path, help="要检查的成片 mp4/mov")
    parser.add_argument("--run-dir", type=Path, default=None, help="运行目录；默认取视频所在目录")
    parser.add_argument("--ass", type=Path, default=None, help="诗词 ASS 字幕文件")
    parser.add_argument("--bgm", type=Path, default=None, help="BGM 音轨文件")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="QC 配置")
    parser.add_argument("--commercial", action="store_true", help="商用发布模式：素材授权 manifest 缺失会失败")
    parser.add_argument("--no-fail", action="store_true", help="即使有 error 也返回 0")
    args = parser.parse_args()

    report = check_video(args)
    run_dir = args.run_dir.resolve() if args.run_dir else args.video.resolve().parent
    json_path = run_dir / "qc_report.json"
    md_path = run_dir / "qc_report.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_markdown(report, md_path)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report["status"] == "fail" and not args.no_fail:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
