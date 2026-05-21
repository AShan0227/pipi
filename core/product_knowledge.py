"""Turn research notes into executable PIPI product knowledge.

The research ledger is useful only when it can become backlog, experiments,
metrics, gates, or explicit "do not do now" decisions. This module keeps that
translation small and machine-readable.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

Priority = Literal["P0", "P1", "P2", "P3"]
Effort = Literal["XS", "S", "M", "L", "XL"]
ActionStatus = Literal["now", "next", "later", "parked", "done", "wont_do"]
ExperimentStatus = Literal["planned", "running", "blocked", "done", "wont_do"]


class InspirationRecord(BaseModel):
    """Raw external mechanism from the research ledger."""

    id: str
    date: str = ""
    industry: str = ""
    source_title: str = ""
    source_url: str = ""
    pattern: str = ""
    pipi_module: str = ""
    experiment: str = ""
    metric: str = ""
    priority: Priority = "P2"
    risk: str = ""


class ProductAction(BaseModel):
    """A concrete action PIPI can schedule, build, or intentionally defer."""

    action_id: str
    source_id: str
    title: str
    source_title: str = ""
    source_url: str = ""
    pattern: str = ""
    target_module: str
    target_modules: list[str] = Field(default_factory=list)
    product_track: str
    priority: Priority
    effort: Effort
    status: ActionStatus
    metric: str
    metrics: list[str] = Field(default_factory=list)
    risk: str = ""
    rationale: str = ""
    created_at: str = ""


class ProductExperiment(BaseModel):
    """Measurable experiment generated from a product action."""

    experiment_id: str
    action_id: str
    source_id: str
    name: str
    hypothesis: str
    target_module: str
    priority: Priority
    status: ExperimentStatus
    primary_metric: str
    guardrail_metrics: list[str] = Field(default_factory=list)
    owner: str = "pipi_product"
    evidence_source_url: str = ""
    risk: str = ""


class ProductKnowledgeReport(BaseModel):
    generated_at: str
    source_path: str
    action_count: int
    experiment_count: int
    priority_counts: dict[str, int]
    status_counts: dict[str, int]
    track_counts: dict[str, int]
    p0_focus: list[str]


P0_ANCHORS = [
    ProductAction(
        action_id="pa-p0-evidence-chain",
        source_id="pipi-p0-anchor",
        title="证据链内容生产：每句话能追溯来源",
        target_module="core/story_package.py; agents/researcher.py; agents/material_curator.py; quality/scorecard.py",
        target_modules=["core/story_package.py", "agents/researcher.py", "agents/material_curator.py", "quality/scorecard.py"],
        product_track="evidence_chain",
        priority="P0",
        effort="L",
        status="now",
        metric="lineage_completeness; orphan_claim_count; unsupported_claim_count",
        metrics=["lineage_completeness", "orphan_claim_count", "unsupported_claim_count"],
        pattern="Evidence-to-Clip: source -> claim -> script line -> shot -> publish manifest.",
        rationale="PIPI 的核心定位不是凭空生成，而是可信知识内容的 Evidence-to-Clip 系统。",
        risk="需要自动捕获 lineage，否则人工补字段会被跳过。",
        created_at="2026-05-12",
    ),
    ProductAction(
        action_id="pa-p0-subtitle-motion-director",
        source_id="pipi-p0-anchor",
        title="字幕/动效导演层：字幕、停顿、证据画面和动效同步",
        target_module="rendering/subtitle_segmenter.py; rendering/motion_effects.py; agents/director.py",
        target_modules=["rendering/subtitle_segmenter.py", "rendering/motion_effects.py", "agents/director.py"],
        product_track="subtitle_motion_director",
        priority="P0",
        effort="M",
        status="now",
        metric="subtitle_overflow_event_count; subtitle_fast_cps_event_count; visual_relevance_score",
        metrics=["subtitle_overflow_event_count", "subtitle_fast_cps_event_count", "visual_relevance_score"],
        pattern="字幕知道画面类型，动效服务证据和解释，不再做随机卡片。",
        rationale="这直接解决用户反复指出的字幕越界、素材没用好、动画像保底模板的问题。",
        risk="动效必须只补充真实素材，不能重新变成假资料卡。",
        created_at="2026-05-12",
    ),
    ProductAction(
        action_id="pa-p0-publish-quality-gate",
        source_id="pipi-p0-anchor",
        title="发布前质量门：来源、字幕、视觉、版权、平台风险一起检查",
        target_module="quality/scorecard.py; publishing/; scripts/pipi_governance_gate.py",
        target_modules=["quality/scorecard.py", "publishing", "scripts/pipi_governance_gate.py"],
        product_track="publish_quality_gate",
        priority="P0",
        effort="M",
        status="now",
        metric="publish_risk_score; source_backed_ratio; readiness_check_pass_rate",
        metrics=["publish_risk_score", "source_backed_ratio", "readiness_check_pass_rate"],
        pattern="Run-level release gate before publish: trust, safety, cost, copyright, platform, brand.",
        rationale="把知识库里的治理经验变成每次出片前都能执行的质量门。",
        risk="不能过度阻塞低风险测试片，需要有明确 override reason。",
        created_at="2026-05-12",
    ),
]


def load_inspiration_ledger(path: str | Path) -> list[InspirationRecord]:
    records: list[InspirationRecord] = []
    p = Path(path)
    if not p.exists():
        return records
    for line in p.read_text(encoding="utf-8").splitlines():
        raw = line.strip()
        if not raw:
            continue
        try:
            payload = json.loads(raw)
            records.append(InspirationRecord.model_validate(payload))
        except Exception:
            continue
    return records


def _stable_id(prefix: str, *parts: str) -> str:
    digest = hashlib.sha1("::".join(parts).encode("utf-8")).hexdigest()[:12]
    return f"{prefix}-{digest}"


def _split_modules(value: str) -> list[str]:
    parts = re.split(r"[;,，、\n]+", value or "")
    return [part.strip() for part in parts if part.strip()]


def _split_metrics(value: str) -> list[str]:
    parts = re.split(r"[;,，、\n]+", value or "")
    return [part.strip() for part in parts if part.strip()]


def _track_for(record: InspirationRecord) -> str:
    text = " ".join([record.pattern, record.pipi_module, record.experiment, record.metric]).lower()
    if any(key in text for key in ["publish", "risk", "gate", "quality", "scorecard", "copyright", "license", "readiness", "review checklist"]):
        return "publish_quality_gate"
    if any(key in text for key in ["feedback", "experiment", "metric", "analytics", "posthog", "guardrail"]):
        return "feedback_loop"
    if any(key in text for key in ["lineage", "claim", "citation", "faithfulness", "unsupported", "evidence", "source url", "source-backed"]):
        return "evidence_chain"
    if any(key in text for key in ["subtitle", "caption", "voice", "audio", "visual", "render", "animation", "storyboard"]):
        return "subtitle_motion_director"
    if any(key in text for key in ["recommend", "personalization", "ranking", "search"]):
        return "recommendation_future"
    return "product_backlog"


def _status_for(priority: Priority, track: str, text: str) -> ActionStatus:
    lowered = text.lower()
    if "do not" in lowered or "不做" in lowered:
        return "wont_do"
    if priority == "P0":
        return "now"
    if priority == "P1":
        return "next"
    if priority == "P2":
        return "later"
    return "parked"


def _effort_for(record: InspirationRecord, modules: list[str], track: str) -> Effort:
    text = " ".join([record.experiment, record.pipi_module, record.risk]).lower()
    if any(key in text for key in ["future", "recommendation", "ui/web", "multilingual", "real-time", "training"]):
        return "XL"
    if len(modules) >= 3 or track in {"evidence_chain", "recommendation_future"}:
        return "L"
    if any(key in text for key in ["gate", "registry", "report", "checklist", "metric"]):
        return "M"
    if len(modules) == 1:
        return "S"
    return "M"


def action_from_record(record: InspirationRecord) -> ProductAction:
    modules = _split_modules(record.pipi_module)
    metrics = _split_metrics(record.metric)
    track = _track_for(record)
    status = _status_for(record.priority, track, " ".join([record.pattern, record.experiment, record.risk]))
    effort = _effort_for(record, modules, track)
    title = record.experiment.strip() or record.pattern.strip() or record.source_title.strip()
    return ProductAction(
        action_id=_stable_id("pa", record.id, title),
        source_id=record.id,
        title=title,
        source_title=record.source_title,
        source_url=record.source_url,
        pattern=record.pattern,
        target_module=record.pipi_module,
        target_modules=modules,
        product_track=track,
        priority=record.priority,
        effort=effort,
        status=status,
        metric=record.metric,
        metrics=metrics,
        risk=record.risk,
        rationale=f"Imported from {record.industry}: {record.pattern}".strip(),
        created_at=record.date,
    )


def experiment_from_action(action: ProductAction) -> ProductExperiment:
    primary = action.metrics[0] if action.metrics else "quality_score"
    guardrails = [m for m in action.metrics[1:] if m != primary]
    return ProductExperiment(
        experiment_id=_stable_id("px", action.action_id, primary),
        action_id=action.action_id,
        source_id=action.source_id,
        name=action.title,
        hypothesis=action.pattern or action.rationale or action.title,
        target_module=action.target_module,
        priority=action.priority,
        status="planned" if action.status in {"now", "next", "later"} else "wont_do",
        primary_metric=primary,
        guardrail_metrics=guardrails,
        evidence_source_url=action.source_url,
        risk=action.risk,
    )


def build_product_actions(records: list[InspirationRecord], *, include_p0_anchors: bool = True) -> list[ProductAction]:
    actions = [action_from_record(record) for record in records]
    if include_p0_anchors:
        actions = [*P0_ANCHORS, *actions]
    seen: set[str] = set()
    deduped: list[ProductAction] = []
    for action in actions:
        if action.action_id in seen:
            continue
        seen.add(action.action_id)
        deduped.append(action)
    priority_rank = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}
    status_rank = {"now": 0, "next": 1, "later": 2, "parked": 3, "done": 4, "wont_do": 5}
    anchor_order = {action.action_id: idx for idx, action in enumerate(P0_ANCHORS)}
    return sorted(
        deduped,
        key=lambda a: (
            priority_rank[a.priority],
            status_rank[a.status],
            0 if a.action_id in anchor_order else 1,
            anchor_order.get(a.action_id, 999),
            a.product_track,
            a.action_id,
        ),
    )


def build_product_experiments(actions: list[ProductAction]) -> list[ProductExperiment]:
    return [
        experiment_from_action(action)
        for action in actions
        if action.status in {"now", "next", "later"} and action.priority in {"P0", "P1"}
    ]


def summarize_product_knowledge(
    actions: list[ProductAction],
    experiments: list[ProductExperiment],
    *,
    source_path: str | Path,
) -> ProductKnowledgeReport:
    def count(field: str) -> dict[str, int]:
        out: dict[str, int] = {}
        for action in actions:
            key = str(getattr(action, field))
            out[key] = out.get(key, 0) + 1
        return dict(sorted(out.items()))

    return ProductKnowledgeReport(
        generated_at=_date_from_source_path(source_path) or _latest_action_date(actions) or "unknown",
        source_path=str(source_path),
        action_count=len(actions),
        experiment_count=len(experiments),
        priority_counts=count("priority"),
        status_counts=count("status"),
        track_counts=count("product_track"),
        p0_focus=[action.title for action in actions if action.priority == "P0" and action.status == "now"][:12],
    )


def _date_from_source_path(source_path: str | Path) -> str:
    match = re.search(r"(20\d{2}-\d{2}-\d{2})", str(source_path))
    return match.group(1) if match else ""


def _latest_action_date(actions: list[ProductAction]) -> str:
    dates = sorted({action.created_at for action in actions if action.created_at})
    return dates[-1] if dates else ""


def write_jsonl(path: Path, rows: list[BaseModel]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join(row.model_dump_json() for row in rows) + ("\n" if rows else ""),
        encoding="utf-8",
    )
    return path


def write_markdown_backlog(path: Path, actions: list[ProductAction], report: ProductKnowledgeReport) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# PIPI Product Knowledge Backlog",
        "",
        f"Generated: {report.generated_at}",
        "",
        "PIPI 的产品定位：可信知识内容的 Evidence-to-Clip 系统。",
        "",
        "## P0 Now",
        "",
        "| Action | Track | Module | Metric | Effort | Risk |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for action in actions:
        if action.priority != "P0" or action.status != "now":
            continue
        lines.append(
            "| "
            + " | ".join([
                _md(action.title),
                _md(action.product_track),
                _md(action.target_module),
                _md(action.metric),
                action.effort,
                _md(action.risk),
            ])
            + " |"
        )
    lines.extend([
        "",
        "## Next / Later Counts",
        "",
        f"- Actions: {report.action_count}",
        f"- Experiments: {report.experiment_count}",
        f"- Priority counts: {report.priority_counts}",
        f"- Status counts: {report.status_counts}",
        f"- Track counts: {report.track_counts}",
    ])
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _md(value: str) -> str:
    return str(value or "").replace("|", "\\|").replace("\n", " ")[:180]


def import_product_knowledge(
    ledger_path: str | Path,
    out_dir: str | Path = "data/product_knowledge",
) -> dict[str, Path]:
    ledger = Path(ledger_path)
    out = Path(out_dir)
    records = load_inspiration_ledger(ledger)
    actions = build_product_actions(records)
    experiments = build_product_experiments(actions)
    report = summarize_product_knowledge(actions, experiments, source_path=ledger)

    action_path = write_jsonl(out / "product_actions.jsonl", actions)
    experiment_path = write_jsonl(out / "product_experiments.jsonl", experiments)
    report_path = out / "product_knowledge_summary.json"
    report_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    backlog_path = write_markdown_backlog(out / "product_backlog.md", actions, report)
    return {
        "actions": action_path,
        "experiments": experiment_path,
        "summary": report_path,
        "backlog": backlog_path,
    }
