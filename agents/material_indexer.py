"""Material Indexer - SentrySearch-inspired local video clip indexing.

This is deliberately lightweight: it turns downloaded open videos into
time-bounded clip assets that later stages can search and route into shots.
The vector/model backend can be swapped in later; the state contract is already
clip-oriented.
"""
from __future__ import annotations

import json
import math
import re
import subprocess
from pathlib import Path
from typing import Any

from PIL import Image, ImageFilter, ImageStat

from core.action_unit_extractor import action_units_from_scenes, fixed_window_action_units
from core.material_memory import create_material_memory_store, record_from_material_asset
from core.state import MaterialAsset, PipiState
from core.visual_semantics import open_clip_image_embedding


_WORD_RE = re.compile(r"[a-zA-Z][a-zA-Z0-9_+-]{1,}|[\u4e00-\u9fff]{2,}|\d+(?:\.\d+)?")


def _tokens(text: str) -> list[str]:
    return [m.group(0).lower() for m in _WORD_RE.finditer(text or "")]


def _asset_index_text(asset: MaterialAsset) -> str:
    parts = [
        asset.title,
        asset.description,
        asset.purpose,
        asset.provider,
        asset.source_url,
        " ".join(str(v) for v in (asset.metadata or {}).values() if isinstance(v, (str, int, float))),
    ]
    return " ".join(str(p or "") for p in parts)


def _write_material_memory(state: PipiState) -> dict[str, Any]:
    """Persist current material pack into the long-term local material memory."""
    if not state.material_pack:
        return {"enabled": False, "records": 0, "reason": "no_material_pack"}
    cfg = dict(state.config or {})
    memory_cfg = dict(cfg.get("material_memory") or {})
    if memory_cfg.get("enabled", True) is False:
        return {"enabled": False, "records": 0, "reason": "disabled"}
    cfg["data_dir"] = cfg.get("data_dir", "./data")
    records = []
    for asset in state.material_pack.assets:
        if asset.status not in {"ready", "candidate"}:
            continue
        if not any([asset.title, asset.description, asset.purpose, asset.source_url, asset.local_path]):
            continue
        records.append(record_from_material_asset(asset))
    if not records:
        return {"enabled": True, "records": 0, "reason": "no_records"}
    store = create_material_memory_store(cfg)
    written = store.upsert(records)
    return {
        "enabled": True,
        "records": written,
        "backend": store.__class__.__name__,
    }


def _probe_video_duration(path: Path) -> float:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "json",
        str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
    if proc.returncode != 0:
        return 0.0
    try:
        payload = json.loads(proc.stdout or "{}")
        return max(0.0, float((payload.get("format") or {}).get("duration") or 0.0))
    except Exception:
        return 0.0


def _starts_for_duration(
    duration: float,
    *,
    clip_seconds: float,
    stride_seconds: float,
    max_clips: int,
    start_skip_seconds: float,
) -> list[float]:
    if duration <= 0:
        return []
    clip_seconds = max(1.0, clip_seconds)
    stride_seconds = max(1.0, stride_seconds)
    start = min(max(0.0, start_skip_seconds), max(0.0, duration - clip_seconds))
    last = max(0.0, duration - clip_seconds)
    starts: list[float] = []
    current = start
    while current <= last + 0.001 and len(starts) < max_clips:
        starts.append(round(current, 2))
        current += stride_seconds
    if not starts:
        starts.append(0.0)
    # Spread samples if the source is long and max_clips is small.
    if duration > clip_seconds * max_clips * 1.6 and len(starts) >= max_clips:
        return [
            round(min(last, start + (last - start) * i / max(1, max_clips - 1)), 2)
            for i in range(max_clips)
        ]
    return starts


def _detect_scene_ranges(
    video_path: Path,
    *,
    threshold: float = 27.0,
    min_scene_len_frames: int = 15,
) -> list[tuple[float, float]]:
    """Return PySceneDetect content-cut ranges, falling back silently on failure."""
    try:
        from scenedetect import SceneManager, open_video  # type: ignore
        from scenedetect.detectors import ContentDetector  # type: ignore
    except Exception:
        return []

    try:
        video = open_video(str(video_path))
        manager = SceneManager()
        manager.add_detector(
            ContentDetector(
                threshold=float(threshold),
                min_scene_len=max(1, int(min_scene_len_frames)),
            )
        )
        try:
            manager.detect_scenes(video=video, show_progress=False)
        except TypeError:
            manager.detect_scenes(video=video)
        scene_list = manager.get_scene_list()
    except Exception:
        return []

    ranges: list[tuple[float, float]] = []
    for start, end in scene_list:
        try:
            start_seconds = max(0.0, float(start.get_seconds()))
            end_seconds = max(0.0, float(end.get_seconds()))
        except Exception:
            continue
        if end_seconds > start_seconds:
            ranges.append((round(start_seconds, 2), round(end_seconds, 2)))
    return ranges


