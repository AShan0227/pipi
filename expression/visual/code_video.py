"""Deprecated Code-as-Video card renderer.

The project used to draw data/timeline/text cards here. Those cards repeatedly
looked like fake evidence and often duplicated subtitles, so production now
keeps the module only for shared font/wrap helpers and renders a plain black
hold whenever the legacy ``code_video`` engine is requested.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from PIL import ImageFont

from core.state import PipiState, Shot

FONT_CANDIDATES = [
    os.getenv("PIPI_TITLE_FONT", ""),
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
    "/Library/Fonts/Arial Unicode.ttf",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/Helvetica.ttc",
    str(Path.home() / "Library/Fonts/SmileySans-Oblique.ttf"),
    str(Path.home() / "Library/Fonts/SourceHanSansCN-Bold.otf"),
]
FONT_CANDIDATES = [p for p in FONT_CANDIDATES if p]


def _load_font(size: int) -> ImageFont.FreeTypeFont:
    for path in FONT_CANDIDATES:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()


def _hex(c: str) -> tuple:
    c = c.lstrip("#")
    if len(c) == 6:
        return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16))
    return (255, 255, 255)


def _render_black_hold(shot: Shot, out_path: str, state: PipiState) -> str:
    from expression.visual import blank

    blank.render(shot, out_path, state)
    shot.asset_status = "ready_text_card_disabled_blank"
    shot.caption_overlay = ""
    return out_path


def render(shot: Shot, out_path: str, state: PipiState, force_fallback: bool = False) -> str:
    """Render legacy text-card requests as black.

    Keep the public function so older director/guard code can still call it,
    but never draw a generated card. Real visuals should come from source
    material plus motion effects.
    """
    state.add_decision(
        agent="visual.code_video",
        decision_type="deprecated_code_video_blank",
        chosen={"shot_id": shot.shot_id, "out_path": out_path},
        rationale="code_video 卡片模块已下线；缺素材时用黑场暴露问题，不再生成资料卡/背景补充卡。",
        confidence=0.94,
    )
    return _render_black_hold(shot, out_path, state)


def _text_w(text, font, draw):
    bbox = draw.textbbox((0, 0), text, font=font)
    return bbox[2] - bbox[0]


def _text_h(text, font, draw):
    bbox = draw.textbbox((0, 0), text, font=font)
    return bbox[3] - bbox[1]


def _wrap_text(text: str, font, max_w: int, draw) -> list[str]:
    if not text:
        return [""]
    lines: list[str] = []
    cur = ""
    for token in _wrap_tokens(text):
        sep = "" if _is_cjk_token(token) or not cur or cur.endswith((" ", "/", "-")) else " "
        test = cur + sep + token if cur else token
        if _text_w(test, font, draw) > max_w:
            if cur:
                lines.append(cur)
                cur = token
            else:
                cur = token
            if _text_w(cur, font, draw) > max_w:
                pieces = _split_overwide_token(cur, font, max_w, draw)
                lines.extend(pieces[:-1])
                cur = pieces[-1] if pieces else ""
        else:
            cur = test
    if cur:
        lines.append(cur)
    return lines or [""]


def _wrap_tokens(text: str) -> list[str]:
    """Token-aware wrapping: Chinese can wrap per char; English words stay whole."""
    return re.findall(r"[A-Za-z0-9][A-Za-z0-9._/+&-]*|[\u4e00-\u9fff]|[^\s]", text)


def _is_cjk_token(token: str) -> bool:
    return bool(re.fullmatch(r"[\u4e00-\u9fff]", token))


def _split_overwide_token(token: str, font, max_w: int, draw) -> list[str]:
    pieces: list[str] = []
    cur = ""
    for ch in token:
        test = cur + ch
        if cur and _text_w(test, font, draw) > max_w:
            pieces.append(cur)
            cur = ch
        else:
            cur = test
    if cur:
        pieces.append(cur)
    return pieces or [token]
