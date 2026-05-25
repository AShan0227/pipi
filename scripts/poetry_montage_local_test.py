#!/usr/bin/env python3
"""Local-only prototype for the poetry/film montage format.

This is intentionally a sidecar script. It does not touch PIPI's podcast
pipeline, publishing, source agents, or normal run state. For a quick prototype
it can reuse the signed media resources already loaded in the user's Safari
Douyin page, then render a local sample with PIPI-style FFmpeg tooling.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import subprocess
import struct
import time
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
RUNS_DIR = ROOT / "data" / "poetry_montage" / "runs"
CAPTURES_DIR = ROOT / "data" / "poetry_montage" / "captures"
QC_CONFIG = ROOT / "config" / "ziying_feihua_qc.yaml"
QC_SCRIPT = ROOT / "scripts" / "ziying_feihua_qc.py"
VIDEO_NORMALIZE_FILTER = (
    "crop=iw:ih*0.78:0:ih*0.11,"
    "scale=1280:720:force_original_aspect_ratio=increase,"
    "crop=1280:720,"
    "eq=contrast=1.06:saturation=1.08,"
    "format=yuv420p"
)
SAFARI_HEADERS = (
    "Referer: https://www.douyin.com/\r\n"
    "User-Agent: Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.1 Safari/605.1.15\r\n"
)


def source_audio_filter(duration: float) -> str:
    fade_out_start = max(float(duration) - 0.12, 0.0)
    return f"afade=t=in:d=0.08,afade=t=out:st={fade_out_start:.3f}:d=0.12"


@dataclass
class MediaResource:
    url: str
    kind: str
    duration: float
    width: int = 0
    height: int = 0


POEM_BANK: dict[str, list[dict[str, str]]] = {
    "花": [
        {"dynasty": "明", "author": "唐寅", "title": "桃花庵歌", "line": "桃花仙人种桃树，又摘桃花换酒钱。"},
        {"dynasty": "唐", "author": "李白", "title": "清平调·其一", "line": "云想衣裳花想容，春风拂槛露华浓。"},
        {"dynasty": "唐", "author": "杜甫", "title": "江畔独步寻花", "line": "桃花一簇开无主，可爱深红爱浅红。"},
        {"dynasty": "宋", "author": "苏轼", "title": "惠崇春江晚景", "line": "竹外桃花三两枝，春江水暖鸭先知。"},
        {"dynasty": "唐", "author": "刘禹锡", "title": "乌衣巷", "line": "朱雀桥边野草花，乌衣巷口夕阳斜。"},
        {"dynasty": "宋", "author": "晏殊", "title": "浣溪沙", "line": "无可奈何花落去，似曾相识燕归来。"},
    ],
    "酒": [
        {"dynasty": "两汉", "author": "曹操", "title": "短歌行", "line": "对酒当歌，人生几何。"},
        {"dynasty": "唐", "author": "李白", "title": "月下独酌", "line": "花间一壶酒，独酌无相亲。"},
        {"dynasty": "唐", "author": "王维", "title": "送元二使安西", "line": "劝君更尽一杯酒，西出阳关无故人。"},
        {"dynasty": "唐", "author": "杜甫", "title": "闻官军收河南河北", "line": "白日放歌须纵酒，青春作伴好还乡。"},
        {"dynasty": "宋", "author": "苏轼", "title": "水调歌头", "line": "明月几时有，把酒问青天。"},
        {"dynasty": "宋", "author": "李清照", "title": "如梦令", "line": "常记溪亭日暮，沉醉不知归路。"},
    ],
    "水": [
        {"dynasty": "唐", "author": "李白", "title": "将进酒", "line": "黄河之水天上来，奔流到海不复回。"},
        {"dynasty": "唐", "author": "王之涣", "title": "登鹳雀楼", "line": "白日依山尽，黄河入海流。"},
        {"dynasty": "宋", "author": "苏轼", "title": "念奴娇·赤壁怀古", "line": "大江东去，浪淘尽，千古风流人物。"},
        {"dynasty": "五代", "author": "李煜", "title": "虞美人", "line": "问君能有几多愁，恰似一江春水向东流。"},
        {"dynasty": "唐", "author": "王维", "title": "山居秋暝", "line": "明月松间照，清泉石上流。"},
        {"dynasty": "唐", "author": "李白", "title": "望天门山", "line": "天门中断楚江开，碧水东流至此回。"},
        {"dynasty": "唐", "author": "白居易", "title": "忆江南", "line": "日出江花红胜火，春来江水绿如蓝。"},
    ],
    "草": [
        {"dynasty": "唐", "author": "白居易", "title": "赋得古原草送别", "line": "离离原上草，一岁一枯荣。"},
        {"dynasty": "唐", "author": "韩愈", "title": "早春呈水部张十八员外", "line": "天街小雨润如酥，草色遥看近却无。"},
        {"dynasty": "唐", "author": "韦应物", "title": "滁州西涧", "line": "独怜幽草涧边生，上有黄鹂深树鸣。"},
        {"dynasty": "宋", "author": "辛弃疾", "title": "清平乐·村居", "line": "茅檐低小，溪上青青草。"},
        {"dynasty": "唐", "author": "白居易", "title": "钱塘湖春行", "line": "乱花渐欲迷人眼，浅草才能没马蹄。"},
        {"dynasty": "唐", "author": "崔颢", "title": "黄鹤楼", "line": "晴川历历汉阳树，芳草萋萋鹦鹉洲。"},
        {"dynasty": "唐", "author": "杜甫", "title": "春望", "line": "国破山河在，城春草木深。"},
    ],
    "木": [
        {"dynasty": "唐", "author": "王维", "title": "山居秋暝", "line": "明月松间照，清泉石上流。"},
        {"dynasty": "唐", "author": "杜甫", "title": "登高", "line": "无边落木萧萧下，不尽长江滚滚来。"},
        {"dynasty": "唐", "author": "张继", "title": "枫桥夜泊", "line": "月落乌啼霜满天，江枫渔火对愁眠。"},
        {"dynasty": "唐", "author": "王维", "title": "鹿柴", "line": "返景入深林，复照青苔上。"},
    ],
}


def run(cmd: list[str], *, timeout: int = 300, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(cmd, cwd=str(cwd or ROOT), capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError(f"{cmd[0]} failed: {proc.stderr[-1000:] or proc.stdout[-1000:]}")
    return proc


def ffmpeg_with_libass() -> str:
    try:
        import imageio_ffmpeg

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).exists():
            return str(exe)
    except Exception:
        pass
    return "ffmpeg"


def media_duration(path: Path) -> float:
    proc = run([
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=nk=1:nw=1",
        str(path),
    ])
    try:
        return max(0.0, float(proc.stdout.strip()))
    except Exception:
        return 0.0


def has_audio_stream(path: Path) -> bool:
    proc = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=codec_type",
            "-of",
            "csv=p=0",
            str(path),
        ],
        capture_output=True,
        text=True,
        timeout=20,
    )
    return proc.returncode == 0 and "audio" in proc.stdout


def safari_media_urls() -> list[str]:
    js = (
        "JSON.stringify(Array.from(new Set("
        "performance.getEntriesByType('resource')"
        ".map(e=>e.name)"
        ".filter(n=>/douyinvod\\.com/.test(n)&&/mime_type=video_mp4/.test(n))"
        ")))"
    )
    script = f'tell application "Safari"\n do JavaScript {json.dumps(js)} in front document\nend tell\n'
    proc = subprocess.run(["osascript"], input=script, capture_output=True, text=True, timeout=10)
    if proc.returncode != 0:
        raise RuntimeError(f"Safari media URL read failed: {proc.stderr.strip()}")
    try:
        urls = json.loads(proc.stdout.strip())
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Safari returned invalid media URL JSON: {proc.stdout[:120]}") from exc
    return [str(url) for url in urls if isinstance(url, str)]


def probe(url: str) -> MediaResource | None:
    proc = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-headers",
            SAFARI_HEADERS,
            "-show_entries",
            "format=duration:stream=codec_type,width,height",
            "-of",
            "json",
            url,
        ],
        capture_output=True,
        text=True,
        timeout=20,
    )
    if proc.returncode != 0:
        return None
    payload = json.loads(proc.stdout)
    duration = float((payload.get("format") or {}).get("duration") or 0.0)
    streams = payload.get("streams") or []
    stream = streams[0] if streams else {}
    kind = "video" if any(s.get("codec_type") == "video" for s in streams) else "audio"
    return MediaResource(
        url=url,
        kind=kind,
        duration=duration,
        width=int(stream.get("width") or 0),
        height=int(stream.get("height") or 0),
    )


def choose_pair(resources: list[MediaResource]) -> tuple[MediaResource, MediaResource]:
    videos = [r for r in resources if r.kind == "video" and 15 <= r.duration <= 180]
    audios = [r for r in resources if r.kind == "audio" and 15 <= r.duration <= 180]
    if not videos or not audios:
        raise RuntimeError("No usable Douyin video/audio resources found in Safari performance entries.")
    pairs: list[tuple[float, MediaResource, MediaResource]] = []
    for video in videos:
        for audio in audios:
            delta = abs(video.duration - audio.duration)
            if delta <= 1.5:
                # Prefer the currently opened first result duration (~01:33) and real landscape footage.
                shape_bonus = 0 if video.width >= video.height else 20
                pairs.append((delta + shape_bonus + len(pairs) * 0.01, video, audio))
    if not pairs:
        raise RuntimeError("Found media resources, but no video/audio duration pair matched.")
    pairs.sort(key=lambda item: item[0])
    return pairs[0][1], pairs[0][2]


def merge_source(video: MediaResource, audio: MediaResource, out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.exists() and out_path.stat().st_size > 1_000_000:
        return
    run(
        [
            "ffmpeg",
            "-y",
            "-headers",
            SAFARI_HEADERS,
            "-i",
            video.url,
            "-headers",
            SAFARI_HEADERS,
            "-i",
            audio.url,
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c",
            "copy",
            "-shortest",
            str(out_path),
        ],
        timeout=240,
    )


def ass_escape(text: str) -> str:
    return str(text).replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")


def highlight_word(line: str, word: str) -> str:
    escaped = ass_escape(line)
    if not word:
        return escaped
    return escaped.replace(word, r"{\c&H0000FF&}" + word + r"{\c&HFFFFFF&}")


def ass_time(seconds: float) -> str:
    centi = int(round(seconds * 100))
    cs = centi % 100
    total = centi // 100
    s = total % 60
    m = (total // 60) % 60
    h = total // 3600
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def write_ass(path: Path, poems: list[dict[str, str]], *, word: str, shot_duration: float, width: int, height: int) -> None:
    main_size = max(40, int(width * 0.043))
    credit_size = max(26, int(width * 0.026))
    title_size = max(24, int(width * 0.026))
    top_x = int(width * 0.035)
    title_y = int(height * 0.055)
    credit_y = int(height * 0.785)
    line_y = int(height * 0.895)
    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding",
        f"Style: SourceTitle,Songti SC,{title_size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H66000000,1,0,0,0,100,100,0,0,1,2.5,0.6,7,42,42,24,1",
        f"Style: Credit,Songti SC,{credit_size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H66000000,1,0,0,0,100,100,0,0,1,3,0.8,7,42,42,24,1",
        f"Style: MainLine,Kaiti SC,{main_size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H66000000,1,0,0,0,100,100,0,0,1,5,1.2,5,70,70,20,1",
        "",
        "[Events]",
        "Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text",
    ]
    for idx, poem in enumerate(poems):
        start = idx * shot_duration
        end = start + shot_duration
        meta = f"{poem['dynasty']} · {poem['author']}《{poem['title']}》"
        movie = poem.get("movie") or ""
        if movie:
            lines.append(f"Dialogue: 0,{ass_time(start)},{ass_time(end)},SourceTitle,,0,0,0,,{{\\pos({top_x},{title_y})}}{ass_escape(movie)}")
        lines.append(f"Dialogue: 1,{ass_time(start + 0.10)},{ass_time(end)},Credit,,0,0,0,,{{\\pos({top_x},{credit_y})}}{ass_escape(meta)}")
        lines.append(f"Dialogue: 2,{ass_time(start + 0.18)},{ass_time(end - 0.05)},MainLine,,0,0,0,,{{\\pos({width // 2},{line_y})}}{highlight_word(poem['line'], word)}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_dialogue_ass(
    path: Path,
    segments: list[dict[str, Any]],
    *,
    word: str,
    width: int,
    height: int,
    source_title: str = "",
    source_year: str = "",
    source_english_title: str = "",
) -> None:
    main_size = max(40, int(width * 0.043))
    credit_size = max(26, int(width * 0.026))
    title_size = max(24, int(width * 0.026))
    english_size = max(17, int(width * 0.017))
    top_x = int(width * 0.035)
    title_y = int(height * 0.055)
    english_y = int(height * 0.095)
    credit_y = int(height * 0.785)
    line_y = int(height * 0.895)
    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding",
        f"Style: SourceTitle,Songti SC,{title_size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H66000000,1,0,0,0,100,100,0,0,1,2.5,0.6,7,42,42,24,1",
        f"Style: SourceEnglish,Georgia,{english_size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H66000000,1,0,0,0,100,100,0,0,1,2,0.5,7,42,42,24,1",
        f"Style: Credit,Songti SC,{credit_size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H66000000,1,0,0,0,100,100,0,0,1,3,0.8,7,42,42,24,1",
        f"Style: MainLine,Kaiti SC,{main_size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H66000000,1,0,0,0,100,100,0,0,1,5,1.2,5,70,70,20,1",
        "",
        "[Events]",
        "Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text",
    ]
    cursor = 0.0
    for segment in segments:
        duration = float(segment["end"]) - float(segment["start"])
        start = cursor
        end = cursor + max(0.2, duration)
        top_title = segment.get("source_title") or source_title
        year = segment.get("source_year") or source_year
        if top_title:
            title = ass_escape(top_title)
            if year:
                title = f"{title} {{\\fs{max(16, int(title_size * 0.62))}}}{ass_escape(year)}"
            lines.append(f"Dialogue: 0,{ass_time(start)},{ass_time(end)},SourceTitle,,0,0,0,,{{\\pos({top_x},{title_y})}}{title}")
        english_title = segment.get("source_english_title") or source_english_title
        if english_title:
            lines.append(f"Dialogue: 0,{ass_time(start)},{ass_time(end)},SourceEnglish,,0,0,0,,{{\\pos({top_x},{english_y})}}{ass_escape(english_title)}")
        meta = segment.get("credit") or segment.get("meta") or segment.get("title") or "原片台词锁定"
        lines.append(f"Dialogue: 1,{ass_time(start + 0.08)},{ass_time(end)},Credit,,0,0,0,,{{\\pos({top_x},{credit_y})}}{ass_escape(meta)}")
        lines.append(f"Dialogue: 2,{ass_time(start + 0.12)},{ass_time(end - 0.05)},MainLine,,0,0,0,,{{\\pos({width // 2},{line_y})}}{highlight_word(str(segment['line']), word)}")
        cursor = end
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def cut_segments(source: Path, run_dir: Path, *, count: int, shot_duration: float) -> list[Path]:
    duration = float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nk=1:nw=1", str(source)]).stdout.strip())
    max_start = max(0.0, duration - shot_duration - 1.0)
    if count <= 1:
        starts = [0.0]
    else:
        starts = [min(max_start, (max_start * idx / (count - 1))) for idx in range(count)]
    segments: list[Path] = []
    for idx, start in enumerate(starts):
        out = run_dir / f"seg_{idx:02d}.mp4"
        run(
            [
                "ffmpeg",
                "-y",
                "-ss",
                f"{start:.3f}",
                "-i",
                str(source),
                "-t",
                f"{shot_duration:.3f}",
                "-vf",
                VIDEO_NORMALIZE_FILTER,
                "-af",
                source_audio_filter(shot_duration),
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "20",
                "-c:a",
                "aac",
                "-ar",
                "48000",
                "-b:a",
                "160k",
                str(out),
            ],
            timeout=120,
        )
        segments.append(out)
    return segments


def cut_dialogue_segments(items: list[dict[str, Any]], run_dir: Path) -> list[Path]:
    segments: list[Path] = []
    for idx, item in enumerate(items):
        source = Path(str(item["source"])).expanduser().resolve()
        start = float(item["start"])
        end = float(item["end"])
        duration = max(0.2, end - start)
        out = run_dir / f"seg_{idx:02d}.mp4"
        run(
            [
                "ffmpeg",
                "-y",
                "-ss",
                f"{start:.3f}",
                "-i",
                str(source),
                "-t",
                f"{duration:.3f}",
                "-map",
                "0:v:0",
                "-map",
                "0:a:0?",
                "-vf",
                VIDEO_NORMALIZE_FILTER,
                "-af",
                source_audio_filter(duration),
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "20",
                "-c:a",
                "aac",
                "-ar",
                "48000",
                "-b:a",
                "160k",
                "-shortest",
                str(out),
            ],
            timeout=180,
        )
        segments.append(out)
    return segments


def cut_segments_from_sources(sources: list[Path], run_dir: Path, *, count: int, shot_duration: float) -> list[Path]:
    if not sources:
        raise RuntimeError("No usable source videos found.")
    usable = [(source, media_duration(source), has_audio_stream(source)) for source in sources]
    usable = [(source, duration, has_audio) for source, duration, has_audio in usable if duration >= 1.0]
    if not usable:
        raise RuntimeError("Source videos were found, but none had a readable duration.")

    segments: list[Path] = []
    for idx in range(count):
        source, duration, has_audio = usable[idx % len(usable)]
        max_start = max(0.0, duration - shot_duration - 0.5)
        repeat_index = idx // len(usable)
        start = min(max_start, max_start * ((repeat_index + 1) / (count // len(usable) + 2)))
        out = run_dir / f"seg_{idx:02d}.mp4"
        if has_audio:
            cmd = [
                "ffmpeg",
                "-y",
                "-ss",
                f"{start:.3f}",
                "-i",
                str(source),
                "-t",
                f"{shot_duration:.3f}",
                "-map",
                "0:v:0",
                "-map",
                "0:a:0",
                "-vf",
                VIDEO_NORMALIZE_FILTER,
                "-af",
                source_audio_filter(shot_duration),
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "20",
                "-c:a",
                "aac",
                "-ar",
                "48000",
                "-b:a",
                "160k",
                "-shortest",
                str(out),
            ]
        else:
            cmd = [
                "ffmpeg",
                "-y",
                "-ss",
                f"{start:.3f}",
                "-i",
                str(source),
                "-f",
                "lavfi",
                "-t",
                f"{shot_duration:.3f}",
                "-i",
                "anullsrc=channel_layout=stereo:sample_rate=44100",
                "-t",
                f"{shot_duration:.3f}",
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-vf",
                VIDEO_NORMALIZE_FILTER,
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "20",
                "-c:a",
                "aac",
                "-b:a",
                "160k",
                "-shortest",
                str(out),
            ]
        run(cmd, timeout=180)
        segments.append(out)
    return segments


def concat_segments(segments: list[Path], out_path: Path) -> None:
    concat_file = out_path.parent / "concat.txt"
    concat_file.write_text("".join(f"file '{segment.name}'\n" for segment in segments), encoding="utf-8")
    run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_file),
            "-c",
            "copy",
            str(out_path),
        ],
        cwd=out_path.parent,
        timeout=120,
    )


def say_voice_name() -> str:
    candidates = ["Tingting", "Sandy", "Shelley", "Meijia"]
    proc = subprocess.run(["say", "-v", "?"], capture_output=True, text=True, timeout=10)
    voices = proc.stdout if proc.returncode == 0 else ""
    for candidate in candidates:
        if candidate in voices:
            return candidate
    return "Tingting"


def build_voice_track(poems: list[dict[str, str]], run_dir: Path, *, shot_duration: float, voice_name: str = "") -> Path | None:
    if not shutil.which("say"):
        return None
    voice_name = voice_name or say_voice_name()
    parts: list[Path] = []
    for idx, poem in enumerate(poems):
        raw = run_dir / f"voice_raw_{idx:02d}.aiff"
        part = run_dir / f"voice_{idx:02d}.m4a"
        # Read only the poem line. Keeping metadata out of the voice makes this
        # feel like a cinematic recitation instead of a catalogue card.
        text = poem["line"]
        proc = subprocess.run(["say", "-v", voice_name, "-r", "150", "-o", str(raw), text], capture_output=True, text=True, timeout=40)
        if proc.returncode != 0 or not raw.exists():
            return None
        run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(raw),
                "-af",
                (
                    f"apad,atrim=duration={shot_duration:.3f},"
                    "afade=t=in:d=0.08,"
                    f"afade=t=out:st={max(shot_duration - 0.22, 0):.3f}:d=0.18,"
                    "loudnorm=I=-17:LRA=9:TP=-1.5"
                ),
                "-c:a",
                "aac",
                "-b:a",
                "160k",
                str(part),
            ],
            timeout=60,
        )
        parts.append(part)
    voice_list = run_dir / "voice_concat.txt"
    voice_list.write_text("".join(f"file '{part.name}'\n" for part in parts), encoding="utf-8")
    out = run_dir / "voice_track.m4a"
    run(
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(voice_list), "-c", "copy", str(out)],
        cwd=run_dir,
        timeout=60,
    )
    return out if out.exists() else None


def build_bgm_track(run_dir: Path, *, duration: float, word: str = "") -> Path | None:
    raw = run_dir / "bgm_raw.wav"
    out = run_dir / "bgm_track.m4a"
    sample_rate = 44100
    total_samples = max(1, int(duration * sample_rate))
    note_sets = {
        "花": [196.00, 220.00, 246.94, 293.66, 329.63],
        "酒": [164.81, 196.00, 220.00, 246.94, 293.66],
        "水": [174.61, 196.00, 220.00, 261.63, 293.66],
        "草": [146.83, 174.61, 196.00, 220.00, 261.63],
        "木": [130.81, 146.83, 164.81, 196.00, 220.00],
    }
    notes = note_sets.get(word, note_sets["花"])
    sequence = [0, 2, 3, 4, 3, 2, 1, 2]
    beat = 60.0 / 72.0
    events: list[tuple[float, float, float]] = []
    event_index = 0
    while event_index * beat < duration + 1.5:
        note = notes[sequence[event_index % len(sequence)]]
        octave = 2.0 if event_index % 8 in (3, 4) else 1.0
        pan = 0.35 + 0.30 * ((event_index % 4) / 3.0)
        events.append((event_index * beat, note * octave, pan))
        event_index += 1

    root = notes[0] / 2.0
    with wave.open(str(raw), "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        chunk = bytearray()
        for sample_index in range(total_samples):
            t = sample_index / sample_rate
            global_fade = min(1.0, t / 1.2, max(0.0, (duration - t) / 1.2))
            pad_lfo = 0.78 + 0.22 * math.sin(2.0 * math.pi * 0.045 * t)
            pad = (
                0.070 * math.sin(2.0 * math.pi * root * t)
                + 0.045 * math.sin(2.0 * math.pi * root * 1.5 * t + 0.4)
                + 0.035 * math.sin(2.0 * math.pi * root * 2.0 * t + 0.9)
            ) * pad_lfo
            left = pad
            right = pad * 0.96
            for start, freq, pan in events:
                age = t - start
                if age < 0.0 or age > 1.25:
                    continue
                attack = min(1.0, age / 0.018)
                env = attack * math.exp(-3.35 * age)
                tone = (
                    math.sin(2.0 * math.pi * freq * age)
                    + 0.36 * math.sin(2.0 * math.pi * freq * 2.0 * age + 0.18)
                    + 0.12 * math.sin(2.0 * math.pi * freq * 3.0 * age + 0.45)
                )
                pluck = 0.17 * env * tone
                left += pluck * (1.0 - pan)
                right += pluck * pan
            left_i = int(max(-1.0, min(1.0, left * global_fade)) * 32767)
            right_i = int(max(-1.0, min(1.0, right * global_fade)) * 32767)
            chunk.extend(struct.pack("<hh", left_i, right_i))
            if len(chunk) >= sample_rate * 4:
                wav.writeframesraw(chunk)
                chunk.clear()
        if chunk:
            wav.writeframesraw(chunk)

    run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(raw),
            "-af",
            (
                f"atrim=duration={duration:.3f},"
                "afade=t=in:d=0.6,"
                f"afade=t=out:st={max(duration - 1.2, 0):.3f}:d=1.0,"
                "loudnorm=I=-20:LRA=9:TP=-2"
            ),
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            str(out),
        ],
        timeout=90,
    )
    return out if out.exists() else None


def render_overlay(
    base: Path,
    ass: Path,
    out_path: Path,
    *,
    voice_track: Path | None = None,
    bgm_track: Path | None = None,
    bgm_volume: float = 1.05,
    source_volume: float = 0.86,
    master_volume: float = 3.0,
) -> None:
    vf = f"subtitles=filename={ass.name}"
    extra_inputs: list[Path] = []
    effective_source_volume = min(source_volume, 0.42) if voice_track and voice_track.exists() else source_volume
    audio_filters = [f"[0:a]volume={effective_source_volume:.3f},afade=t=in:d=0.2[src]"]
    mix_inputs = ["[src]"]
    if voice_track and voice_track.exists():
        voice_idx = len(extra_inputs) + 1
        extra_inputs.append(voice_track)
        audio_filters.append(f"[{voice_idx}:a]volume=1.35[voice]")
        mix_inputs.append("[voice]")
    if bgm_track and bgm_track.exists():
        bgm_idx = len(extra_inputs) + 1
        extra_inputs.append(bgm_track)
        audio_filters.append(f"[{bgm_idx}:a]volume={bgm_volume:.3f}[bgm]")
        mix_inputs.append("[bgm]")
    if extra_inputs:
        input_args: list[str] = []
        for item in extra_inputs:
            input_args.extend(["-i", str(item)])
        filter_complex = (
            f"[0:v]{vf}[v];"
            + ";".join(audio_filters)
            + ";"
            + "".join(mix_inputs)
            + (
                f"amix=inputs={len(mix_inputs)}:duration=first:dropout_transition=0:normalize=0,"
                f"volume={master_volume:.3f},alimiter=limit=0.84:level=false,volume=0.92[a]"
            )
        )
        run(
            [
                ffmpeg_with_libass(),
                "-y",
                "-i",
                str(base),
                *input_args,
                "-filter_complex",
                filter_complex,
                "-map",
                "[v]",
                "-map",
                "[a]",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "19",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "160k",
                str(out_path),
            ],
            cwd=out_path.parent,
            timeout=180,
        )
        return
    run(
        [
            ffmpeg_with_libass(),
            "-y",
            "-i",
            str(base),
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "19",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            str(out_path),
        ],
        cwd=out_path.parent,
        timeout=180,
    )


def run_quality_gate(
    video: Path,
    run_dir: Path,
    ass: Path,
    *,
    bgm_track: Path | None = None,
    config: Path = QC_CONFIG,
    commercial: bool = False,
    fail_on_error: bool = True,
) -> dict[str, Any]:
    if not QC_SCRIPT.exists():
        return {
            "status": "skipped",
            "issues": [
                {
                    "severity": "warn",
                    "rule_id": "qc_script_missing",
                    "message": f"QC script not found: {QC_SCRIPT}",
                }
            ],
        }

    import importlib.util

    spec = importlib.util.spec_from_file_location("ziying_feihua_qc", QC_SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load QC script: {QC_SCRIPT}")
    qc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(qc)

    args = argparse.Namespace(
        video=video,
        run_dir=run_dir,
        ass=ass,
        bgm=bgm_track,
        config=config,
        commercial=commercial,
    )
    report = qc.check_video(args)
    json_path = run_dir / "qc_report.json"
    md_path = run_dir / "qc_report.md"
    report.setdefault("metrics", {})
    report["metrics"]["qc_report_json"] = str(json_path)
    report["metrics"]["qc_report_md"] = str(md_path)
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    qc.write_markdown(report, md_path)
    if fail_on_error and report.get("status") == "fail":
        error_lines = [
            f"{item.get('rule_id')}: {item.get('message')}"
            for item in report.get("issues", [])
            if item.get("severity") == "error"
        ]
        raise RuntimeError("Ziying Feihua QC failed: " + "; ".join(error_lines))
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--word", default="花", help="飞花令关键字，例如 花/草/木")
    parser.add_argument("--seconds", type=float, default=24.0, help="样片目标时长")
    parser.add_argument("--source", type=Path, default=None, help="已有本地源视频；不填则从 Safari 当前抖音页抽取")
    parser.add_argument("--source-dir", type=Path, default=None, help="从目录内的多个候选素材切片混剪，不走 Safari/旧素材")
    parser.add_argument("--source-glob", default="*.mp4", help="配合 --source-dir 使用的素材文件匹配规则")
    parser.add_argument("--dialogue-manifest", type=Path, default=None, help="台词锁定片段 manifest；每段必须给 source/start/end/line")
    parser.add_argument("--out", type=Path, default=None, help="输出 mp4 路径")
    parser.add_argument("--with-voice", action="store_true", help="生成本地诗词朗读配音；默认关闭，优先保留视频原声")
    parser.add_argument("--no-voice", action="store_true", help="兼容旧参数：不生成本地诗词朗读配音")
    parser.add_argument("--voice", default="", help="macOS say voice 名称，默认自动选择中文声音")
    parser.add_argument("--no-bgm", action="store_true", help="不生成本地背景音乐")
    parser.add_argument("--bgm-volume", type=float, default=1.05, help="背景音乐混音音量")
    parser.add_argument("--source-volume", type=float, default=0.86, help="原视频声音混音音量")
    parser.add_argument("--master-volume", type=float, default=3.0, help="最终混音整体音量；用于避免本地播放器听感过小")
    parser.add_argument("--skip-qc", action="store_true", help="跳过字影飞花出片 QC")
    parser.add_argument("--commercial-qc", action="store_true", help="按商用发布标准跑 QC；缺素材授权 manifest 会失败")
    parser.add_argument("--qc-no-fail", action="store_true", help="即使 QC 有 error 也只写报告，不中断生成")
    parser.add_argument("--qc-config", type=Path, default=QC_CONFIG, help="字影飞花 QC 配置文件")
    args = parser.parse_args()

    word = str(args.word or "花")[:1]
    poems = list(POEM_BANK.get(word) or POEM_BANK["花"])
    count = min(len(poems), max(3, int(round(args.seconds / 3.5))))
    poems = poems[:count]
    shot_duration = max(2.4, float(args.seconds) / count)

    run_id = f"local_{word}_{time.strftime('%Y%m%d_%H%M%S')}"
    run_dir = RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    CAPTURES_DIR.mkdir(parents=True, exist_ok=True)

    source_files: list[Path] = []
    dialogue_items: list[dict[str, Any]] = []
    dialogue_payload: dict[str, Any] = {}
    if args.dialogue_manifest:
        dialogue_manifest = args.dialogue_manifest.resolve()
        payload = json.loads(dialogue_manifest.read_text(encoding="utf-8"))
        dialogue_payload = dict(payload)
        dialogue_items = list(payload.get("segments") or [])
        if not dialogue_items:
            raise RuntimeError(f"No segments found in dialogue manifest: {dialogue_manifest}")
        for item in dialogue_items:
            if not all(key in item for key in ("source", "start", "end", "line")):
                raise RuntimeError("Dialogue manifest segments must include source/start/end/line.")
        shutil.copy2(dialogue_manifest, run_dir / "dialogue_lock_manifest.json")
        source = dialogue_manifest
    elif args.source_dir:
        source_dir = args.source_dir.resolve()
        source_files = sorted(path.resolve() for path in source_dir.glob(args.source_glob) if path.is_file())
        if not source_files:
            raise RuntimeError(f"No source videos matched {args.source_glob!r} in {source_dir}")
        source = source_dir
        manifest = source_dir / "source_manifest.json"
        if manifest.exists():
            shutil.copy2(manifest, run_dir / "source_manifest.json")
    elif args.source:
        source = args.source.resolve()
    else:
        urls = safari_media_urls()
        (run_dir / "douyin_media_urls.json").write_text(json.dumps(urls, ensure_ascii=False, indent=2), encoding="utf-8")
        resources = [item for item in (probe(url) for url in urls) if item is not None]
        (run_dir / "douyin_media_probe.json").write_text(
            json.dumps([item.__dict__ for item in resources], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        video, audio = choose_pair(resources)
        source = CAPTURES_DIR / f"douyin_{int(video.duration)}s_source.mp4"
        merge_source(video, audio, source)

    if dialogue_items:
        segments = cut_dialogue_segments(dialogue_items, run_dir)
    elif source_files:
        segments = cut_segments_from_sources(source_files, run_dir, count=count, shot_duration=shot_duration)
    else:
        segments = cut_segments(source, run_dir, count=count, shot_duration=shot_duration)
    base = run_dir / "base_montage.mp4"
    concat_segments(segments, base)
    ass = run_dir / "poetry_overlay.ass"
    if dialogue_items:
        write_dialogue_ass(
            ass,
            dialogue_items,
            word=word,
            width=1280,
            height=720,
            source_title=str(dialogue_payload.get("source_title") or ""),
            source_year=str(dialogue_payload.get("source_year") or ""),
            source_english_title=str(dialogue_payload.get("source_english_title") or ""),
        )
    else:
        write_ass(ass, poems, word=word, shot_duration=shot_duration, width=1280, height=720)
    out_path = args.out.resolve() if args.out else run_dir / f"poetry_montage_{word}.mp4"
    voice_track = None
    if args.with_voice and not args.no_voice:
        voice_track = build_voice_track(poems, run_dir, shot_duration=shot_duration, voice_name=args.voice)
    total_duration = media_duration(base) if dialogue_items else shot_duration * len(poems)
    bgm_track = None if args.no_bgm else build_bgm_track(run_dir, duration=total_duration, word=word)
    render_overlay(
        base,
        ass,
        out_path,
        voice_track=voice_track,
        bgm_track=bgm_track,
        bgm_volume=max(0.0, args.bgm_volume),
        source_volume=max(0.0, args.source_volume),
        master_volume=max(0.0, args.master_volume),
    )
    qc_report = None
    if not args.skip_qc:
        qc_report = run_quality_gate(
            out_path,
            run_dir,
            ass,
            bgm_track=bgm_track,
            config=args.qc_config.resolve(),
            commercial=args.commercial_qc,
            fail_on_error=not args.qc_no_fail,
        )

    print(json.dumps({
        "run_dir": str(run_dir),
        "source": str(source),
        "source_files": [str(item) for item in source_files],
        "dialogue_lock_manifest": str(args.dialogue_manifest.resolve()) if args.dialogue_manifest else "",
        "output": str(out_path),
        "word": word,
        "poem_count": 0 if dialogue_items else len(poems),
        "line_count": len(dialogue_items) if dialogue_items else len(poems),
        "duration_seconds": round(total_duration, 3),
        "voice_track": str(voice_track) if voice_track else "",
        "bgm_track": str(bgm_track) if bgm_track else "",
        "source_volume": max(0.0, args.source_volume),
        "bgm_volume": max(0.0, args.bgm_volume),
        "master_volume": max(0.0, args.master_volume),
        "qc_status": (qc_report or {}).get("status", "skipped"),
        "qc_report_json": (qc_report or {}).get("metrics", {}).get("qc_report_json", ""),
        "qc_report_md": (qc_report or {}).get("metrics", {}).get("qc_report_md", ""),
        "qc_issue_count": len((qc_report or {}).get("issues", [])),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