def _scene_clip_ranges(
    video_path: Path,
    scene_ranges: list[tuple[float, float]],
    duration: float,
    *,
    clip_seconds: float,
    max_clips: int,
    start_skip_seconds: float,
    scene_min_seconds: float,
    scene_max_seconds: float,
    detector: str = "pyscenedetect_content",
    motion_enabled: bool = False,
) -> list[tuple[float, float, dict[str, Any]]]:
    """Turn detected scenes into small, reusable clip ranges."""
    if duration <= 0 or max_clips <= 0:
        return []
    clip_seconds = max(1.0, float(clip_seconds))
    scene_min_seconds = max(0.4, float(scene_min_seconds))
    scene_max_seconds = max(scene_min_seconds, float(scene_max_seconds or clip_seconds))
    window_seconds = min(clip_seconds, scene_max_seconds)
    ranges: list[tuple[float, float, dict[str, Any]]] = []
    units = action_units_from_scenes(
        video_path,
        scene_ranges,
        duration=duration,
        max_units=max_clips,
        min_seconds=scene_min_seconds,
        max_seconds=window_seconds,
        start_skip_seconds=start_skip_seconds,
        detector=detector,
        split_long_scenes=True,
        motion_enabled=motion_enabled,
    )
    scene_bounds = [
        (
            round(max(0.0, min(duration, float(raw_start))), 2),
            round(max(0.0, min(duration, float(raw_end))), 2),
        )
        for raw_start, raw_end in scene_ranges
    ]
    for unit in units:
        start = round(float(unit.get("start_seconds") or 0.0), 2)
        clip_end = round(float(unit.get("end_seconds") or 0.0), 2)
        if clip_end <= start:
            continue
        scene_index = int(unit.get("source_scene_index") or 0)
        scene_start, scene_end = (
            scene_bounds[scene_index] if 0 <= scene_index < len(scene_bounds) else (start, clip_end)
        )
        ranges.append(
            (
                start,
                clip_end,
                {
                    "index_method": "pyscenedetect_scene_segments",
                    "scene_detector": detector,
                    "scene_cut_method": detector,
                    "source_scene_index": scene_index,
                    "scene_start_seconds": scene_start,
                    "scene_end_seconds": scene_end,
                    "scene_duration_seconds": round(scene_end - scene_start, 2),
                    "scene_clip_rank": len(ranges),
                    "action_units": [unit],
                    "action_unit_id": unit.get("unit_id"),
                    "complete_action": bool(unit.get("complete_action")),
                    "keep_whole_action": bool(unit.get("keep_whole_action")),
                    "action_unit_boundary_source": unit.get("boundary_source"),
                },
            )
        )
    return ranges


def _clip_ranges_for_video(
    video_path: Path,
    duration: float,
    *,
    clip_seconds: float,
    stride_seconds: float,
    max_clips: int,
    start_skip_seconds: float,
    scene_detect_enabled: bool,
    scene_detect_threshold: float,
    scene_min_len_frames: int,
    scene_min_seconds: float,
    scene_max_seconds: float,
    action_unit_motion_score_enabled: bool = False,
) -> list[tuple[float, float, dict[str, Any]]]:
    if scene_detect_enabled:
        scene_ranges = _detect_scene_ranges(
            video_path,
            threshold=scene_detect_threshold,
            min_scene_len_frames=scene_min_len_frames,
        )
        detected = _scene_clip_ranges(
            video_path,
            scene_ranges,
            duration,
            clip_seconds=clip_seconds,
            max_clips=max_clips,
            start_skip_seconds=start_skip_seconds,
            scene_min_seconds=scene_min_seconds,
            scene_max_seconds=scene_max_seconds,
            motion_enabled=action_unit_motion_score_enabled,
        )
        if detected:
            return detected
    starts = _starts_for_duration(
        duration,
        clip_seconds=clip_seconds,
        stride_seconds=stride_seconds,
        max_clips=max_clips,
        start_skip_seconds=start_skip_seconds,
    )
    units = fixed_window_action_units(
        starts=starts,
        duration=duration,
        clip_seconds=clip_seconds,
        max_units=max_clips,
        motion_enabled=action_unit_motion_score_enabled,
        video_path=video_path,
    )
    return [
        (
            float(unit.get("start_seconds") or 0.0),
            round(float(unit.get("end_seconds") or 0.0), 2),
            {
                "action_units": [unit],
                "action_unit_id": unit.get("unit_id"),
                "complete_action": bool(unit.get("complete_action")),
                "keep_whole_action": bool(unit.get("keep_whole_action")),
                "action_unit_boundary_source": unit.get("boundary_source"),
            },
        )
        for unit in units
    ]


