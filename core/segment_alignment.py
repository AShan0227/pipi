"""Three-layer timing alignment for PIPI.

The production timeline has three distinct layers:

1. Segment: stable hand-off between writing, voice, visual and render.
2. ScriptActionUnit: 1-4 phrase/action beats inside a segment for material
   matching and shot timing.
3. Word: subtitle and lightweight keyword effects only.

This module builds the middle layer without forcing the rest of the pipeline to
cut at word-level granularity.
"""
from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

from core.state import PipiState, ScriptActionUnit, Segment, VoiceClip
from rendering.subtitle_segmenter import SubtitleCue, SubtitleSegmenterConfig, segment_subtitles, visible_len


TIMING_SOURCE_PRIORITY = {
    "tts_native": 1,
    "forced_alignment": 2,
    "asr_word_timestamps": 3,
    "duration_fallback": 4,
}

_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9.+-]{1,}|[\u4e00-\u9fff]{2,}|\d+(?:\.\d+)?[%％A-Za-z]*")
_STOP = {
    "今天", "这个", "那个", "一个", "我们", "他们", "但是", "所以", "然后", "因为",
    "the", "and", "for", "with", "from", "this", "that", "into", "video",
}


def _subtitle_cfg(state: PipiState) -> dict[str, Any]:
    output_cfg = ((state.config or {}).get("output", {}) or {})
    return dict(output_cfg.get("subtitles") or (state.config or {}).get("subtitles", {}) or {})


def _tts_pacing_cfg(state: PipiState | None) -> dict[str, Any]:
    cfg = dict((((state.config or {}) if state else {}).get("alignment", {}) or {}).get("tts_phrase_pacing", {}) or {})
    cfg.setdefault("enabled", True)
    cfg.setdefault("max_chars", 18)
    cfg.setdefault("min_text_chars", 14)
    return cfg


def _action_unit_cfg(state: PipiState) -> dict[str, Any]:
    cfg = dict(((state.config or {}).get("alignment", {}) or {}).get("action_units", {}) or {})
    subtitle_cfg = _subtitle_cfg(state)
    cfg.setdefault("enabled", True)
    cfg.setdefault("max_units_per_segment", 4)
    cfg.setdefault("max_chars", max(16, int(subtitle_cfg.get("max_chars") or 10) * 2))
    cfg.setdefault("pause_ms", int(subtitle_cfg.get("pause_ms") or 300))
    cfg.setdefault("min_event_ms", max(680, int(subtitle_cfg.get("min_event_ms") or 520)))
    cfg.setdefault("max_event_ms", max(2600, int(subtitle_cfg.get("max_event_ms") or 2200) + 1200))
    return cfg


