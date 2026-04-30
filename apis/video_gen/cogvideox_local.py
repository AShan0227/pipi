"""CogVideoX 本地推理 - Apple Silicon MPS

模型：THUDM/CogVideoX-2b（小模型，6 秒 480x720 视频）
要求：Mac M-series + 16GB+ RAM (推荐 32GB+)
首次加载会下载 ~10GB 模型权重（HF cache）

环境变量：
- COGVIDEOX_MODEL_ID: HF 模型 id，默认 THUDM/CogVideoX-2b
- COGVIDEOX_DEVICE: cuda/mps/cpu，默认自动选 mps
- COGVIDEOX_DTYPE: float32/float16/bfloat16，默认 float16
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from threading import Lock

_pipe = None
_pipe_lock = Lock()


def _get_pipe():
    """单例加载 CogVideoX pipeline（节省内存）"""
    global _pipe
    if _pipe is not None:
        return _pipe
    with _pipe_lock:
        if _pipe is not None:
            return _pipe
        try:
            import torch
            from diffusers import CogVideoXPipeline
        except ImportError as e:
            raise RuntimeError(f"CogVideoX 需要 torch+diffusers: {e}")

        model_id = os.getenv("COGVIDEOX_MODEL_ID", "THUDM/CogVideoX-2b")
        device = os.getenv("COGVIDEOX_DEVICE", "")
        if not device:
            if torch.backends.mps.is_available():
                device = "mps"
            elif torch.cuda.is_available():
                device = "cuda"
            else:
                device = "cpu"

        dtype_str = os.getenv("COGVIDEOX_DTYPE", "float16")
        dtype = {
            "float32": torch.float32,
            "float16": torch.float16,
            "bfloat16": torch.bfloat16,
        }.get(dtype_str, torch.float16)

        pipe = CogVideoXPipeline.from_pretrained(model_id, torch_dtype=dtype)
        pipe = pipe.to(device)
        # 内存优化（Mac 上很关键）
        try:
            pipe.enable_model_cpu_offload()
        except Exception:
            pass
        try:
            pipe.vae.enable_slicing()
            pipe.vae.enable_tiling()
        except Exception:
            pass
        _pipe = pipe
        return pipe


def generate(prompt: str, kwargs: dict) -> str:
    """生成视频。kwargs 与 quota_pool 约定:
    out_path: 输出 mp4 路径
    duration: 秒（CogVideoX 固定 6s 左右，会被截断或 stretch）
    aspect: portrait | landscape
    """
    out_path = kwargs["out_path"]
    duration = kwargs.get("duration", 6.0)
    aspect = kwargs.get("aspect", "portrait")
    # CogVideoX-2b 默认 480x720（横屏）；竖屏需后处理
    num_frames = max(8, min(48, int(duration * 8)))   # 8 fps base

    try:
        import torch
        from diffusers.utils import export_to_video
        pipe = _get_pipe()

        with torch.inference_mode():
            video = pipe(
                prompt=prompt,
                num_videos_per_prompt=1,
                num_inference_steps=20,
                num_frames=num_frames,
                guidance_scale=6.0,
                generator=torch.Generator(device="cpu").manual_seed(42),
            ).frames[0]

        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        # 写到临时 mp4，然后 ffmpeg 转码 + reframe
        tmp_mp4 = out_path + ".raw.mp4"
        export_to_video(video, tmp_mp4, fps=8)

        width, height = (1080, 1920) if aspect == "portrait" else (1920, 1080)
        cmd = [
            "ffmpeg", "-y",
            "-i", tmp_mp4,
            "-vf",
            f"scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},setsar=1",
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-r", "30",
            out_path,
        ]
        subprocess.run(cmd, capture_output=True, check=True, timeout=120)
        os.remove(tmp_mp4)
        return out_path
    except Exception as e:
        raise RuntimeError(f"CogVideoX 生成失败: {e}")