def _clip_key(asset: MaterialAsset, start: float, end: float) -> str:
    return f"{asset.asset_id}:{start:.2f}:{end:.2f}"


def _safe_clip_name(key: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_.-]+", "_", key)[:160]


def _extract_clip_frame(video_path: Path, start: float, end: float, frames_dir: Path, key: str) -> Path | None:
    """Extract one representative frame for local visual indexing."""
    frames_dir.mkdir(parents=True, exist_ok=True)
    frame_path = frames_dir / f"{_safe_clip_name(key)}.jpg"
    if frame_path.exists() and frame_path.stat().st_size > 2000:
        return frame_path
    timestamp = max(0.0, min(end, start + max(0.2, (end - start) * 0.45)))
    cmd = [
        "ffmpeg", "-y",
        "-ss", f"{timestamp:.2f}",
        "-i", str(video_path),
        "-frames:v", "1",
        "-vf", "scale=360:-1",
        "-q:v", "3",
        str(frame_path),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    except Exception:
        return None
    if proc.returncode != 0 or not frame_path.exists() or frame_path.stat().st_size < 2000:
        return None
    return frame_path


def _extract_clip_frames(
    video_path: Path,
    start: float,
    end: float,
    frames_dir: Path,
    key: str,
    *,
    samples: int = 3,
) -> list[Path]:
    """Extract multiple representative frames so one bad frame does not define a clip."""
    samples = max(1, min(5, int(samples)))
    if samples == 1:
        frame = _extract_clip_frame(video_path, start, end, frames_dir, key)
        return [frame] if frame else []
    frames_dir.mkdir(parents=True, exist_ok=True)
    duration = max(0.2, end - start)
    offsets = [
        start + duration * (i + 1) / (samples + 1)
        for i in range(samples)
    ]
    paths: list[Path] = []
    for idx, timestamp in enumerate(offsets):
        frame_path = frames_dir / f"{_safe_clip_name(key)}_{idx + 1}.jpg"
        if frame_path.exists() and frame_path.stat().st_size > 2000:
            paths.append(frame_path)
            continue
        cmd = [
            "ffmpeg", "-y",
            "-ss", f"{max(0.0, min(end, timestamp)):.2f}",
            "-i", str(video_path),
            "-frames:v", "1",
            "-vf", "scale=360:-1",
            "-q:v", "3",
            str(frame_path),
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        except Exception:
            continue
        if proc.returncode == 0 and frame_path.exists() and frame_path.stat().st_size >= 2000:
            paths.append(frame_path)
    return paths


def _average_hash(image: Image.Image, size: int = 8) -> str:
    gray = image.convert("L").resize((size, size), Image.Resampling.BILINEAR)
    values = list(gray.getdata())
    avg = sum(values) / max(1, len(values))
    bits = ["1" if value >= avg else "0" for value in values]
    return f"{int(''.join(bits), 2):0{size * size // 4}x}"


def _hash_distance(left: str, right: str) -> int:
    try:
        return bin(int(left, 16) ^ int(right, 16)).count("1")
    except Exception:
        return 0


def _frame_visual_features(frame_path: Path | None) -> dict[str, Any]:
    if not frame_path or not frame_path.exists():
        return {}
    try:
        image = Image.open(frame_path).convert("RGB")
    except Exception:
        return {}

    small = image.resize((96, 96), Image.Resampling.BILINEAR)
    gray = small.convert("L")
    hsv = small.convert("HSV")
    edges = gray.filter(ImageFilter.FIND_EDGES)
    rgb_stat = ImageStat.Stat(small)
    gray_stat = ImageStat.Stat(gray)
    hsv_stat = ImageStat.Stat(hsv)
    edge_stat = ImageStat.Stat(edges)

    mean_rgb = [round(v / 255, 4) for v in rgb_stat.mean]
    brightness = float(gray_stat.mean[0] / 255)
    contrast = float(gray_stat.stddev[0] / 255)
    saturation = float(hsv_stat.mean[1] / 255)
    edge_density = float(edge_stat.mean[0] / 255)
    warm_score = float((rgb_stat.mean[0] - rgb_stat.mean[2]) / 255)

    terms: list[str] = []
    if brightness < 0.34:
        terms.append("dark_ui")
    elif brightness > 0.68:
        terms.append("light_ui")
    if saturation < 0.18:
        terms.append("document_like")
    elif saturation > 0.45:
        terms.append("colorful")
    if contrast > 0.22:
        terms.append("high_contrast")
    if edge_density > 0.12:
        terms.append("interface")
    if edge_density > 0.16 and saturation < 0.32:
        terms.append("screen_like")
    if edge_density > 0.18 and brightness > 0.55:
        terms.append("diagram_like")
    if warm_score > 0.08:
        terms.append("warm")
    elif warm_score < -0.08:
        terms.append("cool")

    vector = [
        round(brightness, 4),
        round(contrast, 4),
        round(saturation, 4),
        round(edge_density, 4),
        round(max(-1.0, min(1.0, warm_score)), 4),
        *mean_rgb,
    ]
    try:
        ahash = _average_hash(image)
    except Exception:
        ahash = ""

    return {
        "frame_path": str(frame_path),
        "frame_hash": ahash,
        "visual_terms": sorted(set(terms)),
        "visual_profile": {
            "brightness": round(brightness, 4),
            "contrast": round(contrast, 4),
            "saturation": round(saturation, 4),
            "edge_density": round(edge_density, 4),
            "warm_score": round(warm_score, 4),
            "mean_rgb": mean_rgb,
            "width": image.width,
            "height": image.height,
        },
        "visual_vector": vector,
        "visual_index_method": "local_frame_features_v1",
    }


def _mean_vector(vectors: list[list[float]]) -> list[float]:
    vectors = [vector for vector in vectors if vector]
    if not vectors:
        return []
    width = min(len(vector) for vector in vectors)
    if width <= 0:
        return []
    return [
        round(sum(float(vector[i]) for vector in vectors) / len(vectors), 6)
        for i in range(width)
    ]


def _clip_embedding_features(
    frame_paths: list[Path],
    *,
    enabled: bool,
    model_name: str,
    pretrained: str,
    device: str,
    backend: str = "subprocess",
    timeout_seconds: int = 120,
) -> dict[str, Any]:
    if not enabled or not frame_paths:
        return {}
    embeddings = [
        open_clip_image_embedding(
            path,
            model_name=model_name,
            pretrained=pretrained,
            device=device,
            backend=backend,
            timeout_seconds=timeout_seconds,
        )
        for path in frame_paths
    ]
    embedding = _mean_vector([vector for vector in embeddings if vector])
    if not embedding:
        return {}
    return {
        "clip_embedding": embedding,
        "clip_embedding_dim": len(embedding),
        "clip_embedding_model": model_name,
        "clip_embedding_pretrained": pretrained,
        "clip_embedding_device": device,
        "clip_embedding_backend": backend,
    }


def _clip_visual_features(
    frame_paths: list[Path],
    *,
    clip_embedding_enabled: bool = False,
    clip_model_name: str = "ViT-B-32",
    clip_pretrained: str = "laion2b_s34b_b79k",
    clip_device: str = "cpu",
    clip_embedding_backend: str = "subprocess",
    clip_embedding_timeout_seconds: int = 120,
) -> dict[str, Any]:
    features = [_frame_visual_features(frame_path) for frame_path in frame_paths]
    features = [feature for feature in features if feature]
    if not features:
        return {}
    first = features[0]
    hashes = [str(feature.get("frame_hash") or "") for feature in features if feature.get("frame_hash")]
    hash_distances = [
        _hash_distance(left, right)
        for left, right in zip(hashes, hashes[1:], strict=False)
    ]
    visual_terms = sorted({term for feature in features for term in feature.get("visual_terms", [])})
    vectors = [feature.get("visual_vector") or [] for feature in features]
    profiles = [feature.get("visual_profile") or {} for feature in features]
    combined = {
        "frame_path": first.get("frame_path"),
        "frame_paths": [feature.get("frame_path") for feature in features if feature.get("frame_path")],
        "frame_hashes": hashes,
        "visual_terms": visual_terms,
        "visual_profile": first.get("visual_profile") or {},
        "visual_profiles": profiles,
        "visual_vector": _mean_vector(vectors),
        "scene_motion_score": round(sum(hash_distances) / max(1, len(hash_distances)) / 64, 4),
        "visual_index_method": "local_multiframe_features_v1",
    }
    combined["clip_quality_score"] = _clip_quality_score(combined)
    combined["visual_diversity_key"] = _visual_diversity_key(combined)
    combined.update(
        _clip_embedding_features(
            frame_paths,
            enabled=clip_embedding_enabled,
            model_name=clip_model_name,
            pretrained=clip_pretrained,
            device=clip_device,
            backend=clip_embedding_backend,
            timeout_seconds=clip_embedding_timeout_seconds,
        )
    )
    return combined


def _clip_quality_score(features: dict[str, Any]) -> float:
    """Estimate whether a clip is visually usable as main-line b-roll."""
    profiles = features.get("visual_profiles") or []
    if not profiles and features.get("visual_profile"):
        profiles = [features.get("visual_profile")]
    if not profiles:
        return 0.35
    try:
        brightness = sum(float(p.get("brightness") or 0.0) for p in profiles) / len(profiles)
        contrast = sum(float(p.get("contrast") or 0.0) for p in profiles) / len(profiles)
        edge_density = sum(float(p.get("edge_density") or 0.0) for p in profiles) / len(profiles)
        saturation = sum(float(p.get("saturation") or 0.0) for p in profiles) / len(profiles)
        motion = float(features.get("scene_motion_score") or 0.0)
    except Exception:
        return 0.35
    exposure = 1.0 - min(1.0, abs(brightness - 0.52) / 0.52)
    detail = min(1.0, edge_density / 0.18)
    contrast_score = min(1.0, contrast / 0.24)
    motion_score = min(1.0, motion / 0.22)
    saturation_score = 1.0 - max(0.0, saturation - 0.72) / 0.28
    score = (
        0.25 * exposure
        + 0.25 * detail
        + 0.22 * contrast_score
        + 0.18 * motion_score
        + 0.10 * max(0.0, min(1.0, saturation_score))
    )
    return round(max(0.0, min(1.0, score)), 4)


def _visual_diversity_key(features: dict[str, Any]) -> str:
    terms = [str(term) for term in features.get("visual_terms") or []][:4]
    hashes = [str(value) for value in features.get("frame_hashes") or [] if value]
    hash_prefix = hashes[0][:8] if hashes else ""
    return "|".join([",".join(terms), hash_prefix]).strip("|") or "unknown"


def _write_vector_index(clips: list[MaterialAsset], materials_dir: Path) -> Path:
    rows = []
    for clip in clips:
        metadata = clip.metadata or {}
        rows.append(
            {
                "asset_id": clip.asset_id,
                "clip_key": metadata.get("clip_key"),
                "local_path": clip.local_path,
                "source_url": clip.source_url,
                "start_seconds": metadata.get("start_seconds"),
                "end_seconds": metadata.get("end_seconds"),
                "frame_path": metadata.get("frame_path"),
                "visual_terms": metadata.get("visual_terms", []),
                "visual_vector": metadata.get("visual_vector", []),
                "clip_quality_score": metadata.get("clip_quality_score"),
                "visual_diversity_key": metadata.get("visual_diversity_key"),
                "index_method": metadata.get("index_method"),
                "action_unit_id": metadata.get("action_unit_id"),
                "complete_action": metadata.get("complete_action"),
                "action_unit_boundary_source": metadata.get("action_unit_boundary_source"),
                "source_scene_key": metadata.get("source_scene_key"),
                "source_scene_index": metadata.get("source_scene_index"),
                "scene_detector": metadata.get("scene_detector"),
                "scene_start_seconds": metadata.get("scene_start_seconds"),
                "scene_end_seconds": metadata.get("scene_end_seconds"),
                "scene_duration_seconds": metadata.get("scene_duration_seconds"),
                "clip_embedding_dim": metadata.get("clip_embedding_dim"),
                "clip_embedding_model": metadata.get("clip_embedding_model"),
                "index_text": metadata.get("index_text", ""),
            }
        )
    path = materials_dir / "clip_vector_index.json"
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _try_write_chroma_index(
    clips: list[MaterialAsset],
    persist_dir: Path,
    collection_name: str,
    *,
    run_id: str,
) -> bool:
    try:
        import chromadb  # type: ignore
    except Exception:
        return False
    try:
        persist_dir.mkdir(parents=True, exist_ok=True)
        client = chromadb.PersistentClient(path=str(persist_dir))
        collection = client.get_or_create_collection(collection_name)
        ids: list[str] = []
        embeddings: list[list[float]] = []
        documents: list[str] = []
        metadatas: list[dict] = []
        vector_key = "clip_embedding" if any((clip.metadata or {}).get("clip_embedding") for clip in clips) else "visual_vector"
        for clip in clips:
            metadata = clip.metadata or {}
            vector = metadata.get(vector_key) or []
            if not vector:
                continue
            ids.append(f"{run_id}:{metadata.get('clip_key') or clip.asset_id}")
            embeddings.append([float(v) for v in vector])
            documents.append(str(metadata.get("index_text") or clip.title or ""))
            metadatas.append(
                {
                    "asset_id": clip.asset_id,
                    "run_id": run_id,
                    "local_path": clip.local_path or "",
                    "source_url": clip.source_url or "",
                    "start_seconds": float(metadata.get("start_seconds") or 0),
                    "end_seconds": float(metadata.get("end_seconds") or 0),
                    "source_scene_key": str(metadata.get("source_scene_key") or ""),
                    "source_scene_index": int(metadata.get("source_scene_index") or -1),
                    "scene_detector": str(metadata.get("scene_detector") or ""),
                    "action_unit_id": str(metadata.get("action_unit_id") or ""),
                    "complete_action": bool(metadata.get("complete_action") or False),
                    "action_unit_boundary_source": str(metadata.get("action_unit_boundary_source") or ""),
                    "index_method": str(metadata.get("index_method") or ""),
                    "visual_terms": ",".join(metadata.get("visual_terms") or []),
                    "vector_key": vector_key,
                }
            )
        if ids:
            collection.upsert(ids=ids, embeddings=embeddings, documents=documents, metadatas=metadatas)
        return bool(ids)
    except Exception:
        return False


def _enrich_action_units(metadata: dict[str, Any]) -> None:
    raw_units = metadata.get("action_units")
    if not isinstance(raw_units, list):
        raw_units = []
    normalized: list[dict[str, Any]] = []
    clip_key = str(metadata.get("clip_key") or "")
    source_scene_key = str(metadata.get("source_scene_key") or "")
    for index, unit in enumerate(raw_units):
        if not isinstance(unit, dict):
            continue
        enriched = dict(unit)
        raw_id = str(enriched.get("unit_id") or f"unit_{index}").strip()
        if clip_key and (not raw_id or ":" not in raw_id):
            raw_id = f"{clip_key}:au:{raw_id or index}"
        enriched["unit_id"] = raw_id or f"au_{index}"
        enriched.setdefault("clip_key", clip_key)
        if source_scene_key:
            enriched.setdefault("source_scene_key", source_scene_key)
        if metadata.get("parent_asset_id"):
            enriched.setdefault("parent_asset_id", metadata.get("parent_asset_id"))
        enriched.setdefault("start_seconds", metadata.get("start_seconds"))
        enriched.setdefault("end_seconds", metadata.get("end_seconds"))
        enriched.setdefault("duration_seconds", metadata.get("duration_seconds"))
        if metadata.get("scene_motion_score") is not None and enriched.get("motion_score") is None:
            enriched["motion_score"] = metadata.get("scene_motion_score")
        if metadata.get("visual_terms") and not enriched.get("visual_terms"):
            enriched["visual_terms"] = list(metadata.get("visual_terms") or [])
        if metadata.get("clip_quality_score") is not None and enriched.get("clip_quality_score") is None:
            enriched["clip_quality_score"] = metadata.get("clip_quality_score")
        if metadata.get("frame_paths") and not enriched.get("frame_paths"):
            enriched["frame_paths"] = list(metadata.get("frame_paths") or [])
        if not enriched.get("summary"):
            boundary = str(enriched.get("boundary_source") or "clip")
            enriched["summary"] = f"{boundary} action unit"
        normalized.append(enriched)
    if not normalized and metadata.get("start_seconds") is not None and metadata.get("end_seconds") is not None:
        normalized.append(
            {
                "unit_id": clip_key or f"au_{metadata.get('start_seconds')}_{metadata.get('end_seconds')}",
                "clip_key": clip_key,
                "source_scene_key": source_scene_key,
                "start_seconds": metadata.get("start_seconds"),
                "end_seconds": metadata.get("end_seconds"),
                "duration_seconds": metadata.get("duration_seconds"),
                "boundary_source": metadata.get("scene_detector") or "fixed_window",
                "complete_action": bool(metadata.get("scene_detector")),
                "keep_whole_action": bool(metadata.get("scene_detector")),
                "split_reason": "" if metadata.get("scene_detector") else "no_scene_boundary",
                "summary": "indexed video action unit",
                "recommended_use": "action_demo" if metadata.get("scene_detector") else "context_broll",
                "audio_presence": "unknown",
            }
        )
    if not normalized:
        return
    first = normalized[0]
    metadata["action_units"] = normalized
    metadata["action_unit_id"] = str(first.get("unit_id") or metadata.get("action_unit_id") or "")
    metadata["complete_action"] = bool(first.get("complete_action"))
    metadata["keep_whole_action"] = bool(first.get("keep_whole_action"))
    metadata["action_unit_boundary_source"] = str(first.get("boundary_source") or "")


def _build_clip_asset(
    asset: MaterialAsset,
    start: float,
    end: float,
    duration: float,
    *,
    frame_features: dict[str, Any] | None = None,
    scene_metadata: dict[str, Any] | None = None,
) -> MaterialAsset:
    index_text = _asset_index_text(asset)
    title = f"{asset.title or 'open video'} [{start:.1f}-{end:.1f}s]"
    scene_metadata = dict(scene_metadata or {})
    metadata = {
        "parent_asset_id": asset.asset_id,
        "clip_key": _clip_key(asset, start, end),
        "start_seconds": start,
        "end_seconds": end,
        "duration_seconds": round(max(0.0, end - start), 2),
        "source_duration_seconds": round(duration, 2),
        "index_text": index_text,
        "tokens": sorted(set(_tokens(index_text)))[:80],
        "index_method": scene_metadata.pop("index_method", "sentrysearch_lightweight_segments"),
    }
    if scene_metadata:
        metadata.update(scene_metadata)
        if metadata.get("source_scene_index") is not None and not metadata.get("source_scene_key"):
            metadata["source_scene_key"] = f"{asset.asset_id}:scene:{metadata.get('source_scene_index')}"
    if frame_features:
        metadata.update(frame_features)
    _enrich_action_units(metadata)
    return MaterialAsset(
        kind="video_clip",
        provider=f"{asset.provider}:indexed",
        source_url=asset.source_url,
        title=title,
        description=asset.description or asset.title or "indexed video clip",
        purpose=asset.purpose or "可检索视频片段",
        local_path=asset.local_path,
        status="ready",
        license=asset.license,
        attribution=asset.attribution,
        mime_type=asset.mime_type or "video/mp4",
        metadata=metadata,
    )


def _ready_local_videos(assets: list[MaterialAsset]) -> list[MaterialAsset]:
    out: list[MaterialAsset] = []
    for asset in assets:
        if asset.kind != "open_video" or asset.status != "ready" or not asset.local_path:
            continue
        if Path(asset.local_path).expanduser().exists():
            out.append(asset)
    return out


def run(state: PipiState) -> PipiState:
    if not state.material_pack:
        return state
    cfg = state.config.get("material_indexer", {})
    if cfg.get("enabled", True) is False:
        return state

    clip_seconds = float(cfg.get("clip_seconds", 5.0))
    stride_seconds = float(cfg.get("stride_seconds", 6.0))
    max_clips_per_video = int(cfg.get("max_clips_per_video", 8))
    start_skip_seconds = float(cfg.get("start_skip_seconds", 2.0))
    scene_detect_enabled = bool(cfg.get("scene_detect_enabled", True))
    scene_detect_threshold = float(cfg.get("scene_detect_threshold", 27.0))
    scene_min_len_frames = int(cfg.get("scene_min_len_frames", 15))
    scene_min_seconds = float(cfg.get("scene_min_seconds", 1.2))
    scene_max_seconds = float(cfg.get("scene_max_seconds", clip_seconds))
    action_unit_motion_score_enabled = bool(cfg.get("action_unit_motion_score_enabled", False))
    extract_frames = bool(cfg.get("extract_frames", True))
    frame_samples_per_clip = int(cfg.get("frame_samples_per_clip", 3))
    clip_embedding_enabled = bool(cfg.get("clip_embedding_enabled", False))
    clip_model_name = str(cfg.get("clip_model_name") or "ViT-B-32")
    clip_pretrained = str(cfg.get("clip_pretrained") or "laion2b_s34b_b79k")
    clip_device = str(cfg.get("clip_device") or "cpu")
    clip_embedding_backend = str(cfg.get("clip_embedding_backend") or "subprocess")
    clip_embedding_timeout_seconds = int(cfg.get("clip_embedding_timeout_seconds", 120))
    chroma_enabled = bool(cfg.get("chroma_enabled", False))
    chroma_collection_name = str(cfg.get("chroma_collection_name") or "pipi_material_clips")

    run_dir = state.to_run_dir(Path(state.config.get("data_dir", "./data")))
    materials_dir = run_dir / "materials"
    frames_dir = materials_dir / "frames"
    chroma_persist_dir = Path(str(cfg.get("chroma_persist_dir") or (Path(state.config.get("data_dir", "./data")) / "material_memory" / "chroma")))
    if not chroma_persist_dir.is_absolute():
        chroma_persist_dir = Path.cwd() / chroma_persist_dir

    existing_keys = {
        str(asset.metadata.get("clip_key"))
        for asset in state.material_pack.assets
        if asset.kind in {"video_clip", "semantic_clip"} and asset.metadata.get("clip_key")
    }
    clips: list[MaterialAsset] = []
    failures = 0
    scene_detected_clips = 0

    for asset in _ready_local_videos(state.material_pack.assets):
        path = Path(asset.local_path or "").expanduser()
        duration = float((asset.metadata.get("local_video_probe") or {}).get("format", {}).get("duration") or 0)
        if not duration or math.isnan(duration):
            duration = _probe_video_duration(path)
        if duration <= 0:
            failures += 1
            continue
        clip_ranges = _clip_ranges_for_video(
            path,
            duration,
            clip_seconds=clip_seconds,
            stride_seconds=stride_seconds,
            max_clips=max_clips_per_video,
            start_skip_seconds=start_skip_seconds,
            scene_detect_enabled=scene_detect_enabled,
            scene_detect_threshold=scene_detect_threshold,
            scene_min_len_frames=scene_min_len_frames,
            scene_min_seconds=scene_min_seconds,
            scene_max_seconds=scene_max_seconds,
            action_unit_motion_score_enabled=action_unit_motion_score_enabled,
        )
        for start, end, scene_metadata in clip_ranges:
            key = _clip_key(asset, start, end)
            if key in existing_keys:
                continue
            existing_keys.add(key)
            if scene_metadata.get("scene_detector"):
                scene_detected_clips += 1
            frame_features: dict[str, Any] = {}
            if extract_frames:
                frame_paths = _extract_clip_frames(
                    path,
                    start,
                    end,
                    frames_dir,
                    key,
                    samples=frame_samples_per_clip,
                )
                frame_features = _clip_visual_features(
                    frame_paths,
                    clip_embedding_enabled=clip_embedding_enabled,
                    clip_model_name=clip_model_name,
                    clip_pretrained=clip_pretrained,
                    clip_device=clip_device,
                    clip_embedding_backend=clip_embedding_backend,
                    clip_embedding_timeout_seconds=clip_embedding_timeout_seconds,
                )
            clips.append(
                _build_clip_asset(
                    asset,
                    start,
                    end,
                    duration,
                    frame_features=frame_features,
                    scene_metadata=scene_metadata,
                )
            )

    if clips:
        state.material_pack.assets.extend(clips)

    materials_dir.mkdir(parents=True, exist_ok=True)
    _write_vector_index(clips, materials_dir)
    chroma_written = (
        _try_write_chroma_index(
            clips,
            chroma_persist_dir,
            chroma_collection_name,
            run_id=state.run_id,
        )
        if chroma_enabled
        else False
    )
    (materials_dir / "chroma_index.json").write_text(
        json.dumps(
            {
                "enabled": chroma_enabled,
                "written": chroma_written,
                "persist_dir": str(chroma_persist_dir),
                "collection": chroma_collection_name,
                "requires": "chromadb",
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    (materials_dir / "video_index.json").write_text(
        json.dumps([clip.model_dump() for clip in clips], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (materials_dir / "material_pack.json").write_text(
        state.material_pack.model_dump_json(indent=2),
        encoding="utf-8",
    )
    memory_report = _write_material_memory(state)

    state.add_decision(
        agent="material_indexer",
        decision_type="video_index",
        chosen={
            "source_videos": len(_ready_local_videos(state.material_pack.assets)),
            "clips_added": len(clips),
            "failures": failures,
            "clip_seconds": clip_seconds,
            "stride_seconds": stride_seconds,
            "scene_detect_enabled": scene_detect_enabled,
            "scene_detected_clips": scene_detected_clips,
            "scene_detect_threshold": scene_detect_threshold,
            "action_units_added": sum(len(clip.metadata.get("action_units") or []) for clip in clips),
            "action_unit_motion_score_enabled": action_unit_motion_score_enabled,
            "frame_features": sum(1 for clip in clips if clip.metadata.get("frame_path")),
            "frame_samples_per_clip": frame_samples_per_clip,
            "clip_embeddings": sum(1 for clip in clips if clip.metadata.get("clip_embedding")),
            "clip_embedding_backend": clip_embedding_backend,
            "vector_index": str(materials_dir / "clip_vector_index.json"),
            "chroma_written": chroma_written,
            "chroma_persist_dir": str(chroma_persist_dir),
            "chroma_collection": chroma_collection_name,
            "material_memory": memory_report,
        },
        rationale="借鉴 SentrySearch 和 PySceneDetect，把本地公开视频切成带 start/end 的可检索动作片段。",
        confidence=0.82 if clips else 0.35,
    )
    return state
