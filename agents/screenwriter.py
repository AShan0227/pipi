"""Screenwriter - 写脚本（支持单人/双人）"""
from __future__ import annotations

import json

from agents._helpers import call_llm_json, load_prompt, render_brand_block
from core.state import PipiState, Script, Segment, Speaker


def run(state: PipiState) -> PipiState:
    if not state.selected_topic or not state.research_pack:
        return state

    if state.dialogue_mode == "duo":
        prompt_file = "screenwriter/dialogue_duo.md"
    else:
        prompt_file = "screenwriter/v1_basic.md"

    sys_prompt = render_brand_block(state.brand) + "\n\n" + load_prompt(prompt_file)

    topic = state.selected_topic
    pack = state.research_pack
    user_msg = f"""## 选题
{topic.title}
切入角度: {topic.angle}
为什么是今天: {topic.why_now}

## 信息包
事实: {json.dumps(pack.facts, ensure_ascii=False)}
金句: {json.dumps(pack.quotes, ensure_ascii=False)}
数据: {json.dumps(pack.numbers, ensure_ascii=False)}
背景: {pack.backstory}
关联八卦: {json.dumps(pack.related_drama, ensure_ascii=False)}
反方: {json.dumps(pack.counter_views, ensure_ascii=False)}

## 输出格式
- 目标时长: {state.target_length_seconds}s
- 横竖屏: {state.target_aspect}
- 模式: {state.dialogue_mode}

按 prompt 输出严格 JSON。
"""

    data, _ = call_llm_json(
        prompt=user_msg, system=sys_prompt,
        state=state, agent="screenwriter", tier="primary",
        max_tokens=8192, temperature=0.7,
    )

    segments = []
    valid_engines = {"code_video", "ai_gen", "broll", "clip_search",
                     "screen_capture", "reaction", "freeze_frame", "image_motion",
                     "screenshot", "animation"}
    for s in data.get("segments", []):
        speaker_str = s.get("speaker", "narrator")
        try:
            speaker = Speaker(speaker_str)
        except ValueError:
            speaker = Speaker.NARRATOR
        seg_data = {**s, "speaker": speaker}
        # 修正 visual_style 不在白名单的情况
        vs = seg_data.get("visual_style", "image_motion")
        if vs not in valid_engines:
            seg_data["visual_style"] = "image_motion"
        # 过滤未知字段
        seg_data = {k: v for k, v in seg_data.items() if k in Segment.model_fields}
        try:
            segments.append(Segment(**seg_data))
        except Exception as e:
            state.add_error(agent="screenwriter", severity="warning",
                            message=f"segment 解析失败 (skip): {e}")
            continue

    script = Script(
        topic_id=topic.topic_id,
        title=data.get("title", topic.title),
        hook=data.get("hook", ""),
        segments=segments,
        outro=data.get("outro", ""),
        estimated_duration=float(data.get("estimated_duration", 0.0)) or sum(
            s.estimated_duration for s in segments
        ),
        dialogue_mode=state.dialogue_mode,
        notes=data.get("notes", ""),
    )
    state.draft_script = script
    state.final_script = script  # 之后 hook_engineer 会更新

    state.add_decision(
        agent="screenwriter",
        decision_type="draft_script",
        chosen={
            "title": script.title,
            "duration": script.estimated_duration,
            "segments": len(segments),
            "mode": state.dialogue_mode,
        },
    )
    return state
