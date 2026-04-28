"""Vision Critic - 真正"看"成片，不是看 JSON

策略：
1. 从渲染好的成片每个 shot 抽 1 个关键帧
2. 计算相邻 shot 的视觉相似度（颜色直方图 + perceptual hash）
3. 找视觉断裂点（突然色调/内容大变）
4. 可选：用 Claude vision 看图给具体改进建议（需要 ANTHROPIC_API_KEY）
5. 把"断裂段"标记给 editor 重做（用同 scene_anchor 重新 render）
"""
from __future__ import annotations

import base64
import hashlib
import os
import subprocess
from pathlib import Path

from PIL import Image

from core.state import PipiState


def _extract_keyframe(video_path: str, frame_path: Path) -> bool:
    """从视频中间抽一帧"""
    frame_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y",
        "-ss", "00:00:01", "-i", video_path,
        "-vframes", "1", "-q:v", "5",
        str(frame_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    return proc.returncode == 0 and frame_path.exists()


def _color_histogram(image_path: Path) -> list:
    """图像 RGB 颜色直方图（标准化）"""
    img = Image.open(image_path).convert("RGB").resize((128, 128))
    pixels = list(img.getdata())
    bins_per = 8
    total_bins = bins_per ** 3
    hist = [0] * total_bins
    for r, g, b in pixels:
        bin_r = min(r * bins_per // 256, bins_per - 1)
        bin_g = min(g * bins_per // 256, bins_per - 1)
        bin_b = min(b * bins_per // 256, bins_per - 1)
        hist[bin_r * bins_per * bins_per + bin_g * bins_per + bin_b] += 1
    total = sum(hist) or 1
    return [c / total for c in hist]


def _hist_distance(a: list, b: list) -> float:
    """Bhattacharyya distance - 0 = 完全一样, 1 = 完全不同"""
    import math
    if len(a) != len(b):
        return 1.0
    bc = sum(math.sqrt(x * y) for x, y in zip(a, b))
    return max(0, 1 - bc)


def _phash(image_path: Path) -> str:
    """简易 dhash - 快速近似度"""
    img = Image.open(image_path).convert("L").resize((9, 8))
    pixels = list(img.getdata())
    bits = []
    for row in range(8):
        for col in range(8):
            left = pixels[row * 9 + col]
            right = pixels[row * 9 + col + 1]
            bits.append(1 if left > right else 0)
    return "".join(str(b) for b in bits)


def _hamming(a: str, b: str) -> int:
    if len(a) != len(b):
        return 64
    return sum(c1 != c2 for c1, c2 in zip(a, b))


def _claude_vision_critique(frames: list[Path], state: PipiState) -> dict | None:
    """用 Claude vision 看一组关键帧 - 需要 ANTHROPIC_API_KEY"""
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        return None
    try:
        from anthropic import Anthropic
        client = Anthropic(api_key=api_key)
    except Exception:
        return None

    # 限 8 张图（API 限制）
    sample = frames[:8]
    content = []
    for i, fp in enumerate(sample):
        if not fp.exists():
            continue
        b64 = base64.b64encode(fp.read_bytes()).decode()
        content.append({"type": "image", "source": {
            "type": "base64", "media_type": "image/jpeg", "data": b64,
        }})
        content.append({"type": "text", "text": f"Frame {i+1}"})

    content.append({"type": "text", "text": (
        "你是抖音视频质检官。这是一条 AI 资讯视频的 8 个关键帧（按时间顺序）。\n"
        "判断：\n"
        "1. 视觉连贯性 - 帧之间是否有视觉风格断裂？\n"
        "2. 内容相关性 - 画面是否在讲 AI（如有不相关图，标记 frame N）\n"
        "3. 美感 - 哪些帧画面糊/尴尬/低质？\n\n"
        "输出 JSON: {\"coherence_score\": 0-10, \"issues\": [{\"frame\": N, \"problem\": \"...\"}], "
        "\"to_regenerate\": [N, N], \"overall_critique\": \"...\"}"
    )})

    try:
        resp = client.messages.create(
            model=os.getenv("PIPI_VISION_MODEL", "claude-sonnet-4-6"),
            max_tokens=2048,
            messages=[{"role": "user", "content": content}],
        )
        text = "".join(b.text for b in resp.content if hasattr(b, "text"))
        import json
        # 容错解析
        text = text.strip()
        if text.startswith("```"):
            text = text.split("```", 2)[1]
            if text.startswith("json"):
                text = text[4:].strip()
            text = text.rsplit("```", 1)[0].strip()
        return json.loads(text)
    except Exception as e:
        return {"error": str(e)}


def run(state: PipiState) -> PipiState:
    """vision critic 主入口 - 在 editor 之后跑"""
    if not state.storyboard or not state.render_output:
        return state

    out_dir = Path(state.config.get("data_dir", "./data")) / "runs" / state.run_id / "vision_critic"
    out_dir.mkdir(parents=True, exist_ok=True)

    shots = state.storyboard.shots
    keyframes: list[Path] = []
    for sh in shots:
        if not sh.asset_path or not Path(sh.asset_path).exists():
            keyframes.append(out_dir / "missing.jpg")
            continue
        kf = out_dir / f"shot_{sh.shot_id}.jpg"
        if _extract_keyframe(sh.asset_path, kf):
            keyframes.append(kf)
        else:
            keyframes.append(out_dir / "missing.jpg")

    # 1) 视觉连贯性 - 只评"应当连贯"的镜头之间的断裂
    # screenshot/clip_search/animation/broll 是有意打断画面的"插入式"，本来就该不一样
    # 只在 image_motion / ai_gen / freeze_frame / reaction 之间检查同 scene 锚点的连贯性
    INSERT_ENGINES = {"screenshot", "clip_search", "animation", "broll"}

    breaks: list[dict] = []
    intentional_breaks = 0  # 插入式的断裂（不算）
    last_unintended_kf = None
    last_unintended_anchor = None
    for i, kf in enumerate(keyframes):
        if not kf.exists() or i >= len(shots):
            continue
        sh = shots[i]
        engine = sh.visual_engine
        anchor = getattr(sh, "scene_anchor_id", None)

        if engine in INSERT_ENGINES:
            intentional_breaks += 1
            # 不重置 last_unintended，让我们能跨过插入比较前后镜头
            continue

        try:
            hist = _color_histogram(kf)
            ph = _phash(kf)
        except Exception:
            continue

        # 比较：本次 vs 上次"非插入"镜头
        if last_unintended_kf is not None:
            try:
                prev_hist = _color_histogram(last_unintended_kf)
                prev_hash = _phash(last_unintended_kf)
                d_color = _hist_distance(prev_hist, hist)
                d_hash = _hamming(prev_hash, ph) / 64.0
                # 同 anchor 下色调跳变 = 断裂；不同 anchor 的过场允许更大跳变
                same_anchor = anchor and anchor == last_unintended_anchor
                color_threshold = 0.55 if same_anchor else 0.85
                hash_threshold = 0.45 if same_anchor else 0.70
                if d_color > color_threshold or d_hash > hash_threshold:
                    breaks.append({
                        "shot_idx": i,
                        "shot_id": sh.shot_id,
                        "engine": engine,
                        "anchor": anchor,
                        "prev_anchor": last_unintended_anchor,
                        "color_distance": round(d_color, 3),
                        "hash_distance": round(d_hash, 3),
                        "same_anchor": same_anchor,
                    })
            except Exception:
                pass

        last_unintended_kf = kf
        last_unintended_anchor = anchor

    coherence_metric = max(0, 10 - len(breaks) * 1.5)

    # 2) 可选 Claude vision 评论
    vision_data = _claude_vision_critique([k for k in keyframes if k.exists()], state)

    state.add_decision(
        agent="vision_critic",
        decision_type="visual_coherence",
        chosen={
            "metric_score": coherence_metric,
            "breaks_count": len(breaks),
            "breaks": breaks[:10],
            "vision_critique": vision_data,
        },
    )

    return state
