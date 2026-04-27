"""Seed 一批 BGM / SFX / 字体到 data/library/

来源：
- BGM: 用 ffmpeg 合成几条简易音乐占位 + 推荐手动从 Pixabay 下
- SFX: 用 ffmpeg 合成关键综艺音效（whoosh / ding / drum_sting / etc.）
- 字体: 检测系统字体，提示安装

完全离线：不依赖外网。
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BGM_DIR = ROOT / "data" / "library" / "bgm"
SFX_BASE = ROOT / "audio" / "sfx"


def _ff(*args, out: Path, timeout: int = 30):
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-y", *args, str(out)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed for {out.name}: {proc.stderr[:300]}")


def make_bgm():
    BGM_DIR.mkdir(parents=True, exist_ok=True)
    # 1) 简易电子节拍
    _ff(
        "-f", "lavfi", "-i", "sine=frequency=80:duration=200",
        "-f", "lavfi", "-i", "sine=frequency=240:duration=200",
        "-filter_complex",
        "[0]volume=0.3[bass];[1]volume=0.05[hi];"
        "[bass][hi]amix=inputs=2,tremolo=f=2:d=0.4",
        "-c:a", "libmp3lame", "-b:a", "192k",
        out=BGM_DIR / "_synth_beat.mp3",
    )
    # 2) 紧张感
    _ff(
        "-f", "lavfi", "-i", "sine=frequency=110:duration=180",
        "-f", "lavfi", "-i", "sine=frequency=165:duration=180",
        "-filter_complex",
        "[0]volume=0.25[bass];[1]volume=0.10[mid];"
        "[bass][mid]amix=inputs=2,vibrato=f=4",
        "-c:a", "libmp3lame", "-b:a", "192k",
        out=BGM_DIR / "_synth_tense.mp3",
    )
    # 3) 上扬科技感
    _ff(
        "-f", "lavfi", "-i", "sine=frequency=130:duration=180",
        "-f", "lavfi", "-i", "sine=frequency=196:duration=180",
        "-filter_complex",
        "[0]volume=0.2[a];[1]volume=0.15[b];"
        "[a][b]amix=inputs=2,aphaser=in_gain=0.4:out_gain=0.4:speed=2",
        "-c:a", "libmp3lame", "-b:a", "192k",
        out=BGM_DIR / "_synth_tech.mp3",
    )
    print(f"✓ BGM 占位 3 首 → {BGM_DIR}")


def make_sfx():
    """生成所有 BUILTIN_SFX 名义上的音效占位"""
    # whoosh
    _ff("-f", "lavfi",
        "-i", "anoisesrc=color=brown:duration=0.4",
        "-af", "afade=t=in:d=0.05,afade=t=out:st=0.3:d=0.1,volume=0.7,asetrate=22050,aresample=44100",
        out=SFX_BASE / "transitions" / "whoosh.mp3")

    _ff("-f", "lavfi",
        "-i", "anoisesrc=color=pink:duration=0.5",
        "-af", "afade=t=in:d=0.1,afade=t=out:st=0.4:d=0.1,volume=0.8",
        out=SFX_BASE / "transitions" / "whoosh_red.mp3")

    # ding
    _ff("-f", "lavfi",
        "-i", "sine=frequency=1760:duration=0.3",
        "-af", "afade=t=out:st=0.05:d=0.25,volume=0.6",
        out=SFX_BASE / "transitions" / "ding.mp3")

    # drum sting (低频脉冲)
    _ff("-f", "lavfi",
        "-i", "sine=frequency=80:duration=0.6",
        "-af", "afade=t=in:d=0.02,afade=t=out:st=0.3:d=0.3,volume=0.9",
        out=SFX_BASE / "emphasis" / "drum_sting.mp3")

    # shake_impact
    _ff("-f", "lavfi",
        "-i", "anoisesrc=color=brown:duration=0.3",
        "-af", "highpass=f=80,lowpass=f=400,volume=1.0,afade=t=out:st=0.1:d=0.2",
        out=SFX_BASE / "emphasis" / "shake_impact.mp3")

    # ehh (惊讶上滑)
    _ff("-f", "lavfi",
        "-i", "sine=frequency=400:duration=0.5",
        "-af", "asetrate=22050,aresample=44100,vibrato=f=10:d=0.3,afade=t=out:st=0.4:d=0.1,volume=0.5",
        out=SFX_BASE / "reactions" / "ehh.mp3")

    _ff("-f", "lavfi",
        "-i", "sine=frequency=300:duration=0.4",
        "-af", "vibrato=f=8:d=0.4,afade=t=out:st=0.3:d=0.1,volume=0.5",
        out=SFX_BASE / "reactions" / "eh.mp3")

    # gasp
    _ff("-f", "lavfi",
        "-i", "anoisesrc=color=white:duration=0.3",
        "-af", "highpass=f=2000,afade=t=in:d=0.1,afade=t=out:st=0.2:d=0.1,volume=0.4",
        out=SFX_BASE / "reactions" / "gasp.mp3")

    # thinking (滴答钟)
    _ff("-f", "lavfi",
        "-i", "sine=frequency=2000:duration=0.05",
        "-af", "volume=0.4",
        out=SFX_BASE / "reactions" / "thinking.mp3")

    # laugh_can (简化为短促笑声)
    _ff("-f", "lavfi",
        "-i", "sine=frequency=800:duration=1.5",
        "-af", "tremolo=f=12:d=0.7,afade=t=in:d=0.1,afade=t=out:st=1.2:d=0.3,volume=0.4",
        out=SFX_BASE / "reactions" / "laugh_can.mp3")

    # triangle (日韩综艺三角铁)
    _ff("-f", "lavfi",
        "-i", "sine=frequency=2640:duration=0.8",
        "-af", "afade=t=out:st=0.1:d=0.7,volume=0.5",
        out=SFX_BASE / "japanese_korean" / "triangle.mp3")

    # xylophone_down (失败感)
    _ff("-f", "lavfi",
        "-i", "sine=frequency=523.25:duration=0.2",
        "-f", "lavfi",
        "-i", "sine=frequency=349.23:duration=0.2",
        "-f", "lavfi",
        "-i", "sine=frequency=261.63:duration=0.4",
        "-filter_complex",
        "[0]adelay=0|0[a];[1]adelay=200|200[b];[2]adelay=400|400[c];"
        "[a][b][c]amix=inputs=3,volume=0.5",
        out=SFX_BASE / "japanese_korean" / "xylophone_down.mp3")

    # intro_whoosh / outro_ding 别名
    shutil.copy2(SFX_BASE / "transitions" / "whoosh.mp3",
                 SFX_BASE / "transitions" / "intro_whoosh.mp3")
    shutil.copy2(SFX_BASE / "transitions" / "ding.mp3",
                 SFX_BASE / "transitions" / "outro_ding.mp3")

    print(f"✓ SFX 占位 12 个 → {SFX_BASE}")


def check_fonts():
    """看系统字体可用性"""
    candidates = [
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc",
        "/Library/Fonts/Arial Unicode.ttf",
    ]
    available = [c for c in candidates if Path(c).exists()]
    print(f"系统字体可用: {len(available)}/{len(candidates)}")
    for c in available:
        print(f"  ✓ {c}")
    if not available:
        print("⚠️  没有中文字体，请安装 PingFang/思源黑体")
    print()
    print("可选下载抖音爆款字体（手动）：")
    print("  得意黑: https://github.com/atelier-anchor/smiley-sans")


def main():
    print("Seeding Pipi assets...")
    print()
    make_bgm()
    make_sfx()
    check_fonts()
    print()
    print("✅ 完成。所有文件都是 ffmpeg 合成的占位音，可工作但不好听。")
    print("   建议从 Pixabay/FreeMusicArchive 下真正的 BGM 替换 _synth_*.mp3")


if __name__ == "__main__":
    main()
