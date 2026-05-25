"""Dreamina/Jimeng video generation through the local dreamina CLI."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Iterable

import httpx


SUCCESS_STATUSES = {"success", "succeeded", "done", "completed"}
QUERYING_STATUSES = {"querying", "running", "pending", "processing", "submitted"}
FAILURE_STATUSES = {"fail", "failed", "error", "cancelled", "canceled"}
VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".webm"}


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _cli_path() -> str:
    configured = os.getenv("DREAMINA_CLI_PATH", "dreamina")
    resolved = shutil.which(configured)
    if not resolved:
        raise RuntimeError(
            "Dreamina CLI 未安装或不在 PATH；先执行: curl -s https://jimeng.jianying.com/cli | bash"
        )
    return resolved


def _aspect_ratio(aspect: str | None) -> str:
    if not aspect:
        return "9:16"
    if ":" in aspect:
        return aspect
    return {
        "portrait": "9:16",
        "vertical": "9:16",
        "landscape": "16:9",
        "horizontal": "16:9",
        "square": "1:1",
    }.get(aspect, "9:16")


def _duration_seconds(raw: Any) -> int:
    try:
        duration = int(round(float(raw)))
    except (TypeError, ValueError):
        duration = 5
    return max(4, min(duration, 15))


def _iter_json_values(text: str) -> Iterable[Any]:
    decoder = json.JSONDecoder()
    for index, char in enumerate(text):
        if char not in "{[":
            continue
        try:
            value, _ = decoder.raw_decode(text[index:])
        except json.JSONDecodeError:
            continue
        yield value


def _first_nested_value(data: Any, keys: tuple[str, ...]) -> Any:
    if isinstance(data, dict):
        for key in keys:
            value = data.get(key)
            if value not in (None, ""):
                return value
        for value in data.values():
            nested = _first_nested_value(value, keys)
            if nested not in (None, ""):
                return nested
    elif isinstance(data, list):
        for item in data:
            nested = _first_nested_value(item, keys)
            if nested not in (None, ""):
                return nested
    return None


def _extract_from_json(text: str, keys: tuple[str, ...]) -> Any:
    for value in _iter_json_values(text):
        found = _first_nested_value(value, keys)
        if found not in (None, ""):
            return found
    return None


def _extract_submit_id(text: str) -> str:
    found = _extract_from_json(text, ("submit_id", "submitId", "submitID"))
    if found:
        return str(found)

    match = re.search(r"\bsubmit_id\s*[:=]\s*['\"]?([A-Za-z0-9._:-]+)", text)
    if match:
        return match.group(1)

    raise RuntimeError(f"Dreamina CLI submit 成功但未找到 submit_id: {text}")


def _extract_status(text: str) -> str:
    found = _extract_from_json(text, ("gen_status", "status", "task_status", "taskStatus"))
    if found:
        return str(found).strip().lower()

    match = re.search(r"\b(?:gen_status|status|task_status)\s*[:=]\s*['\"]?([A-Za-z0-9_-]+)", text)
    if match:
        return match.group(1).strip().lower()
    return ""


def _extract_fail_reason(text: str) -> str:
    found = _extract_from_json(text, ("fail_reason", "failReason", "error_msg", "message"))
    return str(found) if found else text


def _looks_like_video_url(value: Any) -> bool:
    if not isinstance(value, str) or not value.startswith(("http://", "https://")):
        return False
    lower = value.lower()
    return any(ext in lower for ext in VIDEO_EXTS) or "video" in lower


def _extract_video_url(text: str) -> str | None:
    found = _extract_from_json(
        text,
        ("video_url", "videoUrl", "download_url", "downloadUrl", "file_url", "fileUrl", "url"),
    )
    if _looks_like_video_url(found):
        return str(found)

    match = re.search(r"https?://[^\s'\"<>]+", text)
    if match and _looks_like_video_url(match.group(0)):
        return match.group(0)
    return None


def _run(args: list[str], *, timeout: float) -> str:
    proc = subprocess.run(
        args,
        text=True,
        capture_output=True,
        timeout=timeout,
        check=False,
    )
    output = "\n".join(part for part in (proc.stdout, proc.stderr) if part).strip()
    if proc.returncode != 0:
        if "未检测到有效登录态" in output or "login" in output.lower():
            raise RuntimeError("Dreamina CLI 未登录；请先执行 dreamina login")
        raise RuntimeError(f"Dreamina CLI 调用失败 rc={proc.returncode}: {output}")
    return output


def _latest_downloaded_video(download_dir: Path) -> Path | None:
    candidates = [
        path
        for path in download_dir.rglob("*")
        if path.is_file() and path.suffix.lower() in VIDEO_EXTS and path.stat().st_size > 0
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda path: path.stat().st_mtime)


def _copy_video(source: Path, out_path: Path) -> str:
    if source.resolve() != out_path.resolve():
        shutil.copyfile(source, out_path)
    return str(out_path)


def _download_video(url: str, out_path: Path, timeout: float) -> str:
    with httpx.Client(timeout=timeout) as client:
        response = client.get(url)
        response.raise_for_status()
        out_path.write_bytes(response.content)
    return str(out_path)


def _submit_command(cli: str, prompt: str, kwargs: dict) -> list[str]:
    model_version = (
        kwargs.get("dreamina_model_version")
        or kwargs.get("model_version")
        or os.getenv("DREAMINA_MODEL_VERSION")
        or "seedance2.0fast"
    )
    resolution = (
        kwargs.get("dreamina_video_resolution")
        or os.getenv("DREAMINA_VIDEO_RESOLUTION")
        or "720p"
    )
    submit_poll = _env_int("DREAMINA_SUBMIT_POLL_SECONDS", 0)

    command = [
        cli,
        "text2video",
        f"--prompt={prompt}",
        f"--duration={_duration_seconds(kwargs.get('duration', 5))}",
        f"--ratio={_aspect_ratio(str(kwargs.get('aspect') or ''))}",
        f"--model_version={model_version}",
        f"--video_resolution={resolution}",
        f"--poll={submit_poll}",
    ]

    session = kwargs.get("dreamina_session") or os.getenv("DREAMINA_SESSION_ID")
    if session not in (None, ""):
        command.append(f"--session={session}")
    return command


def generate(prompt: str, kwargs: dict) -> str:
    """Generate a video through Dreamina CLI and write it to kwargs["out_path"]."""
    out_path = Path(kwargs["out_path"])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    download_dir = out_path.parent / f".dreamina_{out_path.stem}"
    download_dir.mkdir(parents=True, exist_ok=True)

    cli = _cli_path()
    timeout_seconds = _env_float("DREAMINA_TIMEOUT_SECONDS", 900.0)
    poll_interval = _env_float("DREAMINA_POLL_INTERVAL_SECONDS", 5.0)
    command_timeout = _env_float("DREAMINA_COMMAND_TIMEOUT_SECONDS", 120.0)

    submit_output = _run(_submit_command(cli, prompt, kwargs), timeout=command_timeout)
    submit_status = _extract_status(submit_output)
    if submit_status in FAILURE_STATUSES:
        raise RuntimeError(f"Dreamina 任务提交失败: {_extract_fail_reason(submit_output)}")
    submit_id = _extract_submit_id(submit_output)

    deadline = time.monotonic() + timeout_seconds
    last_output = submit_output
    while time.monotonic() < deadline:
        query_output = _run(
            [
                cli,
                "query_result",
                f"--submit_id={submit_id}",
                f"--download_dir={download_dir}",
            ],
            timeout=command_timeout,
        )
        last_output = query_output

        downloaded = _latest_downloaded_video(download_dir)
        if downloaded:
            return _copy_video(downloaded, out_path)

        status = _extract_status(query_output)
        if status in FAILURE_STATUSES:
            raise RuntimeError(f"Dreamina 任务失败: {_extract_fail_reason(query_output)}")

        video_url = _extract_video_url(query_output)
        if video_url and status in SUCCESS_STATUSES:
            return _download_video(video_url, out_path, command_timeout)

        if status and status not in QUERYING_STATUSES | SUCCESS_STATUSES:
            raise RuntimeError(f"Dreamina 返回未知状态 {status}: {query_output}")

        time.sleep(poll_interval)

    raise TimeoutError(f"Dreamina 超时: submit_id={submit_id} last_output={last_output}")
