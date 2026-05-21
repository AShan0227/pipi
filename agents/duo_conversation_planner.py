"""Deterministic two-host conversation planner.

This agent turns an already written duo script into a program-level conversation
plan. It does not call an LLM and does not rewrite the script; the plan is an
explicit structure downstream agents can inspect instead of inferring intent from
speaker alternation alone.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from core.state import ConversationTurn, PipiState, Segment, Speaker

_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_.+-]{1,}|[\u4e00-\u9fff]{2,}|\d+(?:\.\d+)?")
_MATERIAL_ID_RE = re.compile(r"\b(?:material_id|asset_id)\s*=\s*([A-Za-z0-9_.:-]+)")
_ZH_QUESTION = chr(0xFF1F)
_STRIP_CHARS = " :,. " + "".join(chr(code) for code in (0xFF1A, 0xFF0C, 0x3002))

_FACT_PURPOSES = {"setup", "evidence", "main_info", "data", "reveal", "number", "metric"}
_QUESTION_PURPOSES = {"counter", "punchline", "cta", "outro"}
_COMMENTARY_PURPOSES = {"opinion", "takeaway", "utility", "analysis"}
_FACT_INTENTS = {"hook_answer", "fact", "evidence", "data", "source_check", "context"}
_STOP_WORDS = {
    "the", "and", "for", "with", "from", "this", "that",
    "今天", "这个", "一个", "我们", "他们", "新闻", "视频", "画面",
}


def _compact(text: object, limit: int = 96) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip(_STRIP_CHARS)[:limit]


def _turn_id(order: int, intent: str) -> str:
    safe_intent = re.sub(r"[^a-z0-9_]+", "_", (intent or "turn").lower()).strip("_")
    return f"turn_{order:02d}_{safe_intent or 'turn'}"


def _tokens(text: object) -> list[str]:
    raw = str(text or "").lower()
    return [token for token in (m.group(0) for m in _TOKEN_RE.finditer(raw)) if token not in _STOP_WORDS]


def _overlap_score(a: object, b: object) -> float:
    left = Counter(_tokens(a))
    right = Counter(_tokens(b))
    if not left or not right:
        return 0.0
    matched = set(left) & set(right)
    return sum(min(left[t], right[t]) for t in matched) / max(1.0, (sum(left.values()) * sum(right.values())) ** 0.5)


def _row_text(row: Any) -> str:
    if isinstance(row, dict):
        return _compact(row.get("text") or row.get("title") or row.get("claim") or row.get("summary") or row, 220)
    return _compact(row, 220)


def _number_text(row: Any) -> str:
    if isinstance(row, dict):
        label = _compact(row.get("label") or row.get("name") or row.get("title") or "number", 60)
        value = _compact(row.get("value") or row.get("target") or "", 40)
        unit = _compact(row.get("unit") or "", 20)
        return _compact(f"{label}: {value}{unit}", 160)
    return _compact(row, 160)


def _evidence_rows(state: PipiState) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    seen: set[str] = set()

    def add(evidence_id: object, text: object, url: object = "") -> None:
        eid = _compact(evidence_id, 80)
        body = _compact(text, 260)
        if not eid or not body or eid in seen:
            return
        seen.add(eid)
        rows.append({"evidence_id": eid, "text": body, "url": _compact(url, 180)})

    package = state.story_package or {}
    if isinstance(package, dict):
        for idx, row in enumerate(package.get("source_map") or [], start=1):
            if not isinstance(row, dict):
                continue
            add(row.get("fact_id") or f"fact_{idx}", row.get("text") or row.get("title"), row.get("url"))

    pack = state.research_pack
    if pack:
        for idx, row in enumerate(pack.facts, start=1):
            url = row.get("url") or row.get("source_url") if isinstance(row, dict) else ""
            add(f"fact_{idx}", _row_text(row), url)
        for idx, row in enumerate(pack.numbers, start=1):
            add(f"number_{idx}", _number_text(row))
        for idx, row in enumerate(pack.quotes, start=1):
            add(f"quote_{idx}", _row_text(row), row.get("url") if isinstance(row, dict) else "")
        for idx, row in enumerate(pack.counter_views, start=1):
            add(f"counter_{idx}", _row_text(row))

    topic = state.selected_topic
    if topic:
        for idx, item in enumerate(topic.source_items, start=1):
            add(f"source_{idx}", " ".join([item.title, item.summary or "", item.url]), item.url)

    return rows


def _matched_evidence_ids(
    segment: Segment | None,
    evidence_rows: list[dict[str, str]],
    *,
    fallback_index: int | None = None,
) -> list[str]:
    if not evidence_rows:
        return []
    if segment is None:
        return [evidence_rows[0]["evidence_id"]]

    query = " ".join([segment.text, segment.visual_hint, segment.purpose])
    scored = [
        (
            max(_overlap_score(query, row["text"]), _overlap_score(query, row["url"])),
            row["evidence_id"],
        )
        for row in evidence_rows
    ]
    scored.sort(reverse=True)
    if scored and scored[0][0] >= 0.04:
        return [scored[0][1]]
    if fallback_index is not None:
        return [evidence_rows[fallback_index % len(evidence_rows)]["evidence_id"]]
    return []


def _ids_from_matches(matches: object) -> list[str]:
    ids: list[str] = []
    if not isinstance(matches, list):
        return ids
    for row in matches:
        if not isinstance(row, dict):
            continue
        material_id = _compact(row.get("material_id") or row.get("asset_id"), 100)
        if material_id:
            ids.append(material_id)
    return ids


def _material_ids_for_segment(state: PipiState, segment: Segment | None) -> list[str]:
    if segment is None:
        return []
    ids: list[str] = []

    def add_many(values: list[str]) -> None:
        for value in values:
            if value and value not in ids:
                ids.append(value)

    add_many(_MATERIAL_ID_RE.findall(segment.visual_hint or ""))

    package = state.story_package or {}
    if isinstance(package, dict):
        for key in ("visual_needs", "scene_material_plan"):
            for row in package.get(key) or []:
                if not isinstance(row, dict):
                    continue
                same_segment = str(row.get("segment_id") or "") == segment.seg_id
                same_order = int(row.get("order") or -1) == segment.order
                if same_segment or same_order:
                    add_many(_ids_from_matches(row.get("matched_assets")))

    if state.material_pack:
        for asset in state.material_pack.assets:
            meta = asset.metadata or {}
            if str(meta.get("segment_id") or "") == segment.seg_id:
                add_many([asset.asset_id])

    return ids


def _looks_like_challenge(segment: Segment) -> bool:
    purpose = (segment.purpose or "").lower()
    text = segment.text or ""
    if purpose in _QUESTION_PURPOSES:
        return True
    return any(
        marker in text
        for marker in (_ZH_QUESTION, "?", "难道", "是不是", "凭什么", "真的吗", "问题是", "但别急", "高估", "质疑")
    )


def _looks_like_analogy(segment: Segment) -> bool:
    text = segment.text or ""
    return any(marker in text for marker in ("就像", "像是", "好比", "打个比方", "类比", "比喻", "翻译成人话"))


def _classify_segment(segment: Segment, index: int) -> tuple[Speaker, str, str, str]:
    purpose = (segment.purpose or "").lower()
    if index == 0:
        return Speaker.XIAO_PI, "hook_question", "curious_challenger", "curious"
    if index == 1:
        return Speaker.OLD_P, "hook_answer", "evidence_anchor", "steady"

    if purpose in _FACT_PURPOSES:
        intent = "data" if purpose in {"data", "number", "metric"} else "evidence" if purpose == "evidence" else "fact"
        return Speaker.OLD_P, intent, "evidence_anchor", "steady"
    if _looks_like_challenge(segment):
        return Speaker.XIAO_PI, "challenge", "skeptical_listener", "skeptical"
    if _looks_like_analogy(segment):
        return Speaker.XIAO_PI, "analogy", "translator", "playful"
    if purpose in _COMMENTARY_PURPOSES:
        intent = "takeaway" if purpose == "takeaway" else "judgment"
        return Speaker.OLD_P, intent, "editorial_judgment", "certain"
    if segment.speaker in {Speaker.OLD_P, Speaker.XIAO_PI}:
        return segment.speaker, "bridge", "host_bridge", "engaged"
    return (Speaker.XIAO_PI, "bridge", "host_bridge", "engaged") if index % 2 == 0 else (Speaker.OLD_P, "context", "evidence_anchor", "steady")


def _text_goal(state: PipiState, segment: Segment | None, intent: str) -> str:
    topic = state.selected_topic
    script = state.final_script
    topic_frame = _compact(
        (topic.angle if topic else "")
        or (topic.title if topic else "")
        or (script.title if script else "")
        or state.user_brief
        or "本期主题",
        80,
    )
    text = _compact(segment.text if segment else "", 110)

    if intent == "hook_question":
        hook = _compact((script.hook if script else "") or text or topic_frame, 72)
        return f"把开场钩子抛成问题, 引出老P回答: {hook}"
    if intent == "hook_answer":
        return f"回答小皮的问题, 并把主线钉在: {topic_frame}"
    if intent in {"fact", "evidence", "data", "source_check", "context"}:
        return f"交代可核验信息: {text or topic_frame}"
    if intent == "challenge":
        return f"替观众追问或质疑: {text or topic_frame}"
    if intent == "analogy":
        return f"用类比把信息翻译成人话: {text or topic_frame}"
    if intent in {"takeaway", "judgment"}:
        return f"收束观点和判断: {text or topic_frame}"
    return f"承接上下文并推进话题: {text or topic_frame}"


def _target_seconds(segment: Segment | None, fallback: float = 4.0) -> float:
    if segment and segment.estimated_duration > 0:
        return round(float(segment.estimated_duration), 2)
    text = segment.text if segment else ""
    if not text:
        return fallback
    return round(max(2.5, min(10.0, len(text) / 5.8)), 2)


def _other_speaker(speaker: Speaker) -> Speaker:
    return Speaker.XIAO_PI if speaker == Speaker.OLD_P else Speaker.OLD_P


def _run_break(before_speaker: Speaker) -> ConversationTurn:
    speaker = _other_speaker(before_speaker)
    if speaker == Speaker.XIAO_PI:
        intent = "challenge_bridge"
        stance = "skeptical_listener"
        emotion = "curious"
        text_goal = "用一句反问打断连续信息, 提醒老P解释这件事为什么重要。"
    else:
        intent = "grounding_bridge"
        stance = "evidence_anchor"
        emotion = "steady"
        text_goal = "用一句事实锚定小皮的质疑, 不展开新的事实点。"
    return ConversationTurn(
        turn_id="pending",
        order=0,
        speaker=speaker,
        intent=intent,
        stance=stance,
        text_goal=text_goal,
        emotion=emotion,
        target_seconds=2.5,
    )


def _limit_speaker_runs(turns: list[ConversationTurn]) -> list[ConversationTurn]:
    out: list[ConversationTurn] = []
    for turn in turns:
        if len(out) >= 2 and out[-1].speaker == out[-2].speaker == turn.speaker:
            out.append(_run_break(turn.speaker))
        out.append(turn)
    return out


def _has_three_speaker_run(turns: list[ConversationTurn]) -> bool:
    return any(
        first.speaker == second.speaker == third.speaker
        for first, second, third in zip(turns, turns[1:], turns[2:], strict=False)
    )


def _balance_speakers(turns: list[ConversationTurn]) -> list[ConversationTurn]:
    balanced = list(turns)
    for _ in range(max(0, len(turns) * 2)):
        counts = Counter(turn.speaker for turn in balanced)
        old_count = counts[Speaker.OLD_P]
        xiao_count = counts[Speaker.XIAO_PI]
        if abs(old_count - xiao_count) <= 1:
            return balanced
        surplus = Speaker.OLD_P if old_count > xiao_count else Speaker.XIAO_PI
        inserted = False
        for idx, turn in enumerate(balanced):
            if idx == 0:
                continue
            if turn.speaker != surplus:
                continue
            candidate = [*balanced[: idx + 1], _run_break(surplus), *balanced[idx + 1 :]]
            if _has_three_speaker_run(candidate):
                continue
            balanced = candidate
            inserted = True
            break
        if not inserted:
            return balanced
    return balanced


def _renumber_and_handoff(turns: list[ConversationTurn]) -> list[ConversationTurn]:
    for order, turn in enumerate(turns, start=1):
        turn.order = order
        turn.turn_id = _turn_id(order, turn.intent)
    for idx, turn in enumerate(turns):
        turn.handoff_to = turns[idx + 1].speaker if idx + 1 < len(turns) else None
    return turns


def build_conversation_plan(state: PipiState) -> list[ConversationTurn]:
    script = state.final_script
    if not script:
        return []

    evidence_rows = _evidence_rows(state)
    segments = sorted(script.segments, key=lambda seg: seg.order)
    turns: list[ConversationTurn] = []
    fact_fallback_index = 0

    for index, segment in enumerate(segments):
        speaker, intent, stance, emotion = _classify_segment(segment, index)
        needs_evidence = intent in _FACT_INTENTS
        evidence_ids = _matched_evidence_ids(
            segment,
            evidence_rows,
            fallback_index=fact_fallback_index if needs_evidence else None,
        )
        if needs_evidence:
            fact_fallback_index += 1
        turns.append(
            ConversationTurn(
                turn_id="pending",
                order=0,
                speaker=speaker,
                intent=intent,
                stance=stance,
                text_goal=_text_goal(state, segment, intent),
                evidence_ids=evidence_ids,
                material_ids=_material_ids_for_segment(state, segment),
                emotion=emotion,
                target_seconds=_target_seconds(segment),
            )
        )

    if len(turns) == 1:
        turns.append(
            ConversationTurn(
                turn_id="pending",
                order=0,
                speaker=Speaker.OLD_P,
                intent="hook_answer",
                stance="evidence_anchor",
                text_goal=_text_goal(state, None, "hook_answer"),
                evidence_ids=_matched_evidence_ids(None, evidence_rows),
                emotion="steady",
                target_seconds=4.5,
            )
        )

    return _renumber_and_handoff(_balance_speakers(_limit_speaker_runs(turns)))


def _maybe_save_plan(state: PipiState) -> None:
    data_dir = state.config.get("data_dir") if isinstance(state.config, dict) else None
    if not data_dir:
        return
    run_dir = state.to_run_dir(Path(data_dir))
    payload = [turn.model_dump(mode="json") for turn in state.conversation_plan]
    (run_dir / "conversation_plan.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def run(state: PipiState) -> PipiState:
    if state.dialogue_mode != "duo":
        return state
    if not state.final_script:
        return state

    turns = build_conversation_plan(state)
    state.conversation_plan = turns
    _maybe_save_plan(state)

    counts = Counter(turn.speaker.value for turn in turns)
    fact_turns = [turn for turn in turns if turn.intent in _FACT_INTENTS]
    state.add_decision(
        agent="duo_conversation_planner",
        decision_type="conversation_plan",
        chosen={
            "turns": len(turns),
            "speakers": dict(counts),
            "fact_turns": len(fact_turns),
            "fact_turns_with_evidence": sum(1 for turn in fact_turns if turn.evidence_ids),
            "placement": "after_screenwriter_before_script_editor",
        },
        rationale="screenwriter 后已经有 final_script, 可先把双人口播结构显式化; 不改脚本文案, 降低对现有改稿链路的影响。",
        confidence=0.82,
    )
    return state
