"""CLI helper for daily weekly-status records and Friday reports."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.weekly_status import (  # noqa: E402
    DEFAULT_LEDGER,
    DEFAULT_REPORT_DIR,
    WeeklyStatusRecord,
    append_record,
    write_weekly_report,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Record PIPI daily progress and render weekly status reports.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    add = sub.add_parser("add", help="Append one daily status record.")
    add.add_argument("--date", default="today")
    add.add_argument("--tech", "--tech-block", dest="tech_block", required=True)
    add.add_argument("--poc", required=True)
    add.add_argument("--project", default="")
    add.add_argument("--progress", default="", help="Use ';' or newlines for multiple items.")
    add.add_argument("--next", "--next-focus", dest="next_focus", default="", help="Use ';' or newlines for multiple items.")
    add.add_argument("--issue", "--issues", dest="issues", default="", help="Use ';' or newlines for multiple items.")
    add.add_argument("--eta", default="")
    add.add_argument("--status", default="调试中", help="已完成 | 调试中 | 延期")
    add.add_argument("--coord", "--coordination", dest="coordination", default="", help="Use ';' or newlines for multiple items.")
    add.add_argument("--notes", default="")
    add.add_argument("--ledger", default=str(DEFAULT_LEDGER))

    report = sub.add_parser("report", help="Render weekly report files.")
    report.add_argument("--week-date", default="today", help="Any date inside the target week.")
    report.add_argument("--ledger", default=str(DEFAULT_LEDGER))
    report.add_argument("--out-dir", default=str(DEFAULT_REPORT_DIR))
    report.add_argument("--json", action="store_true", help="Print machine-readable metadata instead of Markdown preview.")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    if args.cmd == "add":
        path = append_record(
            WeeklyStatusRecord(
                date=args.date,
                tech_block=args.tech_block,
                poc=args.poc,
                project=args.project,
                progress=args.progress,
                next_focus=args.next_focus,
                issues=args.issues,
                eta=args.eta,
                status=args.status,
                coordination=args.coordination,
                notes=args.notes,
            ),
            ledger=Path(args.ledger),
        )
        print(f"recorded: {path}")
        return

    result = write_weekly_report(ledger=args.ledger, out_dir=args.out_dir, week_date=args.week_date)
    if args.json:
        payload = {key: value for key, value in result.items() if key != "preview"}
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(result["preview"])
        print(f"markdown: {result['markdown']}")
        print(f"html: {result['html']}")
        print(f"csv: {result['csv']}")


if __name__ == "__main__":
    main()
