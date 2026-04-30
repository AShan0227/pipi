"""Image Motion - 用 AI 生成图 + Ken Burns 动效做"动态画面"

工作流：
1. Pollinations.ai 免费生图（无 API key 需求）
2. ffmpeg zoompan 滤镜做缓推/拉/平移（Ken Burns 效果）
3. 输出和其他 visual engine 完全一致的 mp4

这是"无 API key 也能有真画面"的核心兜底。
"""
from __future__ import annotations

import hashlib
import random
import subprocess
from pathlib import Path
from urllib.parse import quote

import httpx

from core.state import PipiState, Shot


# Ken Burns 6 种运动模式
KENBURNS_MODES = [
    # 缩放推进
    "zoompan=z='min(zoom+0.0015,1.3)':d=1:s={W}x{H}:fps={fps}",
    # 缩放拉远
    "zoompan=z='if(eq(on,0),1.3,max(zoom-0.0015,1.0))':d=1:s={W}x{H}:fps={fps}",
    # 左推
    "zoompan=z='1.2':x='if(gte(on,1),x-2,(iw-iw/zoom)/2+100)':y='(ih-ih/zoom)/2':d=1:s={W}x{H}:fps={fps}",
    # 右推
    "zoompan=z='1.2':x='if(gte(on,1),x+2,(iw-iw/zoom)/2-100)':y='(ih-ih/zoom)/2':d=1:s={W}x{H}:fps={fps}",
    # 上推
    "zoompan=z='1.2':y='if(gte(on,1),y-2,(ih-ih/zoom)/2+100)':x='(iw-iw/zoom)/2':d=1:s={W}x{H}:fps={fps}",
    # 缩放+漂移
    "zoompan=z='min(zoom+0.001,1.25)':x='(iw-iw/zoom)/2+sin(on/40)*30':y='(ih-ih/zoom)/2+cos(on/40)*20':d=1:s={W}x{H}:fps={fps}",
]


def _enrich_prompt_for_image(visual_prompt: str, segment_text: str = "") -> str:
    """把视觉描述转成生图 prompt - 加上 cinematic 等修饰词"""
    base = visual_prompt or segment_text[:120]
    # 翻译关键中文术语 → 英文（Pollinations 英文出图更稳）
    cn_to_en = {
        "未来": "futuristic",
        "AI": "AI artificial intelligence",
        "机器人": "robot",
        "数据": "data visualization",
        "屏幕": "computer screen",
        "代码": "code on screen",
        "办公室": "modern office",
        "实验室": "tech lab",
        "发布会": "tech conference stage",
        "翻车": "tech failure dramatic",
        "震惊": "shocking moment",
        "对比": "side by side comparison",
        "时间线": "timeline infographic",
        "产品": "tech product",
        "公司": "tech company building",
    }
    en = base
    for cn, e in cn_to_en.items():
        if cn in en:
            en = en.replace(cn, e)
    style = ", cinematic, 4k, dramatic lighting, professional photography, no text, no watermark"
    return en + style


def _download_image(prompt: str, out_path: Path, *, width: int = 1280, height: int = 1280, seed: int | None = None) -> bool:
    """从 Pollinations 下载图片"""
    encoded = quote(prompt)
    seed_param = f"&seed={seed}" if seed is not None else ""
    url = f"https://image.pollinations.ai/prompt/{encoded}?width={width}&height={height}&nologo=true&model=flux{seed_param}"
    try:
        with httpx.Client(timeout=120, follow_redirects=True) as client:
            r = client.get(url)
            r.raise_for_status()
            if len(r.content) < 5000:
                return False
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(r.content)
            return True
    except Exception:
        return False


def _ken_burns(image_path: Path, out_path: Path, *, duration: float, width: int, height: int, fps: int, mode_idx: int = -1) -> bool:
    """对静态图加 Ken Burns 动画"""
    if mode_idx < 0:
        mode_idx = random.randrange(len(KENBURNS_MODES))
    mode = KENBURNS_MODES[mode_idx].format(W=width, H=height, fps=fps)

    # 计算总帧数
    total_frames = int(duration * fps)
    # 替换 d=1 为实际帧数
    mode = mode.replace("d=1:", f"d={total_frames}:")

    cmd = [
        "ffmpeg", "-y",
        "-loop", "1", "-framerate", str(fps),
        "-i", str(image_path),
        "-vf", f"scale={int(width*1.3)}:{int(height*1.3)}:force_original_aspect_ratio=increase,crop={int(width*1.3)}:{int(height*1.3)},{mode}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-t", f"{duration:.2f}",
        "-r", str(fps),
        str(out_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return proc.returncode == 0


def render(shot: Shot, out_path: str, state: PipiState) -> str:
    """主入口
    场景锚点：如果 shot 有 scene_anchor_id，用 visual_treatment 的 scene prompt
    作为基础，加上 shot.visual_prompt 中的"变体后缀"（wide angle/close up 等），
    并用同一个 seed 让画面一致
    """
    sb = state.storyboard
    width, height = sb.resolution if sb else (1080, 1920)
    fps = sb.fps if sb else 30
    duration = max(shot.duration, 0.5)

    cache_dir = Path(state.config.get("cache_dir", "./data/cache")) / "images"
    cache_dir.mkdir(parents=True, exist_ok=True)

    # v2 场景锚点（2026-04-30）:
    # scene 提供"风格底色"（光线/调色/材质），shot 提供"具体主题"
    # final_prompt = shot_subject + scene_style_keywords
    # 同 scene 共享 seed → 不同 shot 不同主题但风格一致
    scene_id = getattr(shot, "scene_anchor_id", None)
    seed = None
    shot_subject = (shot.visual_prompt or shot.caption_overlay or "").strip()
    scene_style = ""

    if scene_id:
        treatment = state.brand.get("_visual_treatment") or {}
        for sc in treatment.get("scenes", []):
            if sc.get("id") == scene_id:
                # v2 字段：style_keywords（兼容老的 image_motion_prompt 字段）
                scene_style = sc.get("style_keywords", "") or sc.get("image_motion_prompt", "")
                seed = abs(hash(scene_id)) % 100000
                break

    # 合成最终 prompt
    if shot_subject and scene_style:
        image_prompt = f"{shot_subject}, {scene_style}"
    elif scene_style:
        image_prompt = scene_style
    else:
        image_prompt = shot_subject or "abstract AI tech illustration, cinematic"

    # 缓存键基于 (subject, style, seed) - 不同 shot 不同主题 = 不同图
    cache_key = hashlib.md5(f"{image_prompt}|seed={seed}".encode("utf-8")).hexdigest()[:16]
    image_path = cache_dir / f"{cache_key}.jpg"

    if not image_path.exists():
        enriched = _enrich_prompt_for_image(image_prompt)
        ok = _download_image(enriched, image_path, width=1280, height=1280, seed=seed)
        if not ok:
            ok = _download_image(enriched, image_path, width=1280, height=1280, seed=random.randint(1, 100000))
        if not ok or not image_path.exists():
            from expression.visual.code_video import render as cv
            return cv(shot, out_path, state)

    # Ken Burns - 根据 shot.shot_id 的 hash 选不同模式（同场景不同 shot 镜头不同）
    mode_idx = abs(hash(shot.shot_id)) % len(KENBURNS_MODES)
    ok = _ken_burns(image_path, Path(out_path), duration=duration,
                    width=width, height=height, fps=fps, mode_idx=mode_idx)
    if not ok:
        from expression.visual.code_video import render as cv
        return cv(shot, out_path, state)

    return out_path
