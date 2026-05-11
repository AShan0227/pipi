"""Environment loading helpers for local Pipi runs."""
from __future__ import annotations

from pathlib import Path

_LOADED = False


def load_env(project_root: str | Path | None = None) -> None:
    """Load local env files once, without overriding shell-provided values."""
    global _LOADED
    if _LOADED:
        return

    try:
        from dotenv import load_dotenv
    except Exception:
        _LOADED = True
        return

    root = Path(project_root or Path.cwd()).resolve()
    for name in ("secrets.env", ".env.local", ".env"):
        path = root / name
        if path.exists():
            load_dotenv(path, override=False)
    _LOADED = True