def phrase_pace_tts_text(
    text: str,
    *,
    state: PipiState | None = None,
    target_language: str | None = None,
) -> str:
    """Insert light TTS pauses using the same caption chunker family.

    The text content is preserved; only comma-like pause marks are inserted so
    voice delivery, subtitle cues, and script action units agree on phrase
    boundaries before any ASR/forced alignment runs.
    """
    text = str(text or "").strip()
    if not text:
        return text
    cfg = _tts_pacing_cfg(state)
    if not cfg.get("enabled", True):
        return text
    compact_len = len(re.sub(r"\s+", "", text))
    if compact_len < int(cfg.get("min_text_chars", 14)):
        return text

    # Local import avoids a hard import cycle at module load time.
    from rendering.subtitle import _chunk_caption_text, _strip_caption_output_punctuation

    max_chars = max(8, int(cfg.get("max_chars") or 18))
    chunks = [
        _strip_caption_output_punctuation(chunk).strip()
        for chunk in _chunk_caption_text(text, max_len=max_chars)
    ]
    chunks = [chunk for chunk in chunks if chunk]
    if len(chunks) <= 1:
        return text
    english = str(target_language or "").lower() == "en"
    joiner = ", " if english else "，"
    paced = joiner.join(chunks)
    if english:
        paced = re.sub(r"\s+,", ",", paced)
        paced = re.sub(r",\s*,+", ", ", paced)
    else:
        paced = re.sub(r"，{2,}", "，", paced)
        protected_boundary_patterns = (
            (r"\b((?:[A-Z]\s+){1,6}[A-Z])，\s*((?:[A-Z]\s*){1,6})(?=\b|[\u4e00-\u9fff])", r"\1 \2"),
            (r"\b(Gemini|Claude|GPT|Qwen|DeepSeek|Llama|Mistral|Grok)，\s*(\d)", r"\1 \2"),
            (r"\b(Gemini|Claude|GPT|Qwen|DeepSeek|Llama|Mistral|Grok)\s+(\d(?:\.\d+)?)，\s*([A-Za-z])", r"\1 \2 \3"),
            (r"\b(flash)，\s*(preview)(?=$|[^A-Za-z])", r"\1 \2"),
            (r"G C P Vertex，\s*A I", "G C P Vertex A I"),
            (r"G C P，\s*Vertex A I", "G C P Vertex A I"),
            (r"Azure，\s*OpenAI", "Azure OpenAI"),
            (r"Google，\s*DeepMind", "Google DeepMind"),
            (r"Claude，\s*Code", "Claude Code"),
            (r"OpenAI，\s*SDK", "OpenAI SDK"),
            (r"GitHub，\s*trending", "GitHub trending"),
        )
        for pattern, replacement in protected_boundary_patterns:
            paced = re.sub(pattern, replacement, paced)
        paced = re.sub(r"(?<=[a-z0-9])(?=GitHub\s+trending\b)", " ", paced)
    return paced.strip("，, ")


def _gap_ms(state: PipiState) -> int:
    cfg = _subtitle_cfg(state)
    try:
        gap = float(cfg.get("inter_segment_gap_seconds", 0.08))
    except Exception:
        gap = 0.08
    return int(max(0.0, min(0.35, gap)) * 1000)


def _fallback_duration_ms(segment: Segment, voice: VoiceClip | None) -> int:
    if voice and voice.duration > 0:
        return max(300, int(float(voice.duration) * 1000))
    if segment.estimated_duration > 0:
        return max(300, int(float(segment.estimated_duration) * 1000))
    return max(1500, int(len(segment.text.strip()) / 4.5 * 1000))


def _timestamp_source(voice: VoiceClip | None, words: list[dict]) -> str:
    if not voice or not words:
        return "duration_fallback"
    explicit = str(getattr(voice, "word_timestamp_source", "") or "").strip()
    if explicit in TIMING_SOURCE_PRIORITY and explicit != "duration_fallback":
        return explicit
    backend = str(getattr(voice, "alignment_backend", "") or "").lower()
    if backend in {"edge_boundary", "azure_word_boundary", "tts_native"}:
        return "tts_native"
    if backend in {"whisperx", "forced_alignment"}:
        return "forced_alignment"
    return "asr_word_timestamps"


def _keywords(text: str, *, limit: int = 8) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for match in _TOKEN_RE.finditer(text or ""):
        token = match.group(0).strip()
        key = token.lower()
        if not token or key in _STOP or key in seen:
            continue
        if len(token) < 2 and not token.isdigit():
            continue
        seen.add(key)
        out.append(token)
        if len(out) >= limit:
            break
    return out


def _classify_purpose(segment: Segment, text: str, *, index: int, total: int) -> str:
    purpose = (segment.purpose or "").lower()
    lowered = (text or "").lower()
    if purpose == "hook" or index == 0 and purpose in {"hook", "opening"}:
        return "hook"
    if any(k in text for k in ("证据", "来源", "截图", "报告", "论文", "数据显示", "官方", "发布", "研究")):
        return "evidence"
    if re.search(r"\d+(?:\.\d+)?\s*(?:%|％|亿|万|美元|次|个|倍|B|M|K)", text or ""):
        return "data"
    if any(k in text for k in ("但是", "不过", "反而", "问题是", "风险", "争议", "别急")):
        return "counter"
    if any(k in text for k in ("所以", "结论", "真正", "关键", "我的判断", "最后", "记住")):
        return "takeaway"
    if purpose in {"setup", "evidence", "reveal", "counter", "opinion", "utility", "outro", "cta"}:
        return purpose
    if index == total - 1:
        return "takeaway"
    return "explain"


