"""Isolated OpenCLIP embedding worker.

Heavy ML libraries can crash the host process on macOS when multiple OpenMP
runtimes are loaded. The main pipeline calls this module in a subprocess when
CLIP embeddings are enabled, so a backend/library problem returns an empty
embedding instead of taking down the whole video run.
"""
from __future__ import annotations

import json
import sys

from core.visual_semantics import open_clip_image_embedding, open_clip_text_embedding


def main() -> int:
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except json.JSONDecodeError:
        print(json.dumps({"embedding": []}))
        return 0

    kind = str(payload.get("kind") or "")
    model_name = str(payload.get("model_name") or "ViT-B-32")
    pretrained = str(payload.get("pretrained") or "laion2b_s34b_b79k")
    device = str(payload.get("device") or "cpu")
    if kind == "image":
        embedding = open_clip_image_embedding(
            str(payload.get("image_path") or ""),
            model_name=model_name,
            pretrained=pretrained,
            device=device,
            backend="inprocess",
        )
    elif kind == "text":
        embedding = open_clip_text_embedding(
            str(payload.get("text") or ""),
            model_name=model_name,
            pretrained=pretrained,
            device=device,
            backend="inprocess",
        )
    else:
        embedding = []
    print(json.dumps({"embedding": embedding}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
