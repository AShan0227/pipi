"""Seedance video generation via Volcengine Ark async tasks."""
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

import httpx


DEFAULT_BASE_URL = "https://ark.cn-beijing.volces.com"
DEFAULT_MODEL = "doubao-seedance-2-0-fast-260128"
TASKS_PATH = "/api/v3/contents/generations/tasks"
SUCCESS_STATUSES = {"succeeded", "success", "done", "completed"}
FAILURE_STATUSES = {"failed", "fail", "error", "cancelled", "canceled"}
TASK_ID_KEYS = ("id", "task_id", "taskId")
VIDEO_URL_KEYS = ("video_url", "output_url", "download_url", "file_url")


def _env_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def _env_optional_bool(name: str) -> bool | None:
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return None
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _api_key() -> str:
    key = (
        os.getenv("SEEDANCE_API_KEY")
        or os.getenv("ARK_API_KEY")
        or os.getenv("VOLCENGINE_ARK_API_KEY")
        or os.getenv("VOLCENGINE_API_KEY")
    )
    if not key:
        raise RuntimeError(
            "SEEDANCE_API_KEY/ARK_API_KEY 未配置；这里需要火山方舟 API Key，不是普通 VOLCENGINE_AK/SK"
        )
    return key


def _tasks_url() -> str:
    explicit = os.getenv("SEEDANCE_TASKS_URL")
    if explicit:
        return explicit.rstrip("/")
    base = os.getenv("SEEDANCE_BASE_URL", DEFAULT_BASE_URL).rstrip("/")
    return f"{base}{TASKS_PATH}"


def _query_url(task_id: str) -> str:
    template = os.getenv("SEEDANCE_QUERY_URL_TEMPLATE")
    if template:
        return template.format(task_id=task_id)
    return f"{_tasks_url()}/{task_id}"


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


def _duration_seconds(raw: Any, model: str) -> int:
    try:
        duration = int(round(float(raw)))
    except (TypeError, ValueError):
        duration = 5
    if "seedance-1-5" in model:
        return max(5, min(duration, 12))
    return max(5, min(duration, 15))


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


def _extract_task_id(data: Any) -> str:
    task_id = _first_nested_value(data, TASK_ID_KEYS)
    if not task_id:
        raise RuntimeError(f"Seedance response 无 task_id: {data}")
    return str(task_id)


def _extract_status(data: Any) -> str:
    status = _first_nested_value(data, ("status", "state", "task_status", "taskStatus"))
    return str(status or "").strip().lower()


def _looks_like_video_url(value: Any) -> bool:
    if not isinstance(value, str) or not value.startswith(("http://", "https://")):
        return False
    lower = value.lower()
    return any(token in lower for token in (".mp4", ".mov", ".m4v", ".m3u8", "video"))


def _extract_video_url(data: Any) -> str | None:
    url = _first_nested_value(data, VIDEO_URL_KEYS)
    if isinstance(url, str) and url.startswith(("http://", "https://")):
        return url

    generic_url = _first_nested_value(data, ("url",))
    if _looks_like_video_url(generic_url):
        return str(generic_url)
    return None


def _image_refs(kwargs: dict) -> list[str]:
    refs: list[str] = []
    for key in ("image_url", "ref_image_url", "reference_image_url"):
        value = kwargs.get(key)
        if value:
            refs.append(str(value))
    for value in kwargs.get("image_urls") or []:
        if value:
            refs.append(str(value))
    return refs


def _payload(prompt: str, kwargs: dict) -> dict[str, Any]:
    content: list[dict[str, Any]] = []
    for image_url in _image_refs(kwargs):
        content.append({"type": "image_url", "image_url": {"url": image_url}})
    content.append({"type": "text", "text": prompt})

    model = os.getenv("SEEDANCE_MODEL", DEFAULT_MODEL)
    payload: dict[str, Any] = {
        "model": model,
        "content": content,
        "duration": _duration_seconds(kwargs.get("duration", 5), model),
        "ratio": _aspect_ratio(str(kwargs.get("aspect") or "")),
        "resolution": os.getenv("SEEDANCE_RESOLUTION") or "720p",
        "watermark": _env_bool("SEEDANCE_WATERMARK", False),
    }

    generate_audio = _env_optional_bool("SEEDANCE_GENERATE_AUDIO")
    if generate_audio is None and "seedance-1-5" in model:
        generate_audio = False
    if generate_audio is not None:
        payload["generate_audio"] = generate_audio

    extra = kwargs.get("seedance_extra") or kwargs.get("provider_extra") or {}
    if isinstance(extra, dict):
        payload.update(extra)
    return payload


def generate(prompt: str, kwargs: dict) -> str:
    """Generate a video and write it to kwargs["out_path"].

    Supported kwargs: out_path, duration, aspect, resolution, image_url/image_urls,
    seedance_extra/provider_extra.
    """
    out_path = Path(kwargs["out_path"])
    out_path.parent.mkdir(parents=True, exist_ok=True)

    headers = {
        "Authorization": f"Bearer {_api_key()}",
        "Content-Type": "application/json",
    }
    tasks_url = _tasks_url()
    poll_interval = _env_float("SEEDANCE_POLL_INTERVAL_SECONDS", 5.0)
    timeout_seconds = _env_float("SEEDANCE_TIMEOUT_SECONDS", 900.0)
    deadline = time.monotonic() + timeout_seconds

    with httpx.Client(timeout=timeout_seconds) as client:
        create = client.post(tasks_url, json=_payload(prompt, kwargs), headers=headers)
        create.raise_for_status()
        task_id = _extract_task_id(create.json())

        last_response: Any = None
        while time.monotonic() < deadline:
            query = client.get(_query_url(task_id), headers=headers)
            query.raise_for_status()
            last_response = query.json()
            status = _extract_status(last_response)

            if status in SUCCESS_STATUSES:
                video_url = _extract_video_url(last_response)
                if not video_url:
                    raise RuntimeError(f"Seedance 任务成功但无 video_url: {last_response}")
                video = client.get(video_url)
                video.raise_for_status()
                out_path.write_bytes(video.content)
                return str(out_path)

            if status in FAILURE_STATUSES:
                raise RuntimeError(f"Seedance 任务失败: {last_response}")

            time.sleep(poll_interval)

    raise TimeoutError(f"Seedance 超时: task_id={task_id} last_response={last_response}")