def _preferred_material_types(purpose: str) -> list[str]:
    if purpose == "hook":
        return ["semantic_clip", "video_clip", "web_screenshot", "open_video"]
    if purpose in {"evidence", "data"}:
        return ["web_screenshot", "semantic_clip", "video_clip", "animation_data"]
    if purpose in {"counter", "takeaway", "opinion"}:
        return ["semantic_clip", "web_screenshot", "motion_overlay"]
    return ["semantic_clip", "video_clip", "web_screenshot"]


def _visual_intent(purpose: str, text: str) -> str:
    if purpose == "hook":
        return "open with the strongest real source or moving evidence for this beat"
    if purpose == "evidence":
        return "show the source evidence first, then call out the exact point"
    if purpose == "data":
        return "show the source or a compact data overlay bound to the spoken number"
    if purpose == "counter":
        return "contrast the claim with a source detail or opposing visual"
    if purpose == "takeaway":
        return "use a clean real-material hold or restrained overlay for the conclusion"
    return f"match visual material to: {text[:60]}"


def _merge_cues_to_units(cues: list[SubtitleCue], *, max_units: int) -> list[list[SubtitleCue]]:
    if not cues:
        return []
    max_units = max(1, min(max_units, 4))
    if len(cues) <= max_units:
        return [[cue] for cue in cues]

    total_ms = max(1, cues[-1].end_ms - cues[0].start_ms)
    target_ms = max(700, int(total_ms / max_units))
    groups: list[list[SubtitleCue]] = []
    cur: list[SubtitleCue] = []
    for cue in cues:
        cur.append(cue)
        remaining_cues = len(cues) - sum(len(group) for group in groups) - len(cur)
        remaining_slots = max_units - len(groups) - 1
        cur_ms = cur[-1].end_ms - cur[0].start_ms
        cur_text = "".join(item.text for item in cur)
        should_cut = (
            remaining_slots > 0
            and remaining_cues >= remaining_slots
            and (cur_ms >= target_ms or visible_len(cur_text) >= 24)
        )
        if should_cut:
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)
    while len(groups) > max_units:
        # Merge the shortest neighboring group to keep the action layer coarse.
        idx = min(range(len(groups) - 1), key=lambda i: groups[i][-1].end_ms - groups[i][0].start_ms)
        groups[idx].extend(groups.pop(idx + 1))
    return groups


def _unit_from_group(
    *,
    segment: Segment,
    group: list[SubtitleCue],
    index: int,
    total: int,
    timing_source: str,
) -> ScriptActionUnit:
    text = " ".join(cue.text.strip() for cue in group if cue.text.strip())
    text = re.sub(r"\s+", " ", text).strip()
    start_ms = group[0].start_ms
    end_ms = group[-1].end_ms
    purpose = _classify_purpose(segment, text, index=index, total=total)
    relative_start = max(0, start_ms - group[0].start_ms + (group[0].start_ms - group[0].start_ms))
    # Recomputed by caller after segment_start is known.
    priority = TIMING_SOURCE_PRIORITY.get(timing_source, TIMING_SOURCE_PRIORITY["duration_fallback"])
    return ScriptActionUnit(
        unit_id=f"{segment.seg_id}:au_{index + 1}",
        segment_id=segment.seg_id,
        order=index + 1,
        purpose=purpose,
        text=text,
        keywords=_keywords(text),
        preferred_material_types=_preferred_material_types(purpose),
        visual_intent=_visual_intent(purpose, text),
        start_ms=start_ms,
        end_ms=end_ms,
        relative_start_ms=relative_start,
        relative_end_ms=relative_start + max(0, end_ms - start_ms),
        duration_ms=max(0, end_ms - start_ms),
        timing_source=timing_source,
        alignment_priority=priority,
        evidence_ids=list(segment.evidence_ids),
        material_ids=list(segment.material_ids),
        source_urls=list(segment.source_urls),
    )


