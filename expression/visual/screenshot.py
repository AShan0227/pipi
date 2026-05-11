"""Screenshot 视觉引擎 - 用 Playwright 抓真实网页（推文/论文/仓库/新闻）截图

工作流：
1. 给定 URL → Playwright headless 截图
2. 圈红高亮关键区域 + 动态推拉
3. 输出 mp4

适配画面：
- X (Twitter) 推文 → 截推文卡片
- arXiv / news article → 截标题区
- GitHub repo → 截仓库主页
- 公司 announcement → 截 hero 区域
"""
from __future__ import annotations

import hashlib
import html
import json
import os
import re
import subprocess
from pathlib import Path
from urllib.parse import urlparse

import httpx
from PIL import Image, ImageDraw

from core.state import PipiState, Shot
from expression.visual.code_video import _hex, _load_font, _text_h, _text_w


_CARD_TOKEN_RE = re.compile(
    r"[A-Za-z]+(?:[-'][A-Za-z0-9]+)*"
    r"|\d+(?:\.\d+)?(?:[%％A-Za-z]+)?"
    r"|[\u4e00-\u9fff]"
    r"|[，。！？、：；,.!?;:/()（）【】\[\]-]"
    r"|\s+"
    r"|."
)


def _clean_source_text(text: str, limit: int = 260) -> str:
    cleaned = html.unescape(str(text or ""))
    cleaned = re.sub(r"<script\b[^>]*>.*?</script>", " ", cleaned, flags=re.I | re.S)
    cleaned = re.sub(r"<style\b[^>]*>.*?</style>", " ", cleaned, flags=re.I | re.S)
    cleaned = re.sub(r"<a\b[^>]*href=['\"][^'\"]+['\"][^>]*>", " ", cleaned, flags=re.I)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = re.sub(r"\b(?:Article|Comments)\s+URL\s*:?", " ", cleaned, flags=re.I)
    cleaned = re.sub(r"https?://\S+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ，。:：-|")
    return cleaned[:limit]


def _extract_url(text: str) -> str | None:
    """从 visual_prompt 抽 URL"""
    m = re.search(r'https?://[^\s\'"<>]+', text or "")
    return m.group(0) if m else None


def _extract_material_prompt(text: str) -> dict | None:
    raw = (text or "").strip()
    if not raw.startswith("{"):
        return None
    try:
        payload = json.loads(raw)
    except Exception:
        return None
    if not isinstance(payload, dict):
        return None
    if payload.get("kind") not in {"web_screenshot", "open_image"}:
        return None
    url = str(payload.get("url") or payload.get("source_url") or "").strip()
    local_path = str(payload.get("local_path") or "").strip()
    if not url and not local_path:
        return None
    return {
        "url": url,
        "local_path": local_path,
        "purpose": str(payload.get("purpose") or payload.get("title") or "原始来源").strip(),
        "title": str(payload.get("title") or "").strip(),
    }


def _shot_with_material_prompt(shot: Shot, spec: dict) -> Shot:
    url = str(spec.get("url") or "")
    purpose = str(spec.get("purpose") or spec.get("title") or "原始来源")
    return shot.model_copy(
        update={
            "visual_prompt": f"{url} {purpose}".strip(),
            "caption_overlay": shot.caption_overlay or purpose[:14],
        }
    )


def _capture_screenshot(url: str, out_path: Path, *, viewport_w: int = 1280, viewport_h: int = 1600) -> bool:
    """Playwright 截图"""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return False

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-blink-features=AutomationControlled"],
            )
            context = browser.new_context(
                viewport={"width": viewport_w, "height": viewport_h},
                user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
                device_scale_factor=2,
            )
            page = context.new_page()
            page.goto(url, wait_until="networkidle", timeout=20000)
            # X / arXiv 之类站会插 cookie banner，给个 1 秒时间渲染
            page.wait_for_timeout(1500)
            # 隐藏 cookie / banner
            try:
                page.evaluate("""
                    document.querySelectorAll('[data-testid="cookieBar"], .gdpr-banner, [aria-label="Cookie"]').forEach(e => e.remove());
                """)
            except Exception:
                pass
            page.screenshot(path=str(out_path), full_page=False)
            browser.close()
        return out_path.exists() and out_path.stat().st_size > 5000
    except Exception:
        return False


