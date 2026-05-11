"""Collect objective AB-test metrics for generated videos."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any


BENCH_DIR = Path(__file__).resolve().parent
ROOT = BENCH_DIR.parents[1]
RESULTS_DIR = BENCH_DIR / "results"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.state import PipiState
from quality.scorecard import score_state


def _ffprobe(path: Path) -> dict[str, Any]:
    raw = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ],
        text=True,
    )
    return json.loads(raw)


def _load_pipi_scorecard(path: Path, state_path: Path | None = None) -> dict[str, Any] | None:
    if state_path and state_path.exists():
        state = PipiState.model_validate_json(state_path.read_text(encoding="utf-8"))
        return score_state(state)

    adjacent = path.with_suffix(".scorecard.json")
    if adjacent.exists():
        return json.loads(adjacent.read_text(encoding="utf-8"))
    return None


def inspect_video(path: Path, state_path: Path | None = None) -> dict[str, Any]:
    payload = _ffprobe(path)
    video_stream = next((stream for stream in payload["streams"] if stream["codec_type"] == "video"), {})
    audio_stream = next((stream for stream in payload["streams"] if stream["codec_type"] == "audio"), {})
    fmt = payload.get("format", {})
    duration = float(fmt.get("duration") or video_stream.get("duration") or 0)
    width = int(video_stream.get("width") or 0)
    height = int(video_stream.get("height") or 0)
    result = {
        "path": str(path),
        "exists": path.exists(),
        "size_mb": round(path.stat().st_size / 1_048_576, 2),
        "duration_seconds": round(duration, 2),
        "resolution": f"{width}x{height}",
        "video_codec": video_stream.get("codec_name"),
        "audio_codec": audio_stream.get("codec_name"),
        "has_audio": bool(audio_stream),
    }
    scorecard = _load_pipi_scorecard(path, state_path)
    if scorecard:
        result["pipi_scorecard"] = scorecard
    return result


def discover(paths: list[Path]) -> list[Path]:
    if paths:
        return paths
    return sorted(RESULTS_DIR.glob("*/*.mp4"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Collect video metrics for AB-test outputs.")
    parser.add_argument("videos", type=Path, nargs="*")
    parser.add_argument("--out", type=Path, default=RESULTS_DIR / "metrics.json")
    parser.add_argument(
        "--state",
        action="append",
        default=[],
        help="Optional mapping NAME_OR_PATH=state_json for attaching a Pipi scorecard.",
    )
    args = parser.parse_args()

    state_lookup: dict[str, Path] = {}
    for item in args.state:
        if "=" not in item:
            raise SystemExit("--state must be NAME_OR_PATH=state_json")
        key, value = item.split("=", 1)
        state_lookup[key] = Path(value)

    metrics = []
    for path in discover(args.videos):
        if path.exists():
            state_path = (
                state_lookup.get(str(path))
                or state_lookup.get(path.name)
                or state_lookup.get(path.stem)
            )
            metrics.append(inspect_video(path, state_path))

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(metrics, indent=2, ensure_ascii=False), encoding="utf-8")
    print(args.out)
    print(json.dumps(metrics, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
