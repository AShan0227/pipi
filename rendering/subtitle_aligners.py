"""Optional word-alignment backends for PIPI subtitles.

All backends normalize to the same lightweight schema:
    {"word": str, "start": float, "end": float}

The default production path remains faster-whisper. stable-ts and WhisperX are
optional refinement backends because they pull heavier dependencies and can be
slow on CPU-only machines.
"""
from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class AlignmentResult:
    words: list[dict[str, Any]]
    backend: str
    attempts: list[dict[str, Any]] = field(default_factory=list)


_FASTER_MODEL = None
_FASTER_MODEL_KEY = None
_FASTER_LOCK = None
_STABLE_MODEL = None
_STABLE_MODEL_KEY = None
_STABLE_LOCK = None
_WHISPERX_MODEL = None
_WHISPERX_MODEL_KEY = None
_WHISPERX_ALIGN_MODEL = None
_WHISPERX_ALIGN_KEY = None
_WHISPERX_LOCK = None


def _lock(name: str):
    global _FASTER_LOCK, _STABLE_LOCK, _WHISPERX_LOCK
    from threading import Lock

    if name == "faster":
        if _FASTER_LOCK is None:
            _FASTER_LOCK = Lock()
        return _FASTER_LOCK
    if name == "stable":
        if _STABLE_LOCK is None:
            _STABLE_LOCK = Lock()
        return _STABLE_LOCK
    if _WHISPERX_LOCK is None:
        _WHISPERX_LOCK = Lock()
    return _WHISPERX_LOCK


