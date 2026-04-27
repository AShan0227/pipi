"""音效库 - 综艺感的核心"""
from __future__ import annotations

from pathlib import Path

# 内置 SFX 名称表 - 实际文件需要用户自己放入或脚本下载
BUILTIN_SFX = {
    "whoosh": "transitions/whoosh.mp3",
    "whoosh_red": "transitions/whoosh_red.mp3",
    "ding": "transitions/ding.mp3",
    "drum_sting": "emphasis/drum_sting.mp3",
    "shake_impact": "emphasis/shake_impact.mp3",
    "ehh": "reactions/ehh.mp3",
    "eh_surprised": "reactions/eh.mp3",
    "laugh_can": "reactions/laugh_can.mp3",
    "gasp": "reactions/gasp.mp3",
    "thinking": "reactions/thinking.mp3",
    "triangle": "japanese_korean/triangle.mp3",
    "xylophone_down": "japanese_korean/xylophone_down.mp3",
    "intro_whoosh": "transitions/intro_whoosh.mp3",
    "outro_ding": "transitions/outro_ding.mp3",
}


def pick_sfx(name: str, base_dir: str = "./audio/sfx") -> str | None:
    rel = BUILTIN_SFX.get(name)
    if rel is None:
        return None
    p = Path(base_dir) / rel
    return str(p) if p.exists() else None


def all_sfx_names() -> list[str]:
    return list(BUILTIN_SFX.keys())
