"""原始内容归档 - 按日期分区的 JSONL"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path


class RawArchive:
    def __init__(self, base_dir: str | Path = "./data/knowledge/raw"):
        self.base = Path(base_dir)
        self.base.mkdir(parents=True, exist_ok=True)

    def _today_path(self) -> Path:
        d = date.today().isoformat()
        return self.base / f"{d}.jsonl"

    def append(self, item: dict) -> str:
        """追加一条 - 返回归档路径"""
        path = self._today_path()
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(item, ensure_ascii=False, default=str) + "\n")
        return str(path)

    def iter_recent(self, days: int = 7):
        """迭代最近 N 天的所有归档"""
        from datetime import timedelta
        for i in range(days):
            d = date.today() - timedelta(days=i)
            p = self.base / f"{d.isoformat()}.jsonl"
            if p.exists():
                with p.open("r", encoding="utf-8") as f:
                    for line in f:
                        try:
                            yield json.loads(line)
                        except Exception:
                            continue
