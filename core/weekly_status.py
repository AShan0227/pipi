"""Project weekly status ledger and report rendering.

The module keeps daily project notes in JSONL and renders a Friday weekly
status table with the same columns as the user's template.
"""
from __future__ import annotations

import csv
import html
import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

DEFAULT_LEDGER = Path("data/weekly_status/daily_records.jsonl")
DEFAULT_REPORT_DIR = Path("data/weekly_status/reports")
REPORT_COLUMNS = [
    "技术板块",
    "POC",
    "研发进度",
    "研发问题或卡点",
    "预计交付时间",
    "当前状态·",
    "需配合事项",
]
STATUS_LABELS = {
    "done": "已完成",
    "completed": "已完成",
    "已完成": "已完成",
    "debug": "调试中",
    "debugging": "调试中",
    "progress": "调试中",
    "调试中": "调试中",
    "delayed": "延期",
    "delay": "延期",
    "blocked": "延期",
    "延期": "延期",
}
STATUS_PRIORITY = {"已完成": 1, "调试中": 2, "延期": 3}
STATUS_DISPLAY = {"已完成": "🟢 已完成", "调试中": "🟡 调试中", "延期": "🔴 延期"}


@dataclass
class WeeklyStatusRecord:
    date: str
    tech_block: str
    poc: str
    project: str = ""
    progress: list[str] = field(default_factory=list)
    next_focus: list[str] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    eta: str = ""
    status: str = "调试中"
    coordination: list[str] = field(default_factory=list)
    notes: str = ""
    created_at: str = ""

    def normalized(self) -> WeeklyStatusRecord:
        self.date = parse_date(self.date).isoformat()
        self.tech_block = self.tech_block.strip()
        self.poc = self.poc.strip()
        self.project = self.project.strip()
        self.progress = compact_list(self.progress)
        self.next_focus = compact_list(self.next_focus)
        self.issues = compact_list(self.issues)
        self.coordination = compact_list(self.coordination)
        self.eta = self.eta.strip()
        self.status = normalize_status(self.status)
        self.notes = self.notes.strip()
        if not self.created_at:
            self.created_at = datetime.now().astimezone().isoformat(timespec="seconds")
        if not self.tech_block:
            raise ValueError("tech_block is required")
        if not self.poc:
            raise ValueError("poc is required")
        if not self.progress and not self.next_focus and not self.issues and not self.notes:
            raise ValueError("record needs progress, next_focus, issue, or notes")
        return self

    def to_json(self) -> str:
        return json.dumps(self.__dict__, ensure_ascii=False, sort_keys=True)


def parse_date(value: str | date | None = None) -> date:
    if value is None or str(value).strip() in {"", "today"}:
        return date.today()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value).strip())


def week_bounds(week_date: str | date | None = None) -> tuple[date, date]:
    current = parse_date(week_date)
    start = current - timedelta(days=current.weekday())
    return start, start + timedelta(days=6)


def compact_list(values: list[str] | tuple[str, ...] | str | None) -> list[str]:
    if values is None:
        return []
    if isinstance(values, str):
        raw = values.replace("\r\n", "\n").replace("；", ";")
        parts = [part.strip(" -\t") for chunk in raw.split("\n") for part in chunk.split(";")]
    else:
        parts = []
        for value in values:
            parts.extend(compact_list(str(value)))
    out: list[str] = []
    seen: set[str] = set()
    for item in parts:
        item = item.strip()
        if not item or item in seen:
            continue
        seen.add(item)
        out.append(item)
    return out


def normalize_status(value: str) -> str:
    raw = str(value or "").strip()
    label = STATUS_LABELS.get(raw) or STATUS_LABELS.get(raw.lower())
    if not label:
        allowed = " / ".join(["已完成", "调试中", "延期"])
        raise ValueError(f"unknown status: {value!r}; allowed: {allowed}")
    return label


def append_record(record: WeeklyStatusRecord, ledger: str | Path = DEFAULT_LEDGER) -> Path:
    normalized = record.normalized()
    path = Path(ledger)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(normalized.to_json() + "\n")
    return path


def load_records(ledger: str | Path = DEFAULT_LEDGER) -> list[WeeklyStatusRecord]:
    path = Path(ledger)
    if not path.exists():
        return []
    records: list[WeeklyStatusRecord] = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            payload = json.loads(line)
            records.append(WeeklyStatusRecord(**payload).normalized())
        except Exception as exc:
            raise ValueError(f"invalid weekly status ledger line {line_no}: {exc}") from exc
    return records


def records_for_week(records: list[WeeklyStatusRecord], week_date: str | date | None = None) -> list[WeeklyStatusRecord]:
    start, end = week_bounds(week_date)
    return [record for record in records if start <= parse_date(record.date) <= end]


def _status_for(records: list[WeeklyStatusRecord]) -> str:
    return max((record.status for record in records), key=lambda item: STATUS_PRIORITY[item])


def _latest_nonempty(records: list[WeeklyStatusRecord], attr: str) -> str:
    for record in sorted(records, key=lambda item: item.date, reverse=True):
        value = str(getattr(record, attr, "") or "").strip()
        if value:
            return value
    return ""


