"""Render the shared AI-news AB prompt through OpenMontage's Remotion composer."""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any


BENCH_DIR = Path(__file__).resolve().parent
DEFAULT_PROMPT = BENCH_DIR / "prompts" / "ai_news_20260506.json"
OPENMONTAGE_DIR = BENCH_DIR / "external" / "OpenMontage"
COMPOSER_DIR = OPENMONTAGE_DIR / "remotion-composer"
RESULTS_DIR = BENCH_DIR / "results" / "openmontage"


def _load_prompt(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def build_props(payload: dict[str, Any]) -> dict[str, Any]:
    """Map the fixed news brief to OpenMontage's checked-in Explainer components."""
    return {
        "theme": "flat-motion-graphics",
        "cuts": [
            {
                "id": "ai-news-hook",
                "source": "",
                "type": "hero_title",
                "in_seconds": 0,
                "out_seconds": 3.8,
                "text": "AI Enters the Real-World Gate",
                "subtitle": "Four signals from the last 24 hours",
                "backgroundColor": "#101820"
            },
            {
                "id": "ai-news-caisi",
                "source": "",
                "type": "callout",
                "in_seconds": 3.8,
                "out_seconds": 9.5,
                "title": "National Security Testing",
                "text": "CAISI signed new agreements with Google DeepMind, Microsoft, and xAI for pre-deployment frontier model evaluations.",
                "callout_type": "warning",
                "accentColor": "#F97316",
                "backgroundColor": "#101820",
                "color": "#F8FAFC"
            },
            {
                "id": "ai-news-shift",
                "source": "",
                "type": "comparison",
                "in_seconds": 9.5,
                "out_seconds": 15.5,
                "title": "The category is changing",
                "leftLabel": "Old signal",
                "leftValue": "Model demo",
                "rightLabel": "New signal",
                "rightValue": "Infrastructure gate",
                "accentColor": "#38BDF8",
                "backgroundColor": "#101820",
                "color": "#F8FAFC"
            },
            {
                "id": "ai-news-kpis",
                "source": "",
                "type": "kpi_grid",
                "in_seconds": 15.5,
                "out_seconds": 23,
                "title": "Numbers to watch",
                "chartData": [
                    {"label": "CAISI evaluations", "value": 40, "change": 0, "suffix": "+"},
                    {"label": "Finance agents", "value": 10, "change": 0, "suffix": ""},
                    {"label": "APAC learners", "value": 4.7, "change": 0, "suffix": "M"}
                ],
                "columns": 3,
                "chartColors": ["#F97316", "#14B8A6", "#EAB308"],
                "chartAnimation": "cascade",
                "backgroundColor": "#101820"
            },
            {
                "id": "ai-news-finance",
                "source": "",
                "type": "callout",
                "in_seconds": 23,
                "out_seconds": 29.5,
                "title": "Agents Move Into Workflows",
                "text": "Anthropic's finance templates target pitchbooks, KYC, month-end close, valuation, and audit work.",
                "callout_type": "tip",
                "accentColor": "#14B8A6",
                "backgroundColor": "#101820",
                "color": "#F8FAFC"
            },
            {
                "id": "ai-news-education",
                "source": "",
                "type": "progress_bar",
                "in_seconds": 29.5,
                "out_seconds": 35,
                "title": "AI skills become a distribution layer",
                "progress": 0.74,
                "progressLabel": "$10M more funding, 19 countries, 4.7M learners and educators",
                "progressColor": "#EAB308",
                "backgroundColor": "#101820"
            },
            {
                "id": "ai-news-voice",
                "source": "",
                "type": "callout",
                "in_seconds": 35,
                "out_seconds": 40.5,
                "title": "Voice AI Competes on Latency",
                "text": "OpenAI's latest news cycle keeps low-latency voice AI in focus: the experience bar is getting tighter.",
                "callout_type": "info",
                "accentColor": "#A78BFA",
                "backgroundColor": "#101820",
                "color": "#F8FAFC"
            },
            {
                "id": "ai-news-takeaway",
                "source": "",
                "type": "callout",
                "in_seconds": 40.5,
                "out_seconds": 47,
                "title": "Takeaway",
                "text": "The moat is moving from raw capability to permission, workflows, education, and product feel.",
                "callout_type": "quote",
                "accentColor": "#22C55E",
                "backgroundColor": "#101820",
                "color": "#F8FAFC"
            }
        ],
        "overlays": [
            {
                "type": "section_title",
                "in_seconds": 9.7,
                "out_seconds": 12.2,
                "text": "Gatekeeping",
                "subtitle": "Release now means review",
                "accentColor": "#38BDF8"
            },
            {
                "type": "stat_reveal",
                "in_seconds": 29.8,
                "out_seconds": 33.8,
                "text": "4.7M",
                "subtitle": "AI learners and educators",
                "accentColor": "#EAB308",
                "position": "bottom-right"
            }
        ],
        "captions": [],
        "audio": {}
    }


def render(prompt_path: Path, skip_render: bool = False) -> Path:
    payload = _load_prompt(prompt_path)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    props_path = RESULTS_DIR / f"{payload['id']}-props.json"
    output_path = RESULTS_DIR / f"{payload['id']}.mp4"
    props_path.write_text(json.dumps(build_props(payload), indent=2), encoding="utf-8")

    if skip_render:
        print(props_path)
        return props_path

    npx = shutil.which("npx")
    if not npx:
        raise SystemExit("npx is required to render OpenMontage Remotion output.")
    subprocess.run(
        [
            npx,
            "remotion",
            "render",
            "src/index.tsx",
            "Explainer",
            str(output_path),
            "--props",
            str(props_path),
            "--codec",
            "h264",
        ],
        cwd=COMPOSER_DIR,
        check=True,
    )
    print(output_path)
    return output_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Render the shared AI-news AB prompt with OpenMontage.")
    parser.add_argument("--prompt", type=Path, default=DEFAULT_PROMPT)
    parser.add_argument("--skip-render", action="store_true")
    args = parser.parse_args()
    render(args.prompt, args.skip_render)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
