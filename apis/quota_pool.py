"""跨视频生成 API 的额度池 - 自动选当前可用 + 最便宜的"""
from __future__ import annotations

import os
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

QUOTA_STATE_FILE = Path(os.getenv("PIPI_DATA_DIR", "./data")) / "cache" / "quota_state.json"


@dataclass
class APIQuota:
    name: str
    daily_limit: int                    # 每日最大调用数（0 = 不限）
    cost_per_call_yuan: float           # 单次成本（元）
    quality_score: float                # 0-1 主观质量
    enabled: bool = True
    used_today: int = 0
    last_reset: float = field(default_factory=time.time)
    last_failure: float = 0.0
    failure_count: int = 0


def _dreamina_enabled() -> bool:
    cli_path = os.getenv("DREAMINA_CLI_PATH", "dreamina")
    forced = os.getenv("PIPI_DEFAULT_VIDEO_GEN", "auto").strip().lower() == "dreamina"
    return bool(shutil.which(cli_path) and (forced or os.getenv("DREAMINA_ENABLE") == "1"))


# 默认池配置（可在 config 中 override）
DEFAULT_POOL: dict[str, APIQuota] = {
    "happyhorse": APIQuota("happyhorse", daily_limit=0, cost_per_call_yuan=0.5, quality_score=1.00,
                            enabled=bool(os.getenv("HAPPYHORSE_API_KEY"))),
    "kling":      APIQuota("kling",      daily_limit=66, cost_per_call_yuan=0.0, quality_score=0.90,
                            enabled=bool(os.getenv("KLING_API_KEY"))),
    "vidu":       APIQuota("vidu",       daily_limit=10, cost_per_call_yuan=0.0, quality_score=0.85,
                            enabled=bool(os.getenv("VIDU_API_KEY"))),
    "hailuo":     APIQuota("hailuo",     daily_limit=3,  cost_per_call_yuan=0.0, quality_score=0.80,
                            enabled=bool(os.getenv("HAILUO_API_KEY") or os.getenv("MINIMAX_API_KEY"))),
    "seedance":   APIQuota("seedance",   daily_limit=0,  cost_per_call_yuan=0.7, quality_score=0.95,
                            enabled=bool(os.getenv("SEEDANCE_API_KEY")
                                         or os.getenv("ARK_API_KEY")
                                         or os.getenv("VOLCENGINE_ARK_API_KEY")
                                         or os.getenv("VOLCENGINE_API_KEY"))),
    "dreamina":   APIQuota("dreamina",   daily_limit=0,
                            cost_per_call_yuan=float(os.getenv("DREAMINA_COST_PER_CALL_YUAN", "0.7")),
                            quality_score=0.96,
                            enabled=_dreamina_enabled()),
    "ltx_local":  APIQuota("ltx_local",  daily_limit=0,  cost_per_call_yuan=0.0, quality_score=0.70,
                            enabled=False),  # 需要单独安装 ltx-video CLI
    "cogvideox_local": APIQuota("cogvideox_local", daily_limit=0, cost_per_call_yuan=0.0,
                                quality_score=0.75,
                                enabled=os.getenv("PIPI_COGVIDEOX_ENABLE", "0") == "1"),
}


def _reset_if_new_day(q: APIQuota) -> None:
    if time.time() - q.last_reset > 86400:
        q.used_today = 0
        q.last_reset = time.time()


def has_capacity(q: APIQuota) -> bool:
    if not q.enabled:
        return False
    _reset_if_new_day(q)
    if q.daily_limit and q.used_today >= q.daily_limit:
        return False
    if q.failure_count >= 3 and time.time() - q.last_failure < 600:
        return False  # 冷却 10 分钟
    return True


def pick_best(
    pool: dict[str, APIQuota] = None,
    *,
    require_quality: float = 0.0,
    prefer_cheap: bool = True,
    prefer_local: bool = True,
) -> APIQuota | None:
    """挑一个最优可用的"""
    pool = pool or DEFAULT_POOL
    forced = os.getenv("PIPI_DEFAULT_VIDEO_GEN", "auto").strip().lower()
    if forced and forced != "auto":
        q = pool.get(forced)
        if q and has_capacity(q) and q.quality_score >= require_quality:
            return q
        return None

    candidates = [q for q in pool.values() if has_capacity(q) and q.quality_score >= require_quality]
    if not candidates:
        return None

    def score(q: APIQuota) -> float:
        s = q.quality_score
        if prefer_cheap:
            s += (1.0 if q.cost_per_call_yuan == 0 else 0.0) * 0.3
        if prefer_local and q.name.endswith("_local"):
            s += 0.2
        return s

    return max(candidates, key=score)


def call_with_pool(
    generators: dict[str, Callable[[str, dict], str]],
    prompt: str,
    out_path: str,
    *,
    require_quality: float = 0.0,
    pool: dict[str, APIQuota] = None,
    extra_kwargs: dict | None = None,
) -> tuple[str, str]:
    """调用流程：选 → 调 → 失败回落

    generators: {api_name: callable(prompt, kwargs) -> output_path}
    Returns: (output_path, api_name_used)
    """
    pool = pool or DEFAULT_POOL
    extra_kwargs = extra_kwargs or {}
    tried = set()

    while True:
        choice = pick_best(pool, require_quality=require_quality)
        if choice is None or choice.name in tried:
            raise RuntimeError("All video gen APIs exhausted/unavailable")
        tried.add(choice.name)

        gen = generators.get(choice.name)
        if gen is None:
            continue

        try:
            result_path = gen(prompt, {"out_path": out_path, **extra_kwargs})
            choice.used_today += 1
            choice.failure_count = 0
            return result_path, choice.name
        except Exception:
            choice.last_failure = time.time()
            choice.failure_count += 1
            continue
