import json
from pathlib import Path

from core.product_knowledge import (
    P0_ANCHORS,
    build_product_actions,
    build_product_experiments,
    import_product_knowledge,
    load_inspiration_ledger,
)


def _write_ledger(path: Path) -> Path:
    rows = [
        {
            "id": "xf-test-001",
            "date": "2026-05-12",
            "industry": "data_lineage",
            "source_title": "OpenMetadata Data Lineage",
            "source_url": "https://example.com/lineage",
            "pattern": "Lineage shows upstream sources and downstream impact.",
            "pipi_module": "core/assets.py; kb/graph.py",
            "experiment": "Add evidence lineage from source URL to claim to script line to rendered clip.",
            "metric": "lineage_completeness; orphan_claim_count",
            "priority": "P0",
            "risk": "Lineage capture must be automatic.",
        },
        {
            "id": "xf-test-002",
            "date": "2026-05-12",
            "industry": "recommendation",
            "source_title": "Future RecSys",
            "source_url": "https://example.com/recsys",
            "pattern": "Recommendation needs recall then ranking.",
            "pipi_module": "future recommendation module",
            "experiment": "Prototype two-stage clip recommendation.",
            "metric": "recall_coverage",
            "priority": "P2",
            "risk": "Wait for real feedback volume.",
        },
    ]
    path.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n", encoding="utf-8")
    return path


def test_inspiration_ledger_becomes_product_actions(tmp_path):
    ledger = _write_ledger(tmp_path / "ledger.jsonl")
    records = load_inspiration_ledger(ledger)
    actions = build_product_actions(records)

    assert len(records) == 2
    assert {anchor.action_id for anchor in P0_ANCHORS}.issubset({action.action_id for action in actions})
    lineage = next(action for action in actions if action.source_id == "xf-test-001")
    assert lineage.status == "now"
    assert lineage.priority == "P0"
    assert lineage.product_track == "evidence_chain"
    assert lineage.target_modules == ["core/assets.py", "kb/graph.py"]
    assert lineage.metrics == ["lineage_completeness", "orphan_claim_count"]
    assert lineage.effort in {"L", "XL"}


def test_product_experiments_are_generated_for_p0_and_p1(tmp_path):
    ledger = _write_ledger(tmp_path / "ledger.jsonl")
    actions = build_product_actions(load_inspiration_ledger(ledger))
    experiments = build_product_experiments(actions)

    assert experiments
    assert all(exp.priority in {"P0", "P1"} for exp in experiments)
    assert any(exp.primary_metric == "lineage_completeness" for exp in experiments)
    assert not any(exp.source_id == "xf-test-002" for exp in experiments)


def test_import_writes_machine_readable_backlog(tmp_path):
    ledger = _write_ledger(tmp_path / "ledger.jsonl")
    out_dir = tmp_path / "product"
    paths = import_product_knowledge(ledger, out_dir)

    assert paths["actions"].exists()
    assert paths["experiments"].exists()
    assert paths["summary"].exists()
    assert paths["backlog"].exists()
    summary = json.loads(paths["summary"].read_text(encoding="utf-8"))
    assert summary["action_count"] >= 5
    assert "evidence_chain" in summary["track_counts"]
    backlog = paths["backlog"].read_text(encoding="utf-8")
    assert "PIPI 的产品定位" in backlog
    assert "证据链内容生产" in backlog
