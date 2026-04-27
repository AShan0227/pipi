"""结构化日志 - rich + 文件双写"""
from __future__ import annotations

import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path

from rich.logging import RichHandler

_configured = False


def configure(level: str | None = None, log_dir: str = "./telemetry/traces") -> None:
    global _configured
    if _configured:
        return
    level = level or os.getenv("PIPI_LOG_LEVEL", "INFO")
    Path(log_dir).mkdir(parents=True, exist_ok=True)

    root = logging.getLogger()
    root.setLevel(level)

    # 控制台 - rich
    rich_h = RichHandler(rich_tracebacks=True, show_time=False, show_path=False)
    rich_h.setFormatter(logging.Formatter("%(name)s | %(message)s"))
    root.addHandler(rich_h)

    # 文件
    file_h = RotatingFileHandler(
        Path(log_dir) / "pipi.log",
        maxBytes=10 * 1024 * 1024, backupCount=5, encoding="utf-8",
    )
    file_h.setFormatter(logging.Formatter(
        "%(asctime)s | %(levelname)s | %(name)s | %(message)s"
    ))
    root.addHandler(file_h)

    _configured = True


def get_logger(name: str) -> logging.Logger:
    if not _configured:
        configure()
    return logging.getLogger(name)
