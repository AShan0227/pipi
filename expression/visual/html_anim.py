"""Local HTML/Canvas animation templates.

This is the first step of the VisualSpec -> HTML/SVG/Canvas -> frames -> ffmpeg
route. It keeps the creative output structured: director/screenwriter can ask
for a finite VisualSpec component, while this module owns the motion template.
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from apis.open_design_adapter import export_manifest_for_shot
from core.state import PipiState, Shot
from core.visual_spec import VisualSpec, compact_text, parse_visual_spec, public_visual_spec, sanitize_public_text


def _safe_json(data: object) -> str:
    return json.dumps(data, ensure_ascii=False).replace("</", "<\\/")


def _short_label(value: object, fallback: str = "", limit: int = 16) -> str:
    text = sanitize_public_text(value).strip(" ，。！？!?:：'‘’“”")
    text = text.replace("……", " ").replace("...", " ").replace("…", " ")
    text = " ".join(text.split())
    if not text:
        return fallback
    if any(marker in text for marker in ("这一句", "真正的信号", "我的判断是", "但今天")):
        return fallback
    if len(text) <= limit:
        return text
    for part in [p.strip(" ，。！？!?:：'‘’“”") for p in re.split(r"[，。！？!?；;:：]", text)]:
        if any(marker in part for marker in ("这一句", "真正的信号", "我的判断是", "但今天")):
            continue
        if 3 <= len(part) <= limit:
            return part
    return fallback


def _short_items(items: list, *, limit: int = 10, max_items: int = 4) -> list[str]:
    out: list[str] = []
    for item in items or []:
        if isinstance(item, dict):
            raw = item.get("label") or item.get("title") or item.get("text") or item.get("name") or item.get("value")
        else:
            raw = item
        label = _short_label(raw, "", limit)
        if label and label not in out:
            out.append(label)
        if len(out) >= max_items:
            break
    return out


def build_visual_spec_html(spec: VisualSpec, *, width: int, height: int, brand: dict) -> str:
    spec = public_visual_spec(spec)
    bridge_component = spec.component in {"transition_card", "process_card"}
    colors = (brand.get("visual_brand", {}) if brand else {}).get("colors", {})
    bg = colors.get("bg_dark", "#090B10")
    text = colors.get("text", "#FFFFFF")
    accent = spec.accent or colors.get("accent", "#6EE7D8")
    primary = colors.get("primary", "#FFD60A")
    bridge_kicker = _short_label(spec.kicker, "信息补充", 12) if bridge_component else compact_text(spec.kicker, 24)
    bridge_title = _short_label(spec.title, "", 22) if bridge_component else ""
    if bridge_component and (not bridge_title or bridge_title == bridge_kicker):
        bridge_title = "换个角度看"
    bridge_body_raw = sanitize_public_text(spec.body or spec.subtitle)
    if bridge_component and any(marker in bridge_body_raw for marker in ("这一句", "真正的信号", "我的判断是", "但今天")):
        bridge_body = ""
    else:
        bridge_body = compact_text(bridge_body_raw, 72) if bridge_component else ""
    payload = {
        "component": spec.component,
        "kicker": bridge_kicker if bridge_component else compact_text(spec.kicker, 24),
        "title": (
            bridge_title
            if bridge_component
            else compact_text(spec.title, 44)
        ),
        "subtitle": "" if bridge_component else compact_text(spec.subtitle, 58),
        "body": bridge_body if bridge_component else compact_text(spec.body, 84),
        "metrics": spec.metrics,
        "items": _short_items(spec.items) if bridge_component else spec.items[:6],
        "source_name": compact_text(spec.source_name, 36),
        "source_url": compact_text(spec.source_url, 60),
        "accent": accent,
        "primary": primary,
        "text": text,
        "bg": bg,
    }
    return f"""<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width={width}, initial-scale=1">
  <style>
    html,body{{margin:0;width:{width}px;height:{height}px;overflow:hidden;background:{bg};}}
    canvas{{display:block;width:{width}px;height:{height}px;}}
  </style>
