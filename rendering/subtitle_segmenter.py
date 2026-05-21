"""Subtitle cue segmentation.

This module is the "subtitle director": it turns authored script text plus
optional word-level timestamps into readable caption cues. ASS rendering should
only worry about styling and placement.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

VisualContext = Literal["default", "screenshot", "video", "data-card"]


@dataclass(frozen=True)
class SubtitleCue:
    text: str
    start_ms: int
    end_ms: int
    reason: str
    cps: float
    visual_context: VisualContext = "default"

    def as_tuple(self) -> tuple[int, int, str]:
        return self.start_ms, self.end_ms, self.text


@dataclass(frozen=True)
class SubtitleSegmenterConfig:
    max_chars: int = 10
    pause_ms: int = 300
    min_event_ms: int = 520
    max_event_ms: int = 2200
    min_visual_len: int = 4
    target_min_cps: float = 10.0
    target_max_cps: float = 16.0


def _legacy():
    # Local import keeps this module usable as an independent layer while
    # avoiding an import cycle during rendering.subtitle import.
    from rendering import subtitle

    return subtitle


def visible_len(text: str) -> int:
    return _legacy()._visible_len(text)


def chunk_caption_text(text: str, max_len: int = 10) -> list[str]:
    return _legacy()._chunk_caption_text(text, max_len=max_len)


def _cps(text: str, start_ms: int, end_ms: int) -> float:
    duration = max(0.1, (end_ms - start_ms) / 1000)
    return round(visible_len(text) / duration, 2)


def _target_max_chars(config: SubtitleSegmenterConfig, visual_context: VisualContext) -> int:
    if visual_context == "screenshot":
        return max(7, min(config.max_chars, 9))
    if visual_context == "data-card":
        return max(8, min(config.max_chars, 10))
    return config.max_chars


def _target_max_event_ms(config: SubtitleSegmenterConfig, visual_context: VisualContext) -> int:
    if visual_context == "screenshot":
        return min(config.max_event_ms, 1900)
    return config.max_event_ms


def _merge_orphan_cues(cues: list[SubtitleCue], config: SubtitleSegmenterConfig) -> list[SubtitleCue]:
    if len(cues) <= 1:
        return cues
    out: list[SubtitleCue] = []
    idx = 0
    while idx < len(cues):
        cue = cues[idx]
        is_orphan = visible_len(cue.text) < config.min_visual_len
        if is_orphan and idx + 1 < len(cues):
            nxt = cues[idx + 1]
            joiner = " " if cue.text[-1:].isascii() and nxt.text[:1].isascii() else ""
            merged_text = f"{cue.text}{joiner}{nxt.text}".strip()
            if visible_len(merged_text) <= _target_max_chars(config, cue.visual_context) + 2:
                out.append(SubtitleCue(
                    text=merged_text,
                    start_ms=cue.start_ms,
                    end_ms=nxt.end_ms,
                    reason=f"{cue.reason}+orphan_merge_next",
                    cps=_cps(merged_text, cue.start_ms, nxt.end_ms),
                    visual_context=cue.visual_context,
                ))
                idx += 2
                continue
        if is_orphan and out:
            prev = out[-1]
            joiner = " " if prev.text[-1:].isascii() and cue.text[:1].isascii() else ""
            merged_text = f"{prev.text}{joiner}{cue.text}".strip()
            if visible_len(merged_text) <= _target_max_chars(config, cue.visual_context) + 2:
                out[-1] = SubtitleCue(
                    text=merged_text,
                    start_ms=prev.start_ms,
                    end_ms=cue.end_ms,
                    reason=f"{prev.reason}+orphan_merge_prev",
                    cps=_cps(merged_text, prev.start_ms, cue.end_ms),
                    visual_context=prev.visual_context,
                )
                idx += 1
                continue
        out.append(cue)
        idx += 1
    return out


def _cap_overlong_cues(
    cues: list[SubtitleCue],
    *,
    segment_end_ms: int,
    config: SubtitleSegmenterConfig,
    visual_context: VisualContext,
) -> list[SubtitleCue]:
    max_event_ms = _target_max_event_ms(config, visual_context)
    gap_bridge_ms = 360
    bridge_grace_ms = 1200
    out: list[SubtitleCue] = []
    for idx, cue in enumerate(cues):
        next_start = cues[idx + 1].start_ms if idx + 1 < len(cues) else segment_end_ms
        end = min(cue.end_ms, cue.start_ms + max_event_ms, next_start)
        min_end = min(cue.start_ms + config.min_event_ms, segment_end_ms)
        if next_start > cue.start_ms:
            min_end = min(min_end, next_start)
        end = max(end, min_end)
        end = min(end, segment_end_ms)
        if next_start > cue.start_ms:
            end = min(end, next_start)
        if end <= cue.start_ms:
            continue
        reason = cue.reason
        if end < cue.end_ms:
            reason += "+duration_cap"
        bridge_target = min(cue.end_ms, next_start, segment_end_ms)
        if bridge_target - end > gap_bridge_ms:
            bridged_end = min(bridge_target, cue.start_ms + max_event_ms + bridge_grace_ms)
            if bridged_end > end:
                end = bridged_end
                reason += "+gap_bridge"
        out.append(SubtitleCue(
            text=cue.text,
            start_ms=cue.start_ms,
            end_ms=end,
            reason=reason,
            cps=_cps(cue.text, cue.start_ms, end),
            visual_context=cue.visual_context,
        ))
    return out


def _build_cues_from_events(
    events: list[tuple[int, int, str]],
    *,
    reason: str,
    visual_context: VisualContext,
) -> list[SubtitleCue]:
    return [
        SubtitleCue(
            text=text,
            start_ms=start,
            end_ms=end,
            reason=reason,
            cps=_cps(text, start, end),
            visual_context=visual_context,
        )
        for start, end, text in events
        if end > start and text.strip()
    ]


def segment_subtitles(
    *,
    script_text: str,
    word_timestamps: list[dict] | None,
    segment_start_ms: int,
    segment_duration_ms: int,
    config: SubtitleSegmenterConfig,
    visual_context: VisualContext = "default",
) -> list[SubtitleCue]:
    """Return readable subtitle cues for a single voiced script segment."""
    legacy = _legacy()
    max_chars = _target_max_chars(config, visual_context)
    segment_end_ms = segment_start_ms + segment_duration_ms
    words = word_timestamps or []
    reason = "text_duration"
    events: list[tuple[int, int, str]] = []

    if words:
        timing_windows = legacy._word_caption_events(
            words,
            segment_start_ms=segment_start_ms,
            segment_duration_ms=segment_duration_ms,
            max_len=max_chars,
            pause_ms=config.pause_ms,
            min_event_ms=config.min_event_ms,
        )
        events = legacy._script_caption_events_from_word_timings(
            script_text,
            timing_windows,
            segment_start_ms=segment_start_ms,
            segment_duration_ms=segment_duration_ms,
            max_len=max_chars,
            min_event_ms=config.min_event_ms,
        )
        if events:
            reason = "semantic_break+pause+word_timestamps"

    if not events:
        chunks = legacy._chunk_caption_text(script_text, max_len=max_chars)
        events = legacy._split_duration_by_weights(
            segment_start_ms,
            segment_end_ms,
            chunks,
            min_event_ms=config.min_event_ms,
        )
        reason = "semantic_break+duration_fallback"

    cues = _build_cues_from_events(events, reason=reason, visual_context=visual_context)
    cues = _merge_orphan_cues(cues, config)
    cues = _cap_overlong_cues(
        cues,
        segment_end_ms=segment_end_ms,
        config=config,
        visual_context=visual_context,
    )
    return cues


def readability_issues(cues: list[SubtitleCue], config: SubtitleSegmenterConfig) -> list[dict]:
    """Lightweight QA records for scorecards and debug traces."""
    issues: list[dict] = []
    legacy = _legacy()
    for cue in cues:
        length = visible_len(cue.text)
        duration_ms = cue.end_ms - cue.start_ms
        intentional_short = bool(getattr(legacy, "_is_intentional_short_caption", lambda _text: False)(cue.text))
        if length and length < config.min_visual_len and not intentional_short:
            issues.append({"type": "orphan", "text": cue.text, "start_ms": cue.start_ms})
        if length > config.max_chars + 2:
            issues.append({"type": "too_long", "text": cue.text, "start_ms": cue.start_ms, "length": length})
        if duration_ms < config.min_event_ms:
            issues.append({"type": "too_short_duration", "text": cue.text, "start_ms": cue.start_ms, "duration_ms": duration_ms})
        if duration_ms > config.max_event_ms + 1200:
            issues.append({"type": "too_long_duration", "text": cue.text, "start_ms": cue.start_ms, "duration_ms": duration_ms})
        if cue.cps > config.target_max_cps + 3:
            issues.append({"type": "fast_cps", "text": cue.text, "start_ms": cue.start_ms, "cps": cue.cps})
    return issues