def _merged_items(records: list[WeeklyStatusRecord], attr: str, *, include_dates: bool = False) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for record in sorted(records, key=lambda item: (item.date, item.created_at)):
        values = getattr(record, attr)
        for item in values:
            text = f"{record.date} {item}" if include_dates else item
            if text in seen:
                continue
            seen.add(text)
            out.append(text)
    return out


def _bullet(items: list[str]) -> str:
    return "\n".join(f"- {item}" for item in items) if items else ""


def weekly_rows(records: list[WeeklyStatusRecord], week_date: str | date | None = None) -> list[dict[str, str]]:
    week_records = records_for_week(records, week_date)
    groups: dict[tuple[str, str], list[WeeklyStatusRecord]] = {}
    for record in week_records:
        groups.setdefault((record.tech_block, record.poc), []).append(record)

    rows: list[dict[str, str]] = []
    for (tech_block, poc), group in sorted(groups.items(), key=lambda item: item[0]):
        project = _latest_nonempty(group, "project")
        progress = _merged_items(group, "progress", include_dates=True)
        next_focus = _merged_items(group, "next_focus")
        issues = _merged_items(group, "issues", include_dates=True)
        coordination = _merged_items(group, "coordination")
        notes = [record.notes for record in group if record.notes]
        if notes and not progress:
            progress = [f"{record.date} {record.notes}" for record in group if record.notes]
        progress_cell = "\n".join(
            part
            for part in [
                "1. 本周研发进度及完成事项",
                f"负责项目：{project}" if project else "负责项目：",
                "项目进度：",
                _bullet(progress),
                "",
                "2. 下周个人重点核心：",
                _bullet(next_focus),
            ]
            if part != ""
        )
        rows.append(
            {
                "技术板块": tech_block,
                "POC": poc,
                "研发进度": progress_cell,
                "研发问题或卡点": _bullet(issues),
                "预计交付时间": _latest_nonempty(group, "eta"),
                "当前状态·": STATUS_DISPLAY[_status_for(group)],
                "需配合事项": _bullet(coordination),
            }
        )
    return rows


def render_markdown(rows: list[dict[str, str]], *, title: str) -> str:
    lines = [f"# {title}", ""]
    if not rows:
        lines.append("本周暂无记录。")
        return "\n".join(lines) + "\n"
    lines.append("| " + " | ".join(REPORT_COLUMNS) + " |")
    lines.append("| " + " | ".join("---" for _ in REPORT_COLUMNS) + " |")
    for row in rows:
        cells = [row.get(column, "").replace("\n", "<br>") for column in REPORT_COLUMNS]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def render_html(rows: list[dict[str, str]], *, title: str) -> str:
    style = """
body{font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;color:#20242a}
table{border-collapse:collapse;width:100%;table-layout:fixed}
th,td{border:1px solid #dfe3e8;padding:12px 14px;vertical-align:top;white-space:pre-wrap;line-height:1.55}
th{font-size:16px;background:#fafafa;text-align:center;font-weight:700}
td:nth-child(3){width:34%}
.title{font-size:22px;font-weight:700;margin:10px 0 18px}
""".strip()
    head = "".join(f"<th>{html.escape(column)}</th>" for column in REPORT_COLUMNS)
    body = ""
    if rows:
        for row in rows:
            body += "<tr>" + "".join(
                f"<td>{html.escape(row.get(column, ''))}</td>" for column in REPORT_COLUMNS
            ) + "</tr>\n"
    else:
        body = f"<tr><td colspan='{len(REPORT_COLUMNS)}'>本周暂无记录。</td></tr>\n"
    return (
        "<!doctype html>\n<html><head><meta charset='utf-8'>"
        f"<style>{style}</style></head><body>"
        f"<div class='title'>{html.escape(title)}</div>"
        f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"
        "</body></html>\n"
    )


def write_csv(rows: list[dict[str, str]], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=REPORT_COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow({column: row.get(column, "") for column in REPORT_COLUMNS})
    return path


def write_weekly_report(
    *,
    ledger: str | Path = DEFAULT_LEDGER,
    out_dir: str | Path = DEFAULT_REPORT_DIR,
    week_date: str | date | None = None,
) -> dict[str, Any]:
    start, end = week_bounds(week_date)
    records = load_records(ledger)
    rows = weekly_rows(records, week_date=start)
    title = f"PIPI 项目周总结 {start.isoformat()} 至 {end.isoformat()}"
    output = Path(out_dir)
    output.mkdir(parents=True, exist_ok=True)
    stem = f"weekly_status_{start.isoformat()}_{end.isoformat()}"
    md_path = output / f"{stem}.md"
    html_path = output / f"{stem}.html"
    csv_path = output / f"{stem}.csv"
    md_path.write_text(render_markdown(rows, title=title), encoding="utf-8")
    html_path.write_text(render_html(rows, title=title), encoding="utf-8")
    write_csv(rows, csv_path)
    return {
        "title": title,
        "week_start": start.isoformat(),
        "week_end": end.isoformat(),
        "records": len(records_for_week(records, week_date=start)),
        "rows": len(rows),
        "markdown": str(md_path),
        "html": str(html_path),
        "csv": str(csv_path),
        "preview": render_markdown(rows, title=title),
    }
