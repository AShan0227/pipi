#!/usr/bin/env python3
"""Render only the selected film teaser hook opening from an existing state."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agents.film_teaser_hook import render_teaser_opening, run as run_teaser_selector
from agents.film_visual_hook_analyzer import run as run_visual_hook_analyzer
from core.state import PipiState


def main() -> int:
    parser = argparse.ArgumentParser(description="Render a film_explainer teaser opening only.")
    parser.add_argument("--state", required=True, help="Path to a film_explainer state JSON snapshot.")
    parser.add_argument("--out", default="", help="Optional output mp4 path.")
    parser.add_argument("--no-bridge-voice", action="store_true", help="Only render the raw original-sound hook clip.")
    parser.add_argument("--skip-visual-analyzer", action="store_true", help="Do not refresh visual hook candidates first.")
    args = parser.parse_args()

    state_path = Path(args.state).expanduser().resolve()
    state = PipiState.model_validate(json.loads(state_path.read_text(encoding="utf-8")))
    if not args.skip_visual_analyzer:
        state = run_visual_hook_analyzer(state)
    state = run_teaser_selector(state)
    out_path = Path(args.out).expanduser().resolve() if args.out else None
    rendered = render_teaser_opening(
        state,
        out_path=out_path,
        include_bridge_voice=not args.no_bridge_voice,
    )
    payload = {
        "video_path": str(rendered),
        "teaser_hook": (state.story_package or {}).get("film_teaser_hook"),
        "teaser_hook_path": (state.story_package or {}).get("film_teaser_hook_path"),
        "candidates_path": (state.story_package or {}).get("film_teaser_hook_candidates_path"),
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
