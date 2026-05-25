"""Subtitle cue segmentation.

This module is the "subtitle director": it turns authored script text plus
optional word-level timestamps into readable caption cues. ASS rendering should
only worry about styling and placement.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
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


def _merge_too_short_cues(cues: list[SubtitleCue], config: SubtitleSegmenterConfig) -> list[SubtitleCue]:
    if len(cues) <= 1:
        return cues
    out: list[SubtitleCue] = []
    idx = 0
    while idx < len(cues):
        cue = cues[idx]
        duration_ms = cue.end_ms - cue.start_ms
        if duration_ms >= config.min_event_ms:
            out.append(cue)
            idx += 1
            continue
        max_chars = _target_max_chars(config, cue.visual_context)
        if idx + 1 < len(cues):
            nxt = cues[idx + 1]
            joiner = " " if cue.text[-1:].isascii() and nxt.text[:1].isascii() else ""
            merged_text = f"{cue.text}{joiner}{nxt.text}".strip()
            if visible_len(merged_text) <= max_chars + 4:
                out.append(SubtitleCue(
                    text=merged_text,
                    start_ms=cue.start_ms,
                    end_ms=nxt.end_ms,
                    reason=f"{cue.reason}+short_duration_merge_next",
                    cps=_cps(merged_text, cue.start_ms, nxt.end_ms),
                    visual_context=cue.visual_context,
                ))
                idx += 2
                continue
        if out:
            prev = out[-1]
            joiner = " " if prev.text[-1:].isascii() and cue.text[:1].isascii() else ""
            merged_text = f"{prev.text}{joiner}{cue.text}".strip()
            if visible_len(merged_text) <= _target_max_chars(config, prev.visual_context) + 4:
                out[-1] = SubtitleCue(
                    text=merged_text,
                    start_ms=prev.start_ms,
                    end_ms=cue.end_ms,
                    reason=f"{prev.reason}+short_duration_merge_prev",
                    cps=_cps(merged_text, prev.start_ms, cue.end_ms),
                    visual_context=prev.visual_context,
                )
                idx += 1
                continue
        out.append(cue)
        idx += 1
    return out


_CAPTION_UNIT_RE = re.compile(r"[A-Za-z][A-Za-z0-9.+-]*|[\u4e00-\u9fff]|[0-9]+(?:\.[0-9]+)?%?|[^\s]")


def _caption_units(text: str) -> list[str]:
    return [match.group(0) for match in _CAPTION_UNIT_RE.finditer(text or "") if match.group(0).strip()]


def _join_caption_units(units: list[str]) -> str:
    out = ""
    for unit in units:
        if out and out[-1:].isascii() and out[-1:].isalnum() and unit[:1].isascii() and unit[:1].isalnum():
            out += " "
        out += unit
    return out.strip()


def _rebalance_orphan_cues(cues: list[SubtitleCue], config: SubtitleSegmenterConfig) -> list[SubtitleCue]:
    """Move a tiny tail fragment back onto a readable phrase boundary.

    The normal orphan merge is intentionally conservative about maximum
    characters. For Chinese captions this can leave a final 2-3 character tail
    such as "模式里". In that case the better captioning move is to borrow the
    last word/chars from the previous cue, not to show a separate orphan.
    """
    if len(cues) <= 1:
        return cues
    out = list(cues)
    max_chars = _target_max_chars(config, out[-1].visual_context)

    idx = 1
    while idx < len(out):
        cue = out[idx]
        if visible_len(cue.text) >= config.min_visual_len:
            idx += 1
            continue
        prev = out[idx - 1]
        prev_units = _caption_units(prev.text)
        cue_units = _caption_units(cue.text)
        if len(prev_units) < 2 or not cue_units:
            idx += 1
            continue

        moved: list[str] = []
        remaining_prev = list(prev_units)
        while (
            remaining_prev
            and visible_len(_join_caption_units(cue_units)) < config.min_visual_len
            and visible_len(_join_caption_units(remaining_prev)) > config.min_visual_len
        ):
            moved.insert(0, remaining_prev.pop())

        if not moved:
            idx += 1
            continue
        new_prev_text = _join_caption_units(remaining_prev)
        new_cue_text = _join_caption_units([*moved, *cue_units])
        if (
            visible_len(new_prev_text) < config.min_visual_len
            or visible_len(new_cue_text) < config.min_visual_len
            or visible_len(new_prev_text) > max_chars + 2
            or visible_len(new_cue_text) > max_chars + 2
        ):
            idx += 1
            continue

        prev_len = max(1, visible_len(prev.text))
        moved_len = max(1, visible_len(_join_caption_units(moved)))
        move_ms = int((prev.end_ms - prev.start_ms) * min(0.45, moved_len / prev_len))
        boundary = prev.end_ms - max(120, move_ms)
        boundary = max(boundary, prev.start_ms + config.min_event_ms)
        boundary = min(boundary, cue.end_ms - config.min_event_ms)
        if boundary <= prev.start_ms or boundary >= cue.end_ms:
            idx += 1
            continue

        out[idx - 1] = SubtitleCue(
            text=new_prev_text,
            start_ms=prev.start_ms,
            end_ms=boundary,
            reason=f"{prev.reason}+tail_orphan_rebalance",
            cps=_cps(new_prev_text, prev.start_ms, boundary),
            visual_context=prev.visual_context,
        )
        out[idx] = SubtitleCue(
            text=new_cue_text,
            start_ms=boundary,
            end_ms=cue.end_ms,
            reason=f"{cue.reason}+tail_orphan_rebalance",
            cps=_cps(new_cue_text, boundary, cue.end_ms),
            visual_context=cue.visual_context,
        )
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


def _stretch_short_cue_starts(
    cues: list[SubtitleCue],
    *,
    segment_start_ms: int,
    config: SubtitleSegmenterConfig,
) -> list[SubtitleCue]:
    """Borrow tiny leading gaps so near-minimum cues stay readable.

    Word boundaries are allowed to lead the actual spoken word by a few frames;
    this is preferable to flashing a 500ms final cue when the configured floor
    is 520ms. The function is intentionally conservative and never overlaps
    neighboring cues.
    """
    if not cues:
        return cues
    out = list(cues)
    for idx, cue in enumerate(out):
        duration = cue.end_ms - cue.start_ms
        if duration >= config.min_event_ms:
            continue
        prev_end = out[idx - 1].end_ms if idx > 0 else segment_start_ms
        available = max(0, cue.start_ms - prev_end)
        deficit = config.min_event_ms - duration
        shift = min(deficit, available, 180)
        if shift <= 0 and idx > 0:
            prev = out[idx - 1]
            prev_duration = prev.end_ms - prev.start_ms
            borrowable = max(0, prev_duration - config.min_event_ms)
            shift = min(deficit, borrowable, 180)
            if shift > 0:
                new_start = cue.start_ms - shift
                out[idx - 1] = SubtitleCue(
                    text=prev.text,
                    start_ms=prev.start_ms,
                    end_ms=new_start,
                    reason=f"{prev.reason}+readability_borrow",
                    cps=_cps(prev.text, prev.start_ms, new_start),
                    visual_context=prev.visual_context,
                )
                out[idx] = SubtitleCue(
                    text=cue.text,
                    start_ms=new_start,
                    end_ms=cue.end_ms,
                    reason=f"{cue.reason}+readability_lead",
                    cps=_cps(cue.text, new_start, cue.end_ms),
                    visual_context=cue.visual_context,
                )
            continue
        if shift <= 0:
            continue
        new_start = cue.start_ms - shift
        out[idx] = SubtitleCue(
            text=cue.text,
            start_ms=new_start,
            end_ms=cue.end_ms,
            reason=f"{cue.reason}+readability_lead",
            cps=_cps(cue.text, new_start, cue.end_ms),
            visual_context=cue.visual_context,
        )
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
    cues = _merge_too_short_cues(cues, config)
    cues = _rebalance_orphan_cues(cues, config)
    cues = _cap_overlong_cues(
        cues,
        segment_end_ms=segment_end_ms,
        config=config,
        visual_context=visual_context,
    )
    cues = _stretch_short_cue_starts(
        cues,
        segment_start_ms=segment_start_ms,
        config=config,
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