def _is_direct_image_url(url: str | None) -> bool:
    path = urlparse(url or "").path.lower()
    return path.endswith((".jpg", ".jpeg", ".png", ".webp"))


def _download_direct_image(url: str, out_path: Path) -> bool:
    try:
        response = httpx.get(
            url,
            headers={"User-Agent": "Mozilla/5.0 Pipi/0.1"},
            follow_redirects=True,
            timeout=30,
        )
        if response.status_code >= 400:
            return False
        out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = out_path.with_suffix(out_path.suffix + ".part")
        tmp_path.write_bytes(response.content)
        with Image.open(tmp_path) as img:
            img.convert("RGB").save(out_path)
        tmp_path.unlink(missing_ok=True)
        return out_path.exists() and out_path.stat().st_size > 2000
    except Exception:
        return False


def _add_decoration(image_path: Path, brand: dict, out_path: Path) -> Path:
    """给截图加品牌装饰条 + 圆角 + 投影"""
    img = Image.open(image_path).convert("RGB")
    W, H = img.size

    # 加红条 + 频道名
    final = Image.new("RGB", (W, H + 100), (10, 10, 10))
    final.paste(img, (0, 100))
    draw = ImageDraw.Draw(final)
    primary = brand.get("visual_brand", {}).get("colors", {}).get("primary", "#FF3B30")

    def hex2rgb(c):
        c = c.lstrip("#")
        return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16))

    draw.rectangle([(0, 0), (W, 100)], fill=hex2rgb(primary))

    final.save(out_path)
    return out_path


