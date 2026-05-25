from __future__ import annotations

import json
from pathlib import Path

from core.weekly_status import (
    WeeklyStatusRecord,
    append_record,
    load_records,
    weekly_rows,
    write_weekly_report,
)


def test_weekly_status_records_and_renders_template_rows(tmp_path: Path):
    ledger = tmp_path / "daily_records.jsonl"
    append_record(
        WeeklyStatusRecord(
            date="2026-05-25",
            tech_block="影视解说自动剪辑",
            poc="Sylvan",
            project="PIPI 影视解说 profile",
            progress="接入稿子句子到电影语义片段自动选段; 补充去重与节奏校验",
            next_focus="用完整电影跑一次端到端测试",
            issues="杀人爆点片段需要画面级筛选复核",
            eta="2026-05-29",
            status="调试中",
            coordination="确认可使用的本地素材路径",
        ),
        ledger=ledger,
    )
    append_record(
        WeeklyStatusRecord(
            date="2026-05-26",
            tech_block="影视解说自动剪辑",
            poc="Sylvan",
            project="PIPI 影视解说 profile",
            progress="生成 auto_clip_selection_report",
            next_focus="输出周五演示版本",
            status="已完成",
        ),
        ledger=ledger,
    )

    records = load_records(ledger)
    rows = weekly_rows(records, week_date="2026-05-29")

    assert len(rows) == 1
    row = rows[0]
    assert row["技术板块"] == "影视解说自动剪辑"
    assert row["POC"] == "Sylvan"
    assert "1. 本周研发进度及完成事项" in row["研发进度"]
    assert "2. 下周个人重点核心" in row["研发进度"]
    assert "auto_clip_selection_report" in row["研发进度"]
    assert "🔴" not in row["当前状态·"]
    assert row["当前状态·"] == "🟡 调试中"


def test_write_weekly_report_outputs_markdown_html_csv(tmp_path: Path):
    ledger = tmp_path / "daily_records.jsonl"
    out_dir = tmp_path / "reports"
    append_record(
        WeeklyStatusRecord(
            date="2026-05-29",
            tech_block="Seedance 视频生成",
            poc="Sylvan",
            progress="完成 smoke test",
            next_focus="整理提示词扩充模块",
            status="已完成",
        ),
        ledger=ledger,
    )

    result = write_weekly_report(ledger=ledger, out_dir=out_dir, week_date="2026-05-29")

    assert result["records"] == 1
    assert result["rows"] == 1
    assert Path(result["markdown"]).exists()
    assert Path(result["html"]).exists()
    assert Path(result["csv"]).exists()
    assert "Seedance 视频生成" in Path(result["markdown"]).read_text(encoding="utf-8")
    assert "技术板块" in Path(result["csv"]).read_text(encoding="utf-8-sig")
    assert json.dumps({k: v for k, v in result.items() if k != "preview"}, ensure_ascii=False)