def build_script_action_units(state: PipiState) -> list[ScriptActionUnit]:
    """Build phrase/action units for every script segment.

    If VoiceClip.word_timestamps are available, units inherit those timing
    windows. Otherwise the same semantic chunker falls back to weighted duration
    using the real TTS segment duration when present.
    """
    if not state.final_script:
        return []
    cfg = _action_unit_cfg(state)
    if not cfg.get("enabled", True):
        return []

    segmenter_cfg = SubtitleSegmenterConfig(
        max_chars=int(cfg["max_chars"]),
        pause_ms=int(cfg["pause_ms"]),
        min_event_ms=int(cfg["min_event_ms"]),
        max_event_ms=int(cfg["max_event_ms"]),
    )
    max_units = int(cfg["max_units_per_segment"])
    voice_by_segment = {clip.segment_id: clip for clip in state.voice_clips}
    gap_ms = _gap_ms(state)
    cursor_ms = 0
    units: list[ScriptActionUnit] = []
    segments = list(state.final_script.segments)
    for seg_index, segment in enumerate(segments):
        voice = voice_by_segment.get(segment.seg_id)
        duration_ms = _fallback_duration_ms(segment, voice)
        words = [dict(word) for word in (voice.word_timestamps if voice else [])]
        timing_source = _timestamp_source(voice, words)
        text = (
            getattr(voice, "subtitle_text", "") if voice else ""
        ) or (
            getattr(voice, "display_text", "") if voice else ""
        ) or segment.text
        cues = segment_subtitles(
            script_text=text,
            word_timestamps=words if timing_source != "duration_fallback" else [],
            segment_start_ms=cursor_ms,
            segment_duration_ms=duration_ms,
            config=segmenter_cfg,
            visual_context="default",
        )
        groups = _merge_cues_to_units(cues, max_units=max_units)
        for unit_index, group in enumerate(groups):
            unit = _unit_from_group(
                segment=segment,
                group=group,
                index=unit_index,
                total=len(groups),
                timing_source=timing_source,
            )
            unit.relative_start_ms = max(0, unit.start_ms - cursor_ms)
            unit.relative_end_ms = max(unit.relative_start_ms, unit.end_ms - cursor_ms)
            unit.duration_ms = max(0, unit.relative_end_ms - unit.relative_start_ms)
            units.append(unit)
        cursor_ms += duration_ms
        if seg_index < len(segments) - 1:
            cursor_ms += gap_ms
    return units


def action_units_by_segment(units: list[ScriptActionUnit]) -> dict[str, list[ScriptActionUnit]]:
    grouped: dict[str, list[ScriptActionUnit]] = defaultdict(list)
    for unit in sorted(units, key=lambda item: (item.segment_id, item.order)):
        grouped[unit.segment_id].append(unit)
    return dict(grouped)


def refresh_script_action_units(state: PipiState, *, stage: str = "pipeline", add_decision: bool = True) -> list[ScriptActionUnit]:
    units = build_script_action_units(state)
    state.action_units = units
    if state.story_package is not None:
        state.story_package["action_units"] = [unit.model_dump() for unit in units]
        state.story_package["action_unit_stage"] = stage
    if add_decision:
        source_counts: dict[str, int] = {}
        for unit in units:
            source_counts[unit.timing_source] = source_counts.get(unit.timing_source, 0) + 1
        state.add_decision(
            agent="alignment",
            decision_type="script_action_units",
            chosen={
                "stage": stage,
                "units": len(units),
                "segments": len({unit.segment_id for unit in units}),
                "timing_sources": source_counts,
                "max_units_per_segment": int(_action_unit_cfg(state).get("max_units_per_segment", 4)),
            },
            rationale="保留 segment 主骨架，把每段口播拆成 1-4 个动作单元；词级时间只用于字幕和轻动效。",
            confidence=0.82 if units else 0.2,
        )
    return units
