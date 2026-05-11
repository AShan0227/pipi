"""Check or clone optional local visual tools for Pipi.

This script intentionally does not download image/video models. ComfyUI model
weights can be many GB; install them manually after you choose a workflow.

Examples:
  python scripts/setup_optional_visual_tools.py --check
  python scripts/setup_optional_visual_tools.py --clone-comfyui --clone-open-design
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
EXTERNAL = ROOT / "external"
COMFYUI_DIR = EXTERNAL / "ComfyUI"
OPEN_DESIGN_DIR = EXTERNAL / "open-design"


def run(cmd: list[str], *, cwd: Path | None = None) -> int:
    print("$", " ".join(cmd))
    proc = subprocess.run(cmd, cwd=str(cwd) if cwd else None)
    return proc.returncode


def clone_repo(url: str, path: Path) -> None:
    if path.exists():
        print(f"exists: {path}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    code = run(["git", "clone", "--depth", "1", "--filter=blob:none", url, str(path)])
    if code != 0:
        raise SystemExit(code)


def repo_ready(path: Path) -> bool:
    return path.exists() and (path / ".git").exists() and (path / "package.json").exists()


def comfyui_ready(path: Path) -> bool:
    return path.exists() and (path / ".git").exists() and (path / "main.py").exists()


def check() -> None:
    print(f"Project: {ROOT}")
    print(f"External dir: {EXTERNAL}")
    print(f"git: {shutil.which('git') or 'missing'}")
    print(f"python: {shutil.which('python3') or 'missing'}")
    print(f"node: {shutil.which('node') or 'missing'}")
    print(f"npm: {shutil.which('npm') or 'missing'}")
    print(f"ComfyUI repo: {'ready' if comfyui_ready(COMFYUI_DIR) else 'missing/incomplete'} -> {COMFYUI_DIR}")
    print(f"open-design repo: {'ready' if repo_ready(OPEN_DESIGN_DIR) else 'missing/incomplete'} -> {OPEN_DESIGN_DIR}")
    if comfyui_ready(COMFYUI_DIR):
        print("ComfyUI next: create its own venv, install requirements, add models, then run `python main.py --listen 127.0.0.1 --port 8188`.")
    if repo_ready(OPEN_DESIGN_DIR):
        print("open-design next: install its JS dependencies per upstream docs, then point config.visual_generation.open_design.repo_path here.")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="Print local tool status.")
    parser.add_argument("--clone-comfyui", action="store_true", help="Clone ComfyUI without models.")
    parser.add_argument("--clone-open-design", action="store_true", help="Clone open-design without installing dependencies.")
    args = parser.parse_args()

    if args.clone_comfyui:
        clone_repo("https://github.com/comfy-org/ComfyUI.git", COMFYUI_DIR)
    if args.clone_open_design:
        clone_repo("https://github.com/nexu-io/open-design.git", OPEN_DESIGN_DIR)
    if args.check or not (args.clone_comfyui or args.clone_open_design):
        check()


if __name__ == "__main__":
    main()
