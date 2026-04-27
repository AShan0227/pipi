"""KB 后台守护

每 N 小时跑一次：
  1. scout 全量抓
  2. ingest → SQLite + raw archive
  3. extract → entities / relations / events
  4. narrative.build_briefing (每天早上一次)

可独立运行：
  python -m kb.daemon            # 跑一次后退出
  python -m kb.daemon --loop     # 持续运行
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import yaml

# 把项目根目录加 sys.path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from kb.extract import extract_facts
from kb.ingest import ingest_items
from kb.narrative import build_briefing
from kb.store import get_store
from sources import REGISTRY
from telemetry import configure as configure_log
from telemetry import get_logger

DEFAULT_INTERVAL = 4 * 3600        # 4 小时
DAILY_BRIEFING_HOUR = 8            # 每天 8 点出 briefing


def run_once(briefing: bool = False):
    log = get_logger("kb.daemon")
    log.info("=== KB cycle start ===")
    cfg_path = ROOT / "config" / "studio.yaml"
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    sources_cfg = cfg.get("sources", {})

    enabled = []
    for name, cls in REGISTRY.items():
        c = sources_cfg.get(name, {})
        if c.get("enabled", False):
            enabled.append((name, cls(config=c)))

    all_items = []
    for name, src in enabled:
        try:
            items = src.fetch()
            log.info("source %s -> %d items", name, len(items))
            all_items.extend(items)
        except Exception as e:
            log.warning("source %s failed: %s", name, e)

    log.info("ingesting %d items", len(all_items))
    ing_stats = ingest_items(all_items)
    log.info("ingest: %s", ing_stats)

    # 抽 facts 仅对**新**入库的
    if ing_stats["new"]:
        store = get_store()
        recent = store.recent_items(hours=2, limit=ing_stats["new"] + 5)
        log.info("extracting facts from %d new items", len(recent))
        ext_stats = extract_facts(recent, max_per_call=5)
        log.info("extract: %s", ext_stats)

    # 每日 briefing
    if briefing:
        log.info("building daily briefing...")
        b = build_briefing(days=3)
        log.info("briefing: %d narratives, items_count=%d, path=%s",
                 len(b.get("narratives", [])), b.get("items_count", 0),
                 b.get("briefing_path", ""))

    stats = get_store().stats()
    log.info("KB stats: %s", stats)
    log.info("=== KB cycle end ===")
    return stats


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--loop", action="store_true", help="持续运行")
    parser.add_argument("--interval", type=int, default=DEFAULT_INTERVAL)
    parser.add_argument("--briefing", action="store_true", help="本轮强制生成 briefing")
    args = parser.parse_args()

    configure_log()
    log = get_logger("kb.daemon")

    if not args.loop:
        run_once(briefing=args.briefing)
        return

    last_briefing_day = None
    while True:
        try:
            now = datetime.now()
            do_brief = (
                args.briefing
                or (now.hour == DAILY_BRIEFING_HOUR and last_briefing_day != now.date())
            )
            run_once(briefing=do_brief)
            if do_brief:
                last_briefing_day = now.date()
        except KeyboardInterrupt:
            log.info("daemon stopped by user")
            break
        except Exception as e:
            log.exception("daemon cycle failed: %s", e)

        log.info("sleep %ds", args.interval)
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