def _paste_cover(
    canvas: Image.Image,
    source: Image.Image,
    box: tuple[int, int, int, int],
    *,
    align_y: float = 0.0,
) -> None:
    """Paste source into box with cover-crop semantics."""
    x0, y0, x1, y1 = box
    box_w = max(1, x1 - x0)
    box_h = max(1, y1 - y0)
    src_w, src_h = source.size
    scale = max(box_w / src_w, box_h / src_h)
    new_size = (max(1, int(src_w * scale)), max(1, int(src_h * scale)))
    resized = source.resize(new_size, Image.Resampling.LANCZOS)
    left = max(0, (new_size[0] - box_w) // 2)
    top = max(0, int((new_size[1] - box_h) * align_y))
    crop = resized.crop((left, top, left + box_w, top + box_h))
    canvas.paste(crop, (x0, y0))


def _paste_contain(
    canvas: Image.Image,
    source: Image.Image,
    box: tuple[int, int, int, int],
    *,
    fill: tuple[int, int, int] = (8, 10, 14),
) -> tuple[int, int, int, int]:
    """Paste source into box without cropping any edge."""
    x0, y0, x1, y1 = box
    box_w = max(1, x1 - x0)
    box_h = max(1, y1 - y0)
    src_w, src_h = source.size
    scale = min(box_w / src_w, box_h / src_h)
    new_size = (max(1, int(src_w * scale)), max(1, int(src_h * scale)))
    resized = source.resize(new_size, Image.Resampling.LANCZOS)
    px = x0 + (box_w - new_size[0]) // 2
    py = y0 + (box_h - new_size[1]) // 2
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((x0, y0, x1, y1), fill=fill)
    canvas.paste(resized, (px, py))
    return (px, py, px + new_size[0], py + new_size[1])


def _layout_visible_source_box(state: PipiState, width: int, height: int, *, x_margin: int = 44, y_margin: int = 48) -> tuple[int, int, int, int]:
    """Area that remains visible after the fixed PIPI layout crop."""
    layout_cfg = state.config.get("output", {}).get("layout", {}) if state.config else {}
    if not layout_cfg.get("enabled") or state.target_aspect != "portrait":
        return (x_margin, y_margin, width - x_margin, height - y_margin)
    main_x = int(layout_cfg.get("main_x", 46))
    main_w = int(layout_cfg.get("main_width", width - main_x * 2))
    main_h = int(layout_cfg.get("main_height", 1060))
    scale = max(main_w / max(1, width), main_h / max(1, height))
    visible_h = int(main_h / max(scale, 0.001))
    top = max(y_margin, (height - visible_h) // 2 + y_margin)
    bottom = min(height - y_margin, (height + visible_h) // 2 - y_margin)
    return (x_margin, top, width - x_margin, bottom)


def _source_stage_margins(state: PipiState, *, default_x: int = 30, default_y: int = 38) -> tuple[int, int]:
    expr_cfg = state.config.get("expression", {}) if state.config else {}
    try:
        x_margin = int(expr_cfg.get("material_stage_visible_margin", default_x))
    except Exception:
        x_margin = default_x
    try:
        y_margin = int(expr_cfg.get("material_stage_y_margin", default_y))
    except Exception:
        y_margin = default_y
    return max(16, x_margin), max(24, y_margin)


def _source_for_url(state: PipiState, url: str | None) -> tuple[str, str]:
    """Return title/summary for a URL from the current state, if available."""
    if not url:
        return "", ""
    candidates = list(state.raw_items)
    if state.selected_topic:
        candidates.extend(state.selected_topic.source_items)
    for item in candidates:
        if item.url == url:
            return _clean_source_text(item.title or "", 140), _clean_source_text(item.summary or "", 260)
    return "", ""


def _purpose_from_prompt(prompt: str, url: str | None) -> str:
    purpose = (prompt or "").replace(url or "", "").strip()
    return _clean_source_text(re.sub(r"\s+", " ", purpose), 220)


def _split_overwide_token(token: str, font, max_w: int, draw: ImageDraw.ImageDraw) -> list[str]:
    """Break only the rare single token that cannot fit a card line."""
    parts: list[str] = []
    cur = ""
    for ch in token:
        candidate = cur + ch
        if cur and _text_w(candidate, font, draw) > max_w:
            parts.append(cur)
            cur = ch
        else:
            cur = candidate
    if cur:
        parts.append(cur)
    return parts


def _wrap_card_text(text: str, font, max_w: int, draw: ImageDraw.ImageDraw) -> list[str]:
    """Wrap card text without splitting English company/product names."""
    tokens = _CARD_TOKEN_RE.findall(re.sub(r"\s+", " ", text or "").strip())
    lines: list[str] = []
    cur = ""
    pending_space = False

    for token in tokens:
        if token.isspace():
            pending_space = bool(cur)
            continue

        pieces = [token]
        if _text_w(token, font, draw) > max_w:
            pieces = _split_overwide_token(token, font, max_w, draw)

        for piece in pieces:
            prefix = " " if pending_space and cur else ""
            candidate = cur + prefix + piece
            if cur and _text_w(candidate, font, draw) > max_w:
                lines.append(cur.rstrip())
                cur = piece
            else:
                cur = candidate
            pending_space = False

    if cur.strip():
        lines.append(cur.strip())
    return lines


def _render_source_card(shot: Shot, out_path: str, state: PipiState, url: str | None = None) -> str:
    """Deterministic fallback when a live webpage screenshot is unavailable.

    A clean citation card is much better than falling back to generic AI imagery
    for source/evidence moments.
    """
    sb = state.storyboard
    width, height = sb.resolution if sb else (1080, 1920)
    fps = sb.fps if sb else 30
    duration = max(shot.duration, 0.5)

    brand = state.brand.get("visual_brand", {})
    colors = brand.get("colors", {})
    bg = _hex(colors.get("bg_dark", "#0A0A0A"))
    text_color = _hex(colors.get("text", "#FFFFFF"))
    primary = _hex(colors.get("primary", "#FF3B30"))
    accent = _hex(colors.get("accent", "#FFD60A"))
    muted = (155, 165, 180)

    parsed = urlparse(url or "")
    domain = parsed.netloc.replace("www.", "") or "source"
    is_github = domain == "github.com" or domain.endswith(".github.com")
    title, summary = _source_for_url(state, url)
    purpose = _purpose_from_prompt(shot.visual_prompt or "", url)
    title = title or purpose or shot.caption_overlay or "原始来源"
    summary = summary or purpose or "这条视频使用该来源作为事实依据。"

    img = Image.new("RGB", (width, height), bg)
    draw = ImageDraw.Draw(img)
    scale = min(width / 1080, height / 1920)

    def u(value: int) -> int:
        return max(1, int(value * scale))

    # Subtle newsroom grid.
    for y in range(0, height, u(64)):
        draw.line([(0, y), (width, y)], fill=(20, 24, 30), width=1)
    for x in range(0, width, u(64)):
        draw.line([(x, 0), (x, height)], fill=(18, 22, 28), width=1)

    pad = u(72)
    browser_top = u(172)
    card_top = u(252)
    card_bottom = height - u(330)
    browser_bottom = card_bottom + u(58)
    draw.rounded_rectangle(
        [(pad, browser_top), (width - pad, browser_bottom)],
        radius=u(30),
        fill=(13, 17, 24),
        outline=(45, 54, 68),
        width=2,
    )
    draw.rectangle([(pad, browser_top + u(72)), (width - pad, browser_top + u(74))], fill=(45, 54, 68))
    for i, c in enumerate([(255, 95, 86), (255, 189, 46), (39, 201, 63)]):
        draw.ellipse(
            [(pad + u(36) + i * u(34), browser_top + u(26)), (pad + u(56) + i * u(34), browser_top + u(46))],
            fill=c,
        )
    address_x = pad + u(160)
    draw.rounded_rectangle(
        [(address_x, browser_top + u(18)), (width - pad - u(36), browser_top + u(56))],
        radius=u(19),
        fill=(28, 34, 44),
    )
    address = (domain + parsed.path)[:58]
    draw.text((address_x + u(22), browser_top + u(24)), address, font=_load_font(u(24)), fill=(170, 178, 190))

    draw.rounded_rectangle(
        [(pad, card_top), (width - pad, card_bottom)],
        radius=0 if is_github else u(18),
        fill=(246, 248, 250) if is_github else (18, 22, 30),
        outline=(208, 215, 222) if is_github else primary,
        width=2 if is_github else 4,
    )
    draw.rectangle([(0, 0), (width, u(112))], fill=primary)

    brand_font = _load_font(u(42))
    small_font = _load_font(u(36))
    tag_font = _load_font(u(40))
    title_font = _load_font(u(64))
    body_font = _load_font(u(42))
    url_font = _load_font(u(30))

    draw.text((pad, u(34)), state.brand.get("channel_name", "Pipi"), font=brand_font, fill=text_color)
    draw.text((width - pad - u(180), u(38)), "SOURCE", font=small_font, fill=(255, 240, 220))

    pill_y = card_top + u(50)
    pill_text = domain[:34]
    pill_w = _text_w(pill_text, tag_font, draw) + u(48)
    draw.rounded_rectangle(
        [(pad + u(50), pill_y), (pad + u(50) + pill_w, pill_y + u(68))],
        radius=u(34),
        fill=(36, 41, 47) if is_github else accent,
    )
    draw.text((pad + u(74), pill_y + u(12)), pill_text, font=tag_font, fill=(255, 255, 255) if is_github else (0, 0, 0))

    y = pill_y + u(116)
    title_fill = (36, 41, 47) if is_github else text_color
    body_fill = (87, 96, 106) if is_github else (220, 225, 235)
    rule_fill = (208, 215, 222) if is_github else (65, 75, 90)

    text_w = width - pad * 2 - u(100)
    title_lines = _wrap_card_text(title, title_font, text_w, draw)
    while len(title_lines) > 4 and title_font.size > u(48):
        title_font = _load_font(int(title_font.size * 0.9))
        title_lines = _wrap_card_text(title, title_font, text_w, draw)
    for line in title_lines[:4]:
        draw.text((pad + u(50), y), line, font=title_font, fill=title_fill)
        y += _text_h(line, title_font, draw) + u(18)

    y += u(28)
    draw.line([(pad + u(50), y), (width - pad - u(50), y)], fill=rule_fill, width=2)
    y += u(48)

    for line in _wrap_card_text(summary, body_font, text_w, draw)[:4]:
        draw.text((pad + u(50), y), line, font=body_font, fill=body_fill)
        y += _text_h(line, body_font, draw) + u(18)

    if is_github:
        stat_y = min(y + u(40), card_bottom - u(210))
        stat_font = _load_font(u(32))
        for i, label in enumerate(["README", "Issues", "Stars"]):
            x = pad + u(50) + i * u(250)
            draw.rounded_rectangle([(x, stat_y), (x + u(190), stat_y + u(58))], radius=u(8), fill=(255, 255, 255), outline=(208, 215, 222))
            draw.text((x + u(22), stat_y + u(14)), label, font=stat_font, fill=(87, 96, 106))

    if url:
        url_text = url[:86]
        url_y = card_bottom - u(128)
        for line in _wrap_card_text(url_text, url_font, text_w, draw)[:2]:
            draw.text((pad + u(50), url_y), line, font=url_font, fill=muted)
            url_y += _text_h(line, url_font, draw) + u(10)

    out_p = Path(out_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    png_path = out_p.with_suffix(".source.png")
    img.save(png_path)

    vf = f"scale={width}:{height},setsar=1,fps={fps}"
    cmd = [
        "ffmpeg", "-y",
        "-loop", "1", "-framerate", str(fps),
        "-i", str(png_path),
        "-vf", vf,
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-t", f"{duration:.2f}",
        "-r", str(fps),
        out_path,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(f"source card render failed: {proc.stderr[:500]}")
    return out_path


def _render_no_text_source_fallback(shot: Shot, out_path: str, state: PipiState, url: str | None = None) -> str:
    """Fallback for unavailable sources without creating text-only image cards."""
    from expression.visual import image_motion

    parsed = urlparse(url or "")
    domain = parsed.netloc.replace("www.", "")
    topic = f"AI news source context from {domain}" if domain else "AI news source verification context"
    shot.visual_prompt = (
        f"{topic}, abstract source verification scene, browser window shapes and evidence board, "
        "stable documentary technology visual, no readable text, no watermark, local no-text template"
    )
    shot.caption_overlay = ""
    result = image_motion.render(shot, out_path, state)
    if not shot.asset_status.startswith("ready"):
        shot.asset_status = "ready_fallback_image_motion"
    return result


def _render_live_screenshot_card(
    screenshot_path: Path,
    shot: Shot,
    out_path: str,
    state: PipiState,
    url: str,
) -> str:
    """Render real webpage evidence without creating a second subtitle layer.

    The outer editorial layout already owns captions and the bottom hook. Large
    source-summary cards inside the visual layer made screenshots look like
    duplicated subtitles, so this renderer is now screenshot-first with only a
    compact attribution label.
    """
    sb = state.storyboard
    width, height = sb.resolution if sb else (1080, 1920)
    fps = sb.fps if sb else 30
    duration = max(shot.duration, 0.5)

    brand = state.brand.get("visual_brand", {})
    colors = brand.get("colors", {})
    bg = _hex(colors.get("bg_dark", "#0A0A0A"))
    text_color = _hex(colors.get("text", "#FFFFFF"))
    accent = _hex(colors.get("accent", "#FFD60A"))

    parsed = urlparse(url)
    domain = parsed.netloc.replace("www.", "") or "source"
    title, _summary = _source_for_url(state, url)
    purpose = _purpose_from_prompt(shot.visual_prompt or "", url)
    title = title or purpose or shot.caption_overlay or "原始来源"

    img = Image.new("RGB", (width, height), bg)
    draw = ImageDraw.Draw(img)
    scale = min(width / 1080, height / 1920)

    def u(value: int) -> int:
        return max(1, int(value * scale))

    # Quiet grid background.
    for y in range(0, height, u(72)):
        draw.line([(0, y), (width, y)], fill=(20, 24, 30), width=1)

    margin_x, margin_y = _source_stage_margins(state, default_x=30, default_y=38)
    pad = u(margin_x)
    safe_x0, safe_y0, safe_x1, safe_y1 = _layout_visible_source_box(
        state,
        width,
        height,
        x_margin=pad,
        y_margin=u(margin_y),
    )
    browser_top = safe_y0
    browser_bottom = safe_y1
    browser_box = (pad, browser_top, width - pad, browser_bottom)
    draw.rounded_rectangle(
        [(browser_box[0], browser_box[1]), (browser_box[2], browser_box[3])],
        radius=u(26),
        fill=(12, 15, 22),
        outline=(56, 64, 80),
        width=2,
    )
    chrome_h = u(70)
    for i, c in enumerate([(255, 95, 86), (255, 189, 46), (39, 201, 63)]):
        draw.ellipse(
            [(pad + u(34) + i * u(32), browser_top + u(24)), (pad + u(52) + i * u(32), browser_top + u(42))],
            fill=c,
        )
    addr_x = pad + u(150)
    draw.rounded_rectangle(
        [(addr_x, browser_top + u(17)), (width - pad - u(34), browser_top + u(53))],
        radius=u(18),
        fill=(29, 34, 44),
    )
    draw.text((addr_x + u(20), browser_top + u(22)), domain[:46], font=_load_font(u(23)), fill=(170, 178, 190))

    shot_box = (pad + u(18), browser_top + chrome_h, width - pad - u(18), browser_bottom - u(18))
    base_img = img.copy()
    page = Image.open(screenshot_path).convert("RGB")

    def draw_foreground(target: Image.Image, fitted_box: tuple[int, int, int, int]) -> None:
        fg_draw = ImageDraw.Draw(target)
        alpha = target.mode == "RGBA"
        pill_fill = (8, 10, 14, 235) if alpha else (8, 10, 14)
        accent_fill = (*accent, 255) if alpha else accent
        text_fill = (*text_color, 255) if alpha else text_color
        fg_draw.rectangle([(fitted_box[0], fitted_box[1]), (fitted_box[2], fitted_box[3])], outline=(42, 49, 62), width=2)
        pill_font = _load_font(u(27))
        label = f"source: {domain}"[:42]
        pill_w = min(width - pad * 2, _text_w(label, pill_font, fg_draw) + u(52))
        pill_h = u(52)
        pill_x = pad + u(22)
        pill_y = min(browser_bottom - u(78), fitted_box[3] + u(16))
        fg_draw.rounded_rectangle(
            [(pill_x, pill_y), (pill_x + pill_w, pill_y + pill_h)],
            radius=u(26),
            fill=pill_fill,
            outline=accent_fill,
            width=2,
        )
        fg_draw.text((pill_x + u(24), pill_y + u(12)), label, font=pill_font, fill=text_fill)

    if _should_scroll_screenshot(page, shot_box, state, duration):
        foreground = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw_foreground(foreground, shot_box)
        return _render_scrolling_page_video(
            base_img=base_img,
            page=page,
            foreground_img=foreground,
            shot_box=shot_box,
            out_path=out_path,
            fps=fps,
            duration=duration,
            scroll_cfg=_screenshot_scroll_config(state),
        )

    fitted_box = _paste_contain(img, page, shot_box, fill=(8, 10, 14))
    draw_foreground(img, fitted_box)

    out_p = Path(out_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    png_path = out_p.with_suffix(".live_source.png")
    img.save(png_path)

    cmd = [
        "ffmpeg", "-y",
        "-loop", "1", "-framerate", str(fps),
        "-i", str(png_path),
        "-vf", f"scale={width}:{height},setsar=1,fps={fps}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-t", f"{duration:.2f}",
        "-r", str(fps),
        out_path,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(f"live screenshot card render failed: {proc.stderr[:500]}")
    return out_path


def _screenshot_scroll_config(state: PipiState) -> dict:
    output_cfg = state.config.get("output", {}) if state.config else {}
    return dict(output_cfg.get("screenshot") or {})


def _scroll_progress_expr(
    duration: float,
    *,
    start_hold_ratio: float = 0.16,
    end_hold_ratio: float = 0.14,
) -> str:
    """FFmpeg expression: hold, ease-scroll, then hold on the bottom."""
    duration = max(0.001, float(duration or 0.001))
    start_hold = max(0.0, min(duration * 0.4, duration * start_hold_ratio))
    end_hold = max(0.0, min(duration * 0.4, duration * end_hold_ratio))
    active_start = start_hold
    active_end = max(active_start + 0.1, duration - end_hold)
    active = max(0.1, active_end - active_start)
    return (
        f"if(lt(t,{active_start:.3f}),0,"
        f"if(gt(t,{active_end:.3f}),1,"
        f"(0.5-0.5*cos(PI*(t-{active_start:.3f})/{active:.3f}))))"
    )


def _should_scroll_screenshot(page: Image.Image, shot_box: tuple[int, int, int, int], state: PipiState, duration: float) -> bool:
    cfg = _screenshot_scroll_config(state)
    if cfg.get("scroll_enabled", True) is False:
        return False
    if duration < float(cfg.get("min_duration_seconds", 1.8)):
        return False
    shot_w = max(1, shot_box[2] - shot_box[0])
    shot_h = max(1, shot_box[3] - shot_box[1])
    resized_h = int(page.height * shot_w / max(1, page.width))
    threshold = float(cfg.get("scroll_threshold", 1.18))
    return resized_h > shot_h * threshold


def _render_scrolling_page_video(
    *,
    base_img: Image.Image,
    page: Image.Image,
    foreground_img: Image.Image,
    shot_box: tuple[int, int, int, int],
    out_path: str,
    fps: int,
    duration: float,
    scroll_cfg: dict | None = None,
) -> str:
    out_p = Path(out_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    shot_w = max(2, shot_box[2] - shot_box[0])
    shot_h = max(2, shot_box[3] - shot_box[1])
    page_h = max(shot_h, int(page.height * shot_w / max(1, page.width)))
    page_resized = page.resize((shot_w, page_h), Image.Resampling.LANCZOS)

    base_png = out_p.with_suffix(".scroll_base.png")
    page_png = out_p.with_suffix(".scroll_page.png")
    fg_png = out_p.with_suffix(".scroll_fg.png")
    base_img.save(base_png)
    page_resized.save(page_png)
    foreground_img.save(fg_png)

    if page_h <= shot_h:
        y_expr = "0"
    else:
        cfg = scroll_cfg or {}
        progress = _scroll_progress_expr(
            duration,
            start_hold_ratio=float(cfg.get("scroll_start_hold_ratio", 0.16)),
            end_hold_ratio=float(cfg.get("scroll_end_hold_ratio", 0.14)),
        )
        # Hold the title, then ease through the article, then hold on the bottom
        # so the screenshot reads like a camera move instead of a raw page scroll.
        y_expr = f"(ih-oh)*({progress})"
    filter_complex = (
        f"[0:v]scale={base_img.width}:{base_img.height},setsar=1[base];"
        f"[1:v]crop={shot_w}:{shot_h}:0:'{y_expr}',setsar=1[view];"
        f"[base][view]overlay={shot_box[0]}:{shot_box[1]}[withpage];"
        f"[2:v]scale={base_img.width}:{base_img.height},format=rgba[fg];"
        f"[withpage][fg]overlay=0:0,format=yuv420p,fps={fps}[outv]"
    )
    cmd = [
        "ffmpeg", "-y",
        "-loop", "1", "-framerate", str(fps), "-t", f"{duration:.2f}", "-i", str(base_png),
        "-loop", "1", "-framerate", str(fps), "-t", f"{duration:.2f}", "-i", str(page_png),
        "-loop", "1", "-framerate", str(fps), "-t", f"{duration:.2f}", "-i", str(fg_png),
        "-filter_complex", filter_complex,
        "-map", "[outv]",
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-r", str(fps),
        "-t", f"{duration:.2f}",
        out_path,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if proc.returncode != 0:
        raise RuntimeError(f"scrolling screenshot render failed: {proc.stderr[:500]}")
    return out_path


def _render_direct_image_visual(
    image_path: Path,
    shot: Shot,
    out_path: str,
    state: PipiState,
    url: str,
) -> str:
    """Render an open-license image as visual material, not as a source card."""
    sb = state.storyboard
    width, height = sb.resolution if sb else (1080, 1920)
    fps = sb.fps if sb else 30
    duration = max(shot.duration, 0.5)

    brand = state.brand.get("visual_brand", {})
    colors = brand.get("colors", {})
    bg = _hex(colors.get("bg_dark", "#0A0A0A"))
    text_color = _hex(colors.get("text", "#FFFFFF"))
    accent = _hex(colors.get("accent", "#FFD60A"))

    source = Image.open(image_path).convert("RGB")
    canvas = Image.new("RGB", (width, height), bg)
    # Full-bleed context from the image itself, darkened so the foreground reads.
    bg_layer = Image.new("RGB", (width, height), bg)
    _paste_cover(bg_layer, source, (0, 0, width, height), align_y=0.5)
    canvas = Image.blend(bg_layer, canvas, 0.42)

    draw = ImageDraw.Draw(canvas)
    scale = min(width / 1080, height / 1920)

    def u(value: int) -> int:
        return max(1, int(value * scale))

    margin_x, margin_y = _source_stage_margins(state, default_x=30, default_y=42)
    margin = u(margin_x)
    image_box = _layout_visible_source_box(state, width, height, x_margin=margin, y_margin=u(margin_y))
    x0, y0, x1, y1 = image_box
    box_w = x1 - x0
    box_h = y1 - y0
    src_w, src_h = source.size
    fit = min(box_w / src_w, box_h / src_h)
    fitted = source.resize((max(1, int(src_w * fit)), max(1, int(src_h * fit))), Image.Resampling.LANCZOS)
    fx = x0 + (box_w - fitted.size[0]) // 2
    fy = y0 + (box_h - fitted.size[1]) // 2
    draw.rounded_rectangle(
        [(fx - u(12), fy - u(12)), (fx + fitted.size[0] + u(12), fy + fitted.size[1] + u(12))],
        radius=u(22),
        fill=(10, 12, 18),
        outline=(80, 86, 96),
        width=2,
    )
    canvas.paste(fitted, (fx, fy))

    parsed = urlparse(url)
    domain = parsed.netloc.replace("www.", "") or "open image"
    pill_font = _load_font(u(28))
    draw.rounded_rectangle(
        [(margin, u(70)), (margin + u(360), u(120))],
        radius=u(25),
        fill=(0, 0, 0),
        outline=accent,
        width=2,
    )
    draw.text((margin + u(22), u(82)), domain[:28], font=pill_font, fill=accent)

    out_p = Path(out_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    png_path = out_p.with_suffix(".open_image.png")
    canvas.save(png_path)

    cmd = [
        "ffmpeg", "-y",
        "-loop", "1", "-framerate", str(fps),
        "-i", str(png_path),
        "-vf", f"scale={width}:{height},setsar=1,fps={fps}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-t", f"{duration:.2f}",
        "-r", str(fps),
        out_path,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(f"direct image visual render failed: {proc.stderr[:500]}")
    return out_path


def render(shot: Shot, out_path: str, state: PipiState) -> str:
    """主入口"""
    original_shot = shot
    material_spec = _extract_material_prompt(shot.visual_prompt or "")
    if material_spec:
        shot = _shot_with_material_prompt(shot, material_spec)

    sb = state.storyboard
    width, height = sb.resolution if sb else (1080, 1920)
    fps = sb.fps if sb else 30
    duration = max(shot.duration, 0.5)

    cache_dir = Path(state.config.get("cache_dir", "./data/cache")) / "screenshots"
    cache_dir.mkdir(parents=True, exist_ok=True)

    # 从 visual_prompt 抽 URL
    url = str(material_spec.get("url") or "").strip() if material_spec else _extract_url(shot.visual_prompt or "")
    if not url:
        return _render_no_text_source_fallback(shot, out_path, state, url=None)

    if material_spec and material_spec.get("local_path"):
        local_path = Path(str(material_spec["local_path"])).expanduser()
        if local_path.exists():
            try:
                result = _render_live_screenshot_card(local_path, shot, out_path, state, url=url)
                original_shot.asset_status = "ready_local_screenshot"
                return result
            except Exception:
                pass

    if os.getenv("PIPI_DISABLE_LIVE_SCREENSHOT", "0") == "1":
        return _render_no_text_source_fallback(shot, out_path, state, url=url)

    cache_key = hashlib.md5(url.encode("utf-8")).hexdigest()[:16]
    raw_png = cache_dir / f"{cache_key}.png"

    if _is_direct_image_url(url):
        if not raw_png.exists():
            ok = _download_direct_image(url, raw_png)
            if not ok:
                return _render_no_text_source_fallback(shot, out_path, state, url=url)
        try:
            return _render_direct_image_visual(raw_png, shot, out_path, state, url=url)
        except Exception:
            return _render_no_text_source_fallback(shot, out_path, state, url=url)

    if not raw_png.exists():
        ok = _capture_screenshot(url, raw_png)
        if not ok:
            return _render_no_text_source_fallback(shot, out_path, state, url=url)

    try:
        return _render_live_screenshot_card(raw_png, shot, out_path, state, url=url)
    except Exception:
        return _render_no_text_source_fallback(shot, out_path, state, url=url)