</head>
<body>
<canvas id="stage" width="{width}" height="{height}"></canvas>
<script>
const SPEC = {_safe_json(payload)};
const W = {width}, H = {height};
const canvas = document.getElementById('stage');
const ctx = canvas.getContext('2d');
function roundRect(x,y,w,h,r) {{
  ctx.beginPath();
  ctx.moveTo(x+r,y);
  ctx.arcTo(x+w,y,x+w,y+h,r);
  ctx.arcTo(x+w,y+h,x,y+h,r);
  ctx.arcTo(x,y+h,x,y,r);
  ctx.arcTo(x,y,x+w,y,r);
  ctx.closePath();
}}
function drawText(text,x,y,maxWidth,lineHeight,maxLines,font,fill) {{
  ctx.font = font; ctx.fillStyle = fill; ctx.textBaseline = 'top';
  const tokens = String(text || '').match(/[A-Za-z0-9#./:+-]+|\\s+|./g) || [];
  let line = '', lines = [];
  for (const token of tokens) {{
    const piece = /^\\s+$/.test(token) ? ' ' : token;
    const next = line + piece;
    if (line && ctx.measureText(next).width > maxWidth) {{
      lines.push(line.trimEnd());
      line = piece.trimStart();
    }} else {{
      line = next;
    }}
    while (ctx.measureText(line).width > maxWidth && line.length > 1) {{
      let cut = line.length - 1;
      while (cut > 1 && ctx.measureText(line.slice(0, cut)).width > maxWidth) cut--;
      lines.push(line.slice(0, cut));
      line = line.slice(cut);
    }}
  }}
  if (line.trim()) lines.push(line.trim());
  lines.slice(0,maxLines).forEach((ln,i)=>ctx.fillText(ln,x,y+i*lineHeight));
  return y + Math.min(lines.length,maxLines)*lineHeight;
}}
function ease(t) {{ return 1 - Math.pow(1 - Math.max(0, Math.min(1, t)), 3); }}
function normaliseItems(items) {{
  return (items || []).slice(0, 5).map((item) => {{
    if (typeof item === 'string') return item;
    if (!item || typeof item !== 'object') return String(item || '');
    const label = item.label || item.title || item.text || item.name || '';
    const value = item.value || item.summary || item.body || '';
    return label && value ? `${{label}}：${{value}}` : (label || value);
  }}).filter(Boolean);
}}
function componentLabel() {{
  return {{
    transition_card: '信息补充',
    process_card: '逻辑推进'
  }}[SPEC.component] || '结构动画';
}}
function drawBridge(progress=1) {{
  const p = ease(progress);
  const bg = SPEC.bg, accent = SPEC.accent, primary = SPEC.primary, text = SPEC.text;
  const g = ctx.createLinearGradient(0,0,W,H);
  g.addColorStop(0,bg); g.addColorStop(.62,'#0E161C'); g.addColorStop(1,'#12171D');
  ctx.fillStyle = g; ctx.fillRect(0,0,W,H);
  ctx.strokeStyle = 'rgba(255,255,255,.055)';
  for(let x=-120 + p*70;x<W+80;x+=42){{ctx.beginPath();ctx.moveTo(x,0);ctx.lineTo(x+220,H);ctx.stroke();}}
  for(let y=122;y<H*.72;y+=38){{for(let x=70;x<W-70;x+=38){{ctx.fillStyle='rgba(255,255,255,.055)';ctx.fillRect(x,y,3,3);}}}}
  const x=118,y=Math.floor(H*.28),w=W-236,h=Math.floor(H*.34);
  roundRect(x,y,w,h,22); ctx.fillStyle='rgba(12,16,22,.90)'; ctx.fill();
  ctx.strokeStyle='rgba(255,255,255,.24)'; ctx.lineWidth=2; ctx.stroke();
  ctx.fillStyle=accent; ctx.fillRect(x+32,y+34,Math.max(48,(w-64)*p),8);
  ctx.fillStyle=accent; ctx.font='800 32px -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif';
  ctx.fillText(SPEC.kicker || componentLabel(), x+38, y+66);
  let ty = drawText(SPEC.title || '换个角度看', x+38, y+122, w-76, 66, 2,
    '900 52px -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif', text) + 22;
  if (SPEC.body) {{
    ty = drawText(SPEC.body, x+38, ty, w-76, 38, 2,
      '650 28px -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif', 'rgba(255,255,255,.76)') + 14;
  }}
  const items = normaliseItems(SPEC.items);
  if (items.length) {{
    const chipGap = 16;
    const chipW = (w - 76 - chipGap) / 2;
    const chipH = 62;
    items.slice(0,4).forEach((label, i) => {{
      const cx = x + 38 + (i % 2) * (chipW + chipGap);
      const cy = Math.min(y + h - chipH - 34, ty + Math.floor(i / 2) * (chipH + 14));
      roundRect(cx, cy, chipW * p, chipH, 16); ctx.fillStyle='rgba(255,255,255,.075)'; ctx.fill();
      ctx.strokeStyle='rgba(255,255,255,.14)'; ctx.lineWidth=2; ctx.stroke();
      ctx.fillStyle = i % 2 ? primary : accent;
      roundRect(cx+18, cy+22, 18, 18, 9); ctx.fill();
      drawText(String(label).slice(0,18), cx+48, cy+17, chipW-64, 30, 1,
        '750 24px -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif', 'rgba(255,255,255,.88)');
    }});
  }}
}}
function draw(progress=1) {{
  const p = ease(progress);
  if (['transition_card','process_card'].includes(SPEC.component)) {{
    drawBridge(p);
    return;
  }}
  const bg = SPEC.bg, accent = SPEC.accent, primary = SPEC.primary, text = SPEC.text;
  const g = ctx.createLinearGradient(0,0,W,H);
  g.addColorStop(0,bg); g.addColorStop(1,'#142028');
  ctx.fillStyle = g; ctx.fillRect(0,0,W,H);
  ctx.strokeStyle = 'rgba(255,255,255,.055)';
  for(let x=0;x<W;x+=54){{ctx.beginPath();ctx.moveTo(x,0);ctx.lineTo(x,H);ctx.stroke();}}
  for(let y=0;y<H;y+=54){{ctx.beginPath();ctx.moveTo(0,y);ctx.lineTo(W,y);ctx.stroke();}}
  const x=94,y=Math.floor(H*.23),w=W-188,h=Math.floor(H*.44);
  ctx.globalAlpha = .94;
  roundRect(x,y,w,h,26); ctx.fillStyle='rgba(15,21,30,.94)'; ctx.fill();
  ctx.strokeStyle=accent; ctx.lineWidth=4; ctx.stroke();
  ctx.globalAlpha = 1;
  ctx.fillStyle = accent; ctx.fillRect(x, y, 12, h);
  ctx.fillStyle = accent; ctx.font='700 30px -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif';
  ctx.fillText(SPEC.kicker || 'VISUAL SPEC', x+44, y+38);
  let ty = y + 94;
  ty = drawText(SPEC.title || '结构化动画', x+44, ty, w-88, 58, 2,
    '800 48px -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif', text) + 8;
  if (SPEC.subtitle) ty = drawText(SPEC.subtitle, x+44, ty, w-88, 44, 2,
    '500 30px -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif', 'rgba(255,255,255,.76)') + 18;
  const pairs = Object.entries(SPEC.metrics || {{}}).slice(0,4);
  if (pairs.length) {{
    const chipW = (w-118)/2, chipH = 118;
    pairs.forEach(([k,v],i)=>{{
      const cx=x+44+(i%2)*(chipW+30), cy=ty+Math.floor(i/2)*(chipH+24);
      roundRect(cx,cy,chipW*p,chipH,18); ctx.fillStyle='rgba(255,255,255,.08)'; ctx.fill();
      ctx.strokeStyle='rgba(255,255,255,.16)'; ctx.lineWidth=2; ctx.stroke();
      ctx.fillStyle=accent; ctx.font='700 24px -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif';
      ctx.fillText(String(k).slice(0,14),cx+24,cy+22);
      ctx.fillStyle=text; ctx.font='900 38px -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif';
      ctx.fillText(String(v).slice(0,12),cx+24,cy+62);
    }});
    ty += Math.ceil(pairs.length/2)*(chipH+24);
  }}
  const items = (SPEC.items || []).slice(0,4);
  items.forEach((item,i)=>{{
    const iy = ty + 18 + i*58;
    ctx.fillStyle=primary; roundRect(x+44,iy+8,18*p,18,9); ctx.fill();
    drawText(String(item), x+78, iy, w-122, 38, 1,
      '600 28px -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif', text);
  }});
  if (!pairs.length && !items.length && SPEC.body) {{
    drawText(SPEC.body, x+44, ty+16, w-88, 42, 4,
      '600 28px -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif', 'rgba(255,255,255,.86)');
  }}
  if (SPEC.source_name || SPEC.source_url) {{
    ctx.strokeStyle='rgba(255,255,255,.14)'; ctx.beginPath(); ctx.moveTo(x+44,y+h-86); ctx.lineTo(x+w-44,y+h-86); ctx.stroke();
    ctx.fillStyle='rgba(255,255,255,.62)'; ctx.font='500 25px -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif';
    ctx.fillText((SPEC.source_name || SPEC.source_url).slice(0,48), x+44, y+h-56);
  }}
}}
window.setProgress = (p) => draw(p);
draw(0);
</script>
</body>
</html>"""


def _legacy_visual_spec(prompt: str | None) -> VisualSpec | None:
    raw = (prompt or "").strip()
    if not raw.startswith("{"):
        return None
    try:
        data = json.loads(raw)
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    kind = str(data.get("kind") or data.get("component") or "").strip()
    template = str(data.get("template") or "").strip()
    template_map = {
        "compare_matrix": "compare_card",
        "comparison": "compare_card",
        "checklist": "process_card",
        "steps": "process_card",
        "process": "process_card",
        "takeaway": "takeaway_card",
        "data": "data_card",
    }
    component = kind if kind in {"transition_card", "process_card", "data_card", "compare_card", "takeaway_card"} else ""
    if not component:
        component = template_map.get(template, "")
    if not component:
        return None
    items = data.get("items") or data.get("steps") or data.get("rows") or data.get("callouts") or []
    metrics = data.get("metrics") or data.get("data") or {}
    if not isinstance(metrics, dict) and isinstance(data.get("columns"), list):
        metrics = {"columns": data.get("columns")}
    body = data.get("body") or data.get("summary") or ""
    if not body and isinstance(data.get("rows"), list):
        body = "；".join(" / ".join(str(cell) for cell in row) if isinstance(row, list) else str(row) for row in data["rows"][:3])
    return VisualSpec(
        component=component,  # type: ignore[arg-type]
        kicker=sanitize_public_text(data.get("kicker") or ("逻辑推进" if component == "process_card" else "信息补充")),
        title=sanitize_public_text(data.get("title") or "换个角度看"),
        subtitle=sanitize_public_text(data.get("subtitle") or ""),
        body=sanitize_public_text(body),
        metrics=metrics if isinstance(metrics, dict) else {},
        items=items if isinstance(items, list) else [],
    )


def _render_frames_with_playwright(html_path: Path, frame_dir: Path, *, width: int, height: int, duration: float, fps: int) -> bool:
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        return False
    frames = max(1, int(duration * fps))
    frame_dir.mkdir(parents=True, exist_ok=True)
    for old in frame_dir.glob("frame_*.png"):
        old.unlink(missing_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
        page.goto(html_path.resolve().as_uri(), wait_until="load")
        for idx in range(frames):
            progress = 1.0 if frames == 1 else idx / (frames - 1)
            page.evaluate("p => window.setProgress(p)", progress)
            page.wait_for_timeout(20)
            page.screenshot(path=str(frame_dir / f"frame_{idx:04d}.png"))
        browser.close()
    return True


def _frames_to_video(frame_dir: Path, out_path: str, *, fps: int) -> bool:
    cmd = [
        "ffmpeg", "-y",
        "-framerate", str(fps),
        "-i", str(frame_dir / "frame_%04d.png"),
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-r", str(fps),
        out_path,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    return proc.returncode == 0


def render(shot: Shot, out_path: str, state: PipiState) -> str:
    spec = parse_visual_spec(shot.visual_prompt) or _legacy_visual_spec(shot.visual_prompt)
    if not spec:
        raise RuntimeError("html_anim requires a pipi.v1 VisualSpec prompt")
    manifest_path = export_manifest_for_shot(state, shot)
    if manifest_path:
        state.add_decision(
            agent="visual.open_design",
            decision_type="manifest_exported",
            chosen={"shot_id": shot.shot_id, "manifest_path": str(manifest_path)},
            rationale="Optional open-design/HyperFrames handoff for structured local animation templates.",
            confidence=0.7,
        )
    sb = state.storyboard
    width, height = sb.resolution if sb else (1080, 1920)
    fps = sb.fps if sb else 30
    duration = max(shot.duration, 0.5)
    # Keep the first template backend light enough for iterative previews.
    fps = min(fps, int(state.config.get("expression", {}).get("html_anim_fps", 12)))

    out_p = Path(out_path)
    html_path = out_p.with_suffix(".html")
    frame_dir = out_p.parent / f"{out_p.stem}_html_frames"
    html_path.write_text(build_visual_spec_html(spec, width=width, height=height, brand=state.brand), encoding="utf-8")
    if not _render_frames_with_playwright(html_path, frame_dir, width=width, height=height, duration=duration, fps=fps):
        raise RuntimeError("html_anim playwright frame render unavailable")
    if not _frames_to_video(frame_dir, out_path, fps=fps):
        raise RuntimeError("html_anim ffmpeg encode failed")
    shot.asset_status = "ready_html_anim"
    return out_path
