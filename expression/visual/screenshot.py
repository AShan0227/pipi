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
import re
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw

from core.state import PipiState, Shot


def _extract_url(text: str) -> str | None:
    """从 visual_prompt 抽 URL"""
    m = re.search(r'https?://[^\s\'"<>]+', text or "")
    return m.group(0) if m else None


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


def render(shot: Shot, out_path: str, state: PipiState) -> str:
    """主入口"""
    sb = state.storyboard
    width, height = sb.resolution if sb else (1080, 1920)
    fps = sb.fps if sb else 30
    duration = max(shot.duration, 0.5)

    cache_dir = Path(state.config.get("cache_dir", "./data/cache")) / "screenshots"
    cache_dir.mkdir(parents=True, exist_ok=True)

    # 从 visual_prompt 抽 URL
    url = _extract_url(shot.visual_prompt or "")
    if not url:
        # 没 URL，回落 image_motion
        from expression.visual.image_motion import render as imr
        return imr(shot, out_path, state)

    cache_key = hashlib.md5(url.encode("utf-8")).hexdigest()[:16]
    raw_png = cache_dir / f"{cache_key}.png"

    if not raw_png.exists():
        ok = _capture_screenshot(url, raw_png)
        if not ok:
            from expression.visual.image_motion import render as imr
            return imr(shot, out_path, state)

    # 加装饰
    decorated = cache_dir / f"{cache_key}_dec.png"
    _add_decoration(raw_png, state.brand, decorated)

    # ffmpeg：缓推 + 轻微抖动 + 视频化
    total_frames = int(duration * fps)
    # 智能裁剪到目标比例（垂直时聚焦上半 + 推拉）
    if width < height:
        # 竖屏：原图竖向，crop 中央
        vf = (
            f"scale={int(width*1.4)}:-2,crop={width}:{height},"
            f"zoompan=z='min(1.0+0.0010*on,1.15)':x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':"
            f"d={total_frames}:s={width}x{height}:fps={fps}"
        )
    else:
        vf = (
            f"scale=-2:{int(height*1.2)},crop={width}:{height},"
            f"zoompan=z='min(1.0+0.0010*on,1.15)':x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':"
            f"d={total_frames}:s={width}x{height}:fps={fps}"
        )

    cmd = [
        "ffmpeg", "-y",
        "-loop", "1", "-framerate", str(fps),
        "-i", str(decorated),
        "-vf", vf,
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-t", f"{duration:.2f}",
        "-r", str(fps),
        out_path,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        from expression.visual.image_motion import render as imr
        return imr(shot, out_path, state)
    return out_path
