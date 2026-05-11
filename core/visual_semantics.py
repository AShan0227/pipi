"""Optional local visual semantics helpers.

The pipeline should work without heavyweight ML packages. When open_clip_torch
and torch are installed, these helpers add local CLIP-style image/text vectors;
otherwise callers receive an empty result and keep using lightweight features.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from PIL import Image


_MODEL_CACHE: dict[tuple[str, str, str], tuple[Any, Any, Any, Any]] = {}
_TEXT_CACHE: dict[tuple[str, str, str, str, str], list[float]] = {}
_IMAGE_CACHE: dict[tuple[str, str, str, str, str], list[float]] = {}


def _normalise(values: Any) -> list[float]:
    try:
        raw = values.detach().cpu().float().numpy().reshape(-1).tolist()
    except Exception:
        try:
            raw = list(values)
        except Exception:
            return []
    norm = sum(float(v) * float(v) for v in raw) ** 0.5
    if norm <= 0:
        return []
    return [round(float(v) / norm, 6) for v in raw]


def cosine(a: list[float] | None, b: list[float] | None) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    return max(-1.0, min(1.0, sum(float(x) * float(y) for x, y in zip(a, b, strict=True))))


def _load_open_clip(model_name: str, pretrained: str, device: str):
    key = (model_name, pretrained, device)
    if key in _MODEL_CACHE:
        return _MODEL_CACHE[key]
    try:
        import open_clip  # type: ignore
        import torch  # type: ignore
    except Exception:
        return None
    try:
        model, _, preprocess = open_clip.create_model_and_transforms(
            model_name,
            pretrained=pretrained,
            device=device,
        )
        tokenizer = open_clip.get_tokenizer(model_name)
        model.eval()
        payload = (model, preprocess, tokenizer, torch)
        _MODEL_CACHE[key] = payload
        return payload
    except Exception:
        return None


def _run_open_clip_worker(payload: dict[str, Any], *, timeout: int = 120) -> list[float]:
    cmd = [sys.executable, "-m", "core.visual_semantics_worker"]
    env = os.environ.copy()
    env.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
    try:
        proc = subprocess.run(
            cmd,
            input=json.dumps(payload, ensure_ascii=False),
            capture_output=True,
            text=True,
            timeout=max(5, int(timeout)),
            env=env,
            cwd=str(Path(__file__).resolve().parents[1]),
        )
    except Exception:
        return []
    if proc.returncode != 0:
        return []
    try:
        data = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError:
        return []
    embedding = data.get("embedding")
    if not isinstance(embedding, list):
        return []
    return [float(v) for v in embedding if isinstance(v, int | float)]


def open_clip_image_embedding(
    image_path: str | Path,
    *,
    model_name: str = "ViT-B-32",
    pretrained: str = "laion2b_s34b_b79k",
    device: str = "cpu",
    backend: str = "inprocess",
    timeout_seconds: int = 120,
) -> list[float]:
    path = Path(image_path)
    if not path.exists():
        return []
    backend = (backend or "inprocess").lower()
    cache_key = (str(path), model_name, pretrained, device, backend)
    if cache_key in _IMAGE_CACHE:
        return _IMAGE_CACHE[cache_key]
    if backend == "subprocess":
        embedding = _run_open_clip_worker(
            {
                "kind": "image",
                "image_path": str(path),
                "model_name": model_name,
                "pretrained": pretrained,
                "device": device,
            },
            timeout=timeout_seconds,
        )
        if embedding:
            _IMAGE_CACHE[cache_key] = embedding
        return embedding
    loaded = _load_open_clip(model_name, pretrained, device)
    if loaded is None:
        return []
    model, preprocess, _tokenizer, torch = loaded
    try:
        image = preprocess(Image.open(path).convert("RGB")).unsqueeze(0).to(device)
        with torch.no_grad():
            vector = model.encode_image(image)
        embedding = _normalise(vector)
    except Exception:
        embedding = []
    if embedding:
        _IMAGE_CACHE[cache_key] = embedding
    return embedding


def open_clip_text_embedding(
    text: str,
    *,
    model_name: str = "ViT-B-32",
    pretrained: str = "laion2b_s34b_b79k",
    device: str = "cpu",
    backend: str = "inprocess",
    timeout_seconds: int = 120,
) -> list[float]:
    text = str(text or "").strip()
    if not text:
        return []
    digest = hashlib.sha1(text.encode("utf-8")).hexdigest()
    backend = (backend or "inprocess").lower()
    cache_key = (digest, model_name, pretrained, device, backend)
    if cache_key in _TEXT_CACHE:
        return _TEXT_CACHE[cache_key]
    if backend == "subprocess":
        embedding = _run_open_clip_worker(
            {
                "kind": "text",
                "text": text,
                "model_name": model_name,
                "pretrained": pretrained,
                "device": device,
            },
            timeout=timeout_seconds,
        )
        if embedding:
            _TEXT_CACHE[cache_key] = embedding
        return embedding
    loaded = _load_open_clip(model_name, pretrained, device)
    if loaded is None:
        return []
    model, _preprocess, tokenizer, torch = loaded
    try:
        tokens = tokenizer([text]).to(device)
        with torch.no_grad():
            vector = model.encode_text(tokens)
        embedding = _normalise(vector)
    except Exception:
        embedding = []
    if embedding:
        _TEXT_CACHE[cache_key] = embedding
    return embedding
