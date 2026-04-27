"""信息源基类"""
from __future__ import annotations

from abc import ABC, abstractmethod

from core.state import SourceItem


class Source(ABC):
    name: str = ""

    def __init__(self, config: dict | None = None):
        self.config = config or {}

    @abstractmethod
    def fetch(self, **kwargs) -> list[SourceItem]:
        """抓取最新内容"""
        ...

    def is_enabled(self) -> bool:
        return self.config.get("enabled", True)
