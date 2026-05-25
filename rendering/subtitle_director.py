"""Quality-gated subtitle cue planning.

The segmenter is allowed to be clever; the director is the hard gate. It keeps
PIPI from endlessly tuning Chinese segmentation by defining a small set of
release-blocking failures and deterministic repair attempts.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Literal

from rendering.subtitle_segmenter import (
    SubtitleCue,
    SubtitleSegmenterConfig,
    VisualContext,
    readability_issues,
    segment_subtitles,
    visible_len,
)
from rendering.subtitle_terms import compact_for_compare, protected_terms_in_text


IssueSeverity = Literal["hard", "style"]


@dataclass(frozen=True)
class SubtitleDirectorIssue:
    type: str
    severity: IssueSeverity
    text: str = ""
    start_ms: int = 0
    details: dict | None = None

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class SubtitleDirectorAttempt:
    name: str
    used_word_timestamps: bool
    max_chars: int
    issue_count: int

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class SubtitleDirectorResult:
    cues: list[SubtitleCue]
    issues: list[SubtitleDirectorIssue]
    attempts: list[SubtitleDirectorAttempt]
    passed: bool

    def issue_dicts(self) -> list[dict]:
        return [issue.as_dict() for issue in self.issues]

    def attempt_dicts(self) -> list[dict]:
        return [attempt.as_dict() for attempt in self.attempts]


_BAD_BOUNDARY_PAIRS = (
    "而是",
    "断在",
    "卡到",
    "放进",
    "切成",
    "交给",
    "往哪",
    "API稳定性",
)


_STYLE_SHORT_CUES = {
    "发的是",
    "is on",
}


def _clone_config(config: SubtitleSegmenterConfig, *, max_chars: int | None = None) -> SubtitleSegmenterConfig:
    return SubtitleSegmenterConfig(
        max_chars=max_chars if max_chars is not None else config.max_chars,
        pause_ms=config.pause_ms,
        min_event_ms=config.min_event_ms,
        max_event_ms=config.max_event_ms,
        min_visual_len=config.min_visual_len,
        target_min_cps=config.target_min_cps,
        target_max_cps=config.target_max_cps,
    )


def _coverage_issue(script_text: str, cues: list[SubtitleCue]) -> SubtitleDirectorIssue | None:
    expected = compact_for_compare(script_text)
    actual = "".join(compact_for_compare(cue.text) for cue in cues)
    if expected and actual != expected:
        return SubtitleDirectorIssue(
            type="text_coverage",
            severity="hard",
            text=actual,
            details={"expected": expected, "actual": actual},
        )
    return None


def _protected_split_issues(script_text: str, cues: list[SubtitleCue]) -> list[SubtitleDirectorIssue]:
    issues: list[SubtitleDirectorIssue] = []
    cue_texts = [compact_for_compare(cue.text).lower() for cue in cues]
    for term in protected_terms_in_text(script_text):
        # Very long terms are allowed to span captions; compact short product
        # names and acronyms are not.
        if visible_len(term) > 14:
            continue
        compact = compact_for_compare(term).lower()
        if compact and not any(compact in cue_text for cue_text in cue_texts):
            issues.append(SubtitleDirectorIssue(
                type="protected_term_split",
                severity="hard",
                text=term,
                details={"term": term},
            ))
    return issues


def _boundary_issues(script_text: str, cues: list[SubtitleCue]) -> list[SubtitleDirectorIssue]:
    target = compact_for_compare(script_text)
    issues: list[SubtitleDirectorIssue] = []
    for left, right in zip(cues, cues[1:]):
        boundary = compact_for_compare(left.text[-2:] + right.text[:2])
        for pair in _BAD_BOUNDARY_PAIRS:
            compact = compact_for_compare(pair)
            if compact and compact in target and compact in boundary:
                if compact not in compact_for_compare(left.text) and compact not in compact_for_compare(right.text):
                    issues.append(SubtitleDirectorIssue(
                        type="bad_boundary_split",
                        severity="hard",
                        text=pair,
                        start_ms=right.start_ms,
                    ))
    return issues


def subtitle_hard_issues(
    *,
    script_text: str,
    cues: list[SubtitleCue],
    config: SubtitleSegmenterConfig,
) -> list[SubtitleDirectorIssue]:
    issues: list[SubtitleDirectorIssue] = []
    if not cues:
        return [SubtitleDirectorIssue(type="no_cues", severity="hard", text=script_text)]

    if coverage := _coverage_issue(script_text, cues):
        issues.append(coverage)

    for left, right in zip(cues, cues[1:]):
        if left.end_ms > right.start_ms:
            issues.append(SubtitleDirectorIssue(
                type="overlap",
                severity="hard",
                text=f"{left.text}|{right.text}",
                start_ms=right.start_ms,
            ))
        if right.start_ms - left.end_ms > 900:
            issues.append(SubtitleDirectorIssue(
                type="large_gap",
                severity="hard",
                text=f"{left.text}|{right.text}",
                start_ms=right.start_ms,
                details={"gap_ms": right.start_ms - left.end_ms},
            ))

    issues.extend(_protected_split_issues(script_text, cues))
    issues.extend(_boundary_issues(script_text, cues))

    for issue in readability_issues(cues, config):
        issue_type = str(issue.get("type") or "")
        text = str(issue.get("text") or "")
        if issue_type not in {"orphan", "too_short_duration", "too_long_duration", "fast_cps"}:
            continue
        if text in _STYLE_SHORT_CUES:
            continue
        issues.append(SubtitleDirectorIssue(
            type=issue_type,
            severity="hard",
            text=text,
            start_ms=int(issue.get("start_ms") or 0),
            details=dict(issue),
        ))
    return issues


def build_subtitle_cues(
    *,
    script_text: str,
    word_timestamps: list[dict] | None,
    segment_start_ms: int,
    segment_duration_ms: int,
    config: SubtitleSegmenterConfig,
    visual_context: VisualContext = "default",
) -> SubtitleDirectorResult:
    """Build cues and stop after the first hard-issue-free attempt."""
    attempts: list[SubtitleDirectorAttempt] = []
    candidates: list[tuple[str, list[dict], SubtitleSegmenterConfig]] = [
        ("word_timestamps", list(word_timestamps or []), config),
        ("duration_fallback", [], config),
        ("loose_duration_fallback", [], _clone_config(config, max_chars=config.max_chars + 2)),
    ]

    best_cues: list[SubtitleCue] = []
    best_issues: list[SubtitleDirectorIssue] = []
    best_issue_count: int | None = None
    for name, words, attempt_config in candidates:
        cues = segment_subtitles(
            script_text=script_text,
            word_timestamps=words,
            segment_start_ms=segment_start_ms,
            segment_duration_ms=segment_duration_ms,
            config=attempt_config,
            visual_context=visual_context,
        )
        issues = subtitle_hard_issues(script_text=script_text, cues=cues, config=attempt_config)
        attempts.append(SubtitleDirectorAttempt(
            name=name,
            used_word_timestamps=bool(words),
            max_chars=attempt_config.max_chars,
            issue_count=len(issues),
        ))
        if not issues:
            return SubtitleDirectorResult(cues=cues, issues=[], attempts=attempts, passed=True)
        if best_issue_count is None or len(issues) < best_issue_count:
            best_issue_count = len(issues)
            best_cues = cues
            best_issues = issues

    return SubtitleDirectorResult(cues=best_cues, issues=best_issues, attempts=attempts, passed=False)