def _clean_words(words: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in words:
        word = str(item.get("word") or "").strip()
        if not word:
            continue
        try:
            start = float(item.get("start") or 0)
            end = float(item.get("end") or 0)
        except Exception:
            continue
        if end < start:
            continue
        out.append({"word": word, "start": max(0.0, start), "end": max(0.0, end)})
    out.sort(key=lambda item: (float(item["start"]), float(item["end"])))
    return out


def _get_faster_model(model_name: str, device: str, compute_type: str):
    global _FASTER_MODEL, _FASTER_MODEL_KEY
    resolved_model_name = _resolve_local_faster_model(model_name)
    key = (resolved_model_name, device, compute_type)
    if _FASTER_MODEL is not None and _FASTER_MODEL_KEY == key:
        return _FASTER_MODEL
    with _lock("faster"):
        if _FASTER_MODEL is not None and _FASTER_MODEL_KEY == key:
            return _FASTER_MODEL
        os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
        os.environ.setdefault("OMP_NUM_THREADS", "1")
        from faster_whisper import WhisperModel

        _FASTER_MODEL = WhisperModel(resolved_model_name, device=device, compute_type=compute_type)
        _FASTER_MODEL_KEY = key
        return _FASTER_MODEL


def _truthy_env(name: str) -> bool:
    return str(os.getenv(name, "")).strip().lower() in {"1", "true", "yes", "on"}


def _faster_repo_id(model_name: str) -> str:
    raw = (model_name or "small").strip()
    if raw.startswith("Systran/"):
        return raw
    if raw.startswith("faster-whisper-"):
        return f"Systran/{raw}"
    return f"Systran/faster-whisper-{raw}"


def _cached_faster_snapshot(model_name: str) -> str | None:
    raw = str(model_name or "").strip()
    if raw and Path(raw).expanduser().exists():
        return str(Path(raw).expanduser())
    repo = _faster_repo_id(raw)
    cache_root = Path(os.getenv("HF_HOME") or Path.home() / ".cache" / "huggingface") / "hub"
    model_dir = cache_root / f"models--{repo.replace('/', '--')}"
    snapshots_dir = model_dir / "snapshots"
    if not snapshots_dir.exists():
        return None
    snapshots = sorted(snapshots_dir.iterdir(), key=lambda path: path.stat().st_mtime, reverse=True)
    for snapshot in snapshots:
        if (snapshot / "model.bin").exists() and not any(model_dir.glob("blobs/*.incomplete")):
            return str(snapshot)
    return None


def _resolve_local_faster_model(model_name: str) -> str:
    cached = _cached_faster_snapshot(model_name)
    if cached:
        return cached

    local_only = _truthy_env("PIPI_WHISPER_LOCAL_ONLY") or _truthy_env("PIPI_FULL_CHAIN_STRESS")
    fallback_raw = os.getenv("PIPI_WHISPER_MODEL_FALLBACKS", "base,tiny")
    if local_only or fallback_raw:
        for fallback in [item.strip() for item in fallback_raw.split(",") if item.strip()]:
            cached_fallback = _cached_faster_snapshot(fallback)
            if cached_fallback:
                return cached_fallback

    if local_only:
        raise RuntimeError(
            f"faster-whisper model {model_name!r} is not cached locally and PIPI_WHISPER_LOCAL_ONLY=1"
        )
    return model_name


def faster_whisper_words(
    audio_path: str,
    *,
    language: str | None,
    model_name: str,
    device: str,
    compute_type: str,
) -> list[dict[str, Any]]:
    model = _get_faster_model(model_name, device, compute_type)
    segments, _info = model.transcribe(
        audio_path,
        language=language,
        word_timestamps=True,
        vad_filter=True,
        beam_size=1,
    )
    words: list[dict[str, Any]] = []
    for seg in segments:
        for word in (getattr(seg, "words", None) or []):
            words.append({
                "word": str(getattr(word, "word", "") or "").strip(),
                "start": float(getattr(word, "start", 0) or 0),
                "end": float(getattr(word, "end", 0) or 0),
            })
    return _clean_words(words)


def _get_stable_model(model_name: str, device: str, compute_type: str):
    global _STABLE_MODEL, _STABLE_MODEL_KEY
    key = (model_name, device, compute_type)
    if _STABLE_MODEL is not None and _STABLE_MODEL_KEY == key:
        return _STABLE_MODEL
    with _lock("stable"):
        if _STABLE_MODEL is not None and _STABLE_MODEL_KEY == key:
            return _STABLE_MODEL
        import stable_whisper

        kwargs: dict[str, Any] = {"device": device, "compute_type": compute_type}
        try:
            _STABLE_MODEL = stable_whisper.load_faster_whisper(model_name, **kwargs)
        except TypeError:
            _STABLE_MODEL = stable_whisper.load_faster_whisper(model_name)
        _STABLE_MODEL_KEY = key
        return _STABLE_MODEL


def _stable_result_words(result: Any) -> list[dict[str, Any]]:
    words: list[dict[str, Any]] = []
    segments = getattr(result, "segments", None)
    if segments is None and isinstance(result, dict):
        segments = result.get("segments")
    for seg in segments or []:
        seg_words = getattr(seg, "words", None)
        if seg_words is None and isinstance(seg, dict):
            seg_words = seg.get("words")
        for word in seg_words or []:
            if isinstance(word, dict):
                words.append({
                    "word": word.get("word") or word.get("text") or "",
                    "start": word.get("start"),
                    "end": word.get("end"),
                })
            else:
                words.append({
                    "word": getattr(word, "word", None) or getattr(word, "text", ""),
                    "start": getattr(word, "start", None),
                    "end": getattr(word, "end", None),
                })
    return _clean_words(words)


def stable_ts_words(
    audio_path: str,
    *,
    language: str | None,
    model_name: str,
    device: str,
    compute_type: str,
    options: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    options = dict(options or {})
    model = _get_stable_model(model_name, device, compute_type)
    kwargs = {
        "word_timestamps": True,
        "regroup": options.get("regroup", True),
        "suppress_silence": options.get("suppress_silence", True),
        "suppress_word_ts": options.get("suppress_word_ts", True),
        "vad": options.get("vad", True),
        "verbose": False,
    }
    if language:
        kwargs["language"] = language
    for optional_key in ("vad_threshold", "min_word_dur", "min_silence_dur", "nonspeech_error", "only_voice_freq"):
        if optional_key in options:
            kwargs[optional_key] = options[optional_key]
    try:
        result = model.transcribe(audio_path, **kwargs)
    except TypeError:
        minimal_kwargs = {
            "word_timestamps": True,
            "regroup": options.get("regroup", True),
            "verbose": False,
        }
        if language:
            minimal_kwargs["language"] = language
        result = model.transcribe(audio_path, **minimal_kwargs)
    if options.get("adjust_gaps", False) and hasattr(result, "adjust_gaps"):
        result = result.adjust_gaps()
    return _stable_result_words(result)


def _get_whisperx_model(model_name: str, device: str, compute_type: str):
    global _WHISPERX_MODEL, _WHISPERX_MODEL_KEY
    key = (model_name, device, compute_type)
    if _WHISPERX_MODEL is not None and _WHISPERX_MODEL_KEY == key:
        return _WHISPERX_MODEL
    with _lock("whisperx"):
        if _WHISPERX_MODEL is not None and _WHISPERX_MODEL_KEY == key:
            return _WHISPERX_MODEL
        import whisperx

        _WHISPERX_MODEL = whisperx.load_model(model_name, device, compute_type=compute_type)
        _WHISPERX_MODEL_KEY = key
        return _WHISPERX_MODEL


def _get_whisperx_align_model(language: str, device: str):
    global _WHISPERX_ALIGN_MODEL, _WHISPERX_ALIGN_KEY
    key = (language, device)
    if _WHISPERX_ALIGN_MODEL is not None and _WHISPERX_ALIGN_KEY == key:
        return _WHISPERX_ALIGN_MODEL
    with _lock("whisperx"):
        if _WHISPERX_ALIGN_MODEL is not None and _WHISPERX_ALIGN_KEY == key:
            return _WHISPERX_ALIGN_MODEL
        import whisperx

        _WHISPERX_ALIGN_MODEL = whisperx.load_align_model(language_code=language, device=device)
        _WHISPERX_ALIGN_KEY = key
        return _WHISPERX_ALIGN_MODEL


def _whisperx_result_words(result: dict[str, Any]) -> list[dict[str, Any]]:
    words: list[dict[str, Any]] = []
    for seg in result.get("segments") or []:
        for word in seg.get("words") or []:
            words.append({
                "word": word.get("word") or "",
                "start": word.get("start"),
                "end": word.get("end"),
            })
    return _clean_words(words)


def whisperx_words(
    audio_path: str,
    *,
    language: str | None,
    model_name: str,
    device: str,
    compute_type: str,
    options: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    options = dict(options or {})
    import whisperx

    batch_size = int(options.get("batch_size", 4 if device == "cpu" else 16))
    model = _get_whisperx_model(model_name, device, compute_type)
    audio = whisperx.load_audio(audio_path)
    result = model.transcribe(audio, batch_size=batch_size, language=language)
    if options.get("align", True):
        model_a, metadata = _get_whisperx_align_model(result.get("language") or language, device)
        result = whisperx.align(
            result.get("segments") or [],
            model_a,
            metadata,
            audio,
            device,
            return_char_alignments=False,
        )
    return _whisperx_result_words(result)


def _backend_order(backend: str, fallback_backend: str | None) -> list[str]:
    backend = (backend or "faster_whisper").strip().lower()
    fallback_backend = (fallback_backend or "faster_whisper").strip().lower()
    if backend == "auto":
        order = ["stable_ts", "whisperx", "faster_whisper"]
    else:
        order = [backend]
    if fallback_backend and fallback_backend not in order and fallback_backend != "none":
        order.append(fallback_backend)
    return order


def _run_with_timeout(fn, timeout_seconds: float) -> list[dict[str, Any]]:
    pool = ThreadPoolExecutor(max_workers=1)
    future = pool.submit(fn)
    try:
        return future.result(timeout=timeout_seconds)
    except TimeoutError:
        future.cancel()
        raise
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def align_word_timestamps(
    audio_path: str,
    *,
    backend: str = "faster_whisper",
    fallback_backend: str | None = "faster_whisper",
    language: str | None = "zh",
    timeout_seconds: float = 45.0,
    model_name: str = "small",
    device: str = "cpu",
    compute_type: str = "int8",
    stable_ts_options: dict[str, Any] | None = None,
    whisperx_options: dict[str, Any] | None = None,
) -> AlignmentResult:
    attempts: list[dict[str, Any]] = []
    for name in _backend_order(backend, fallback_backend):
        try:
            if name in {"faster", "faster_whisper"}:
                words = _run_with_timeout(
                    lambda: faster_whisper_words(
                        audio_path,
                        language=language,
                        model_name=model_name,
                        device=device,
                        compute_type=compute_type,
                    ),
                    timeout_seconds,
                )
                normalized_name = "faster_whisper"
            elif name in {"stable", "stable_ts"}:
                words = _run_with_timeout(
                    lambda: stable_ts_words(
                        audio_path,
                        language=language,
                        model_name=model_name,
                        device=device,
                        compute_type=compute_type,
                        options=stable_ts_options,
                    ),
                    timeout_seconds,
                )
                normalized_name = "stable_ts"
            elif name == "whisperx":
                words = _run_with_timeout(
                    lambda: whisperx_words(
                        audio_path,
                        language=language,
                        model_name=model_name,
                        device=device,
                        compute_type=compute_type,
                        options=whisperx_options,
                    ),
                    timeout_seconds,
                )
                normalized_name = "whisperx"
            else:
                attempts.append({"backend": name, "ok": False, "error": "unknown backend"})
                continue
            attempts.append({"backend": normalized_name, "ok": bool(words), "words": len(words)})
            if words:
                return AlignmentResult(words=words, backend=normalized_name, attempts=attempts)
        except (Exception, TimeoutError) as exc:
            attempts.append({"backend": name, "ok": False, "error": f"{type(exc).__name__}: {exc}"[:260]})
    return AlignmentResult(words=[], backend="", attempts=attempts)
