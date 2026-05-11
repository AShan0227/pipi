"""Optional local ComfyUI client.

ComfyUI is a generated-visual supplement in Pipi. It must not be used as
evidence for factual claims; the director has to choose ``comfy_image``
explicitly for concept/cover/missing-material shots.
"""
from __future__ import annotations

import json
import random
import time
from pathlib import Path
from typing import Any

import httpx


class ComfyUIError(RuntimeError):
    pass


def workflow_with_placeholders(
    workflow: dict[str, Any],
    *,
    prompt: str,
    negative_prompt: str = "",
    width: int = 1024,
    height: int = 1024,
    seed: int | None = None,
) -> dict[str, Any]:
    """Fill a ComfyUI API workflow exported with simple Pipi placeholders."""
    replacements: dict[str, Any] = {
        "{{PROMPT}}": prompt,
        "{{NEGATIVE_PROMPT}}": negative_prompt,
        "{{WIDTH}}": int(width),
        "{{HEIGHT}}": int(height),
        "{{SEED}}": int(seed if seed is not None else random.randint(1, 2**31 - 1)),
        "{{CACHE_BUST}}": f"{int(time.time() * 1000)}_{random.randint(1000, 9999)}",
    }

    def walk(value: Any) -> Any:
        if isinstance(value, dict):
            return {key: walk(item) for key, item in value.items()}
        if isinstance(value, list):
            return [walk(item) for item in value]
        if isinstance(value, str):
            if value in replacements:
                return replacements[value]
            out = value
            for key, repl in replacements.items():
                out = out.replace(key, str(repl))
            return out
        return value

    return walk(workflow)


def load_workflow_template(path: str | Path) -> dict[str, Any]:
    workflow_path = Path(path).expanduser()
    if not workflow_path.exists():
        raise ComfyUIError(f"ComfyUI workflow not found: {workflow_path}")
    try:
        payload = json.loads(workflow_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ComfyUIError(f"ComfyUI workflow JSON invalid: {workflow_path}") from exc
    if not isinstance(payload, dict):
        raise ComfyUIError("ComfyUI workflow must be a JSON object")
    return payload


def first_image_ref_from_history(history: dict[str, Any]) -> dict[str, str] | None:
    """Return the first image reference from ComfyUI /history output."""
    roots = history.values() if "outputs" not in history else [history]
    for root in roots:
        if not isinstance(root, dict):
            continue
        outputs = root.get("outputs") or {}
        if not isinstance(outputs, dict):
            continue
        for node in outputs.values():
            if not isinstance(node, dict):
                continue
            images = node.get("images") or []
            if not isinstance(images, list):
                continue
            for image in images:
                if not isinstance(image, dict):
                    continue
                filename = str(image.get("filename") or "").strip()
                if not filename:
                    continue
                return {
                    "filename": filename,
                    "subfolder": str(image.get("subfolder") or ""),
                    "type": str(image.get("type") or "output"),
                }
    return None


class ComfyUIClient:
    def __init__(self, base_url: str = "http://127.0.0.1:8188", *, timeout: float = 60.0):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def is_available(self) -> bool:
        try:
            with httpx.Client(base_url=self.base_url, timeout=3, follow_redirects=True) as client:
                response = client.get("/system_stats")
                return response.status_code < 500
        except Exception:
            return False

    def queue_prompt(self, workflow: dict[str, Any]) -> str:
        try:
            with httpx.Client(base_url=self.base_url, timeout=self.timeout) as client:
                response = client.post("/prompt", json={"prompt": workflow})
                response.raise_for_status()
                data = response.json()
        except Exception as exc:
            raise ComfyUIError(f"ComfyUI prompt queue failed: {exc}") from exc

        prompt_id = str(data.get("prompt_id") or "").strip()
        if not prompt_id:
            raise ComfyUIError("ComfyUI did not return prompt_id")
        return prompt_id

    def wait_for_history(self, prompt_id: str, *, timeout_seconds: float = 180.0, poll_seconds: float = 1.0) -> dict[str, Any]:
        deadline = time.time() + timeout_seconds
        last_error: Exception | None = None
        while time.time() < deadline:
            try:
                with httpx.Client(base_url=self.base_url, timeout=self.timeout) as client:
                    response = client.get(f"/history/{prompt_id}")
                    response.raise_for_status()
                    data = response.json()
                if first_image_ref_from_history(data):
                    return data
            except Exception as exc:
                last_error = exc
            time.sleep(max(0.2, poll_seconds))
        raise ComfyUIError(f"ComfyUI timed out waiting for image: {last_error or prompt_id}")

    def download_image(self, image_ref: dict[str, str], out_path: str | Path) -> Path:
        out = Path(out_path)
        params = {
            "filename": image_ref.get("filename", ""),
            "subfolder": image_ref.get("subfolder", ""),
            "type": image_ref.get("type", "output"),
        }
        try:
            with httpx.Client(base_url=self.base_url, timeout=self.timeout) as client:
                response = client.get("/view", params=params)
                response.raise_for_status()
                content = response.content
        except Exception as exc:
            raise ComfyUIError(f"ComfyUI image download failed: {exc}") from exc
        if len(content) < 1000:
            raise ComfyUIError("ComfyUI image download returned too few bytes")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(content)
        return out

    def generate_image_from_workflow(
        self,
        workflow_template: dict[str, Any],
        *,
        prompt: str,
        out_path: str | Path,
        negative_prompt: str = "",
        width: int = 1024,
        height: int = 1024,
        seed: int | None = None,
        timeout_seconds: float = 180.0,
    ) -> Path:
        workflow = workflow_with_placeholders(
            workflow_template,
            prompt=prompt,
            negative_prompt=negative_prompt,
            width=width,
            height=height,
            seed=seed,
        )
        prompt_id = self.queue_prompt(workflow)
        history = self.wait_for_history(prompt_id, timeout_seconds=timeout_seconds)
        image_ref = first_image_ref_from_history(history)
        if not image_ref:
            raise ComfyUIError("ComfyUI completed without image output")
        return self.download_image(image_ref, out_path)
