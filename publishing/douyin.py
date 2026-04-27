"""抖音上传 - 包装 social-auto-upload

参考: https://github.com/dreammis/social-auto-upload (作者已暂停维护，可用 loongtrip 修复版)
依赖: 自行 git clone 到 ./vendors/social-auto-upload + 配置 douyin cookie
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

VENDOR_DIR = Path("./vendors/social-auto-upload")


def upload(
    video_path: str,
    title: str,
    description: str = "",
    hashtags: list[str] | None = None,
    cover_text: list[str] | None = None,
    cover_image: str | None = None,
    schedule_at: str | None = None,
) -> dict:
    """上传到抖音

    Returns: {ok: bool, video_id?: str, url?: str, error?: str}
    """
    if not VENDOR_DIR.exists():
        return {
            "ok": False,
            "error": f"social-auto-upload 未安装。git clone https://github.com/loongtrip/social-auto-upload {VENDOR_DIR}",
        }

    cookie_path = os.getenv("DOUYIN_COOKIE_FILE", "./data/cookies/douyin.json")
    if not Path(cookie_path).exists():
        return {
            "ok": False,
            "error": f"抖音 cookie 不存在: {cookie_path}。请按 social-auto-upload 文档登录获取",
        }

    full_title = title
    if hashtags:
        full_title = f"{title} {' '.join('#' + h.lstrip('#') for h in hashtags)}"

    cmd = [
        "python", str(VENDOR_DIR / "examples" / "upload_douyin.py"),
        "--video", video_path,
        "--title", full_title,
        "--cookie", cookie_path,
    ]
    if description:
        cmd.extend(["--desc", description])
    if cover_image:
        cmd.extend(["--cover", cover_image])
    if schedule_at:
        cmd.extend(["--schedule", schedule_at])

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        if proc.returncode != 0:
            return {"ok": False, "error": proc.stderr[:500] or proc.stdout[:500]}
        # 简单解析输出
        out = proc.stdout.strip()
        return {"ok": True, "video_id": None, "url": None, "stdout": out[-300:]}
    except Exception as e:
        return {"ok": False, "error": str(e)}
