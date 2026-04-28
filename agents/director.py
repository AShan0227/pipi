"""Director - 把脚本变分镜"""
from __future__ import annotations

import json

from agents._helpers import call_llm_json, load_prompt, render_brand_block
from core.state import PipiState, Shot, Storyboard


def run(state: PipiState) -> PipiState:
    if not state.final_script:
        return state

    script = state.final_script
    sys_prompt = render_brand_block(state.brand) + "\n\n" + load_prompt("director/storyboard.md")

    seg_dump = [{
        "seg_id": s.seg_id,
        "order": s.order,
        "purpose": s.purpose,
        "text": s.text,
        "speaker": s.speaker.value,
        "duration": s.estimated_duration,
        "visual_style_hint": s.visual_style,
        "visual_hint": s.visual_hint,
    } for s in script.segments]

    res = state.config.get("output", {}).get("default_resolution", {})
    target_res = res.get(state.target_aspect, [1080, 1920])

    # 视觉策划锚点（visual_treatment）
    treatment = state.brand.get("_visual_treatment") or {}
    treatment_block = ""
    if treatment:
        treatment_block = "\n## 🎨 视觉策划锚点（必须严格遵守）\n"
        treatment_block += f"调性: {treatment.get('tone')}\n"
        if treatment.get("color_palette"):
            treatment_block += f"色调: {json.dumps(treatment['color_palette'], ensure_ascii=False)}\n"
        scenes = treatment.get("scenes", [])
        if scenes:
            treatment_block += "\n### 可用场景锚点（image_motion / freeze_frame 必须从这里挑 scene_anchor_id）\n"
            for sc in scenes:
                treatment_block += f"- **{sc.get('id')}**: {sc.get('description')}\n"
                treatment_block += f"  image_motion_prompt: `{sc.get('image_motion_prompt')}`\n"
                treatment_block += f"  适用于: {', '.join(sc.get('use_cases', []))}\n"
        if treatment.get("motif"):
            m = treatment["motif"]
            treatment_block += f"\n### 重复 motif: {m.get('name')} - {m.get('description')}\n"
        if treatment.get("key_protagonist"):
            kp = treatment["key_protagonist"]
            treatment_block += f"\n### 主角: {kp.get('name')}（建议 clip_search query: \"{kp.get('youtube_query', '')}\"）\n"
        if treatment.get("rules"):
            treatment_block += "\n### 视觉规则:\n"
            for r in treatment["rules"]:
                treatment_block += f"- {r}\n"

    # 给 director 一个具体素材库（从 research_pack）
    pack = state.research_pack
    materials_block = ""
    if pack:
        if pack.screenshot_targets:
            materials_block += "\n### 可用截图 URL 列表（用 screenshot 引擎，把 URL 整段塞 visual_prompt）\n"
            for t in pack.screenshot_targets[:10]:
                materials_block += f"- {t.get('url')} | 用途：{t.get('purpose', '')}\n"
        if pack.clip_search_queries:
            materials_block += "\n### 可用片段查询（用 clip_search 引擎，visual_prompt = query）\n"
            for q in pack.clip_search_queries[:10]:
                materials_block += f"- {q.get('query')} | 用途：{q.get('purpose', '')}\n"
        if pack.animation_data:
            materials_block += "\n### 可用数据动画（用 animation 引擎，visual_prompt = JSON 字符串）\n"
            for a in pack.animation_data[:10]:
                materials_block += f"- {json.dumps(a, ensure_ascii=False)}\n"

    user_msg = f"""## 脚本
标题: {script.title}
模式: {state.dialogue_mode}
目标时长: {script.estimated_duration}s

## 段落
{json.dumps(seg_dump, ensure_ascii=False, indent=2)}
{treatment_block}
{materials_block}

## 输出规格
分辨率: {target_res}
横竖屏: {state.target_aspect}

按 prompt 给出 storyboard JSON。**特别注意**：
- 同一个 scene_anchor_id 至少**连续覆盖 2-3 段**（不要每段切一次场景）
- image_motion 的 visual_prompt **必须**复用对应 scene_anchor 的 image_motion_prompt（可加变体后缀如 wide angle / close up）
- 整片 scene_anchor 切换 ≤ 4 次
- 凡是段落讲数据 → 必须用 animation
- 凡是段落讲演讲/演示 → 必须用 clip_search（用 treatment 的 protagonist 实体名）
- 凡是段落讲推文/论文/新闻 → 必须用 screenshot（从 materials 里挑）
- code_video / freeze_frame / reaction 加起来 ≤ 3 个
"""

    sb_data, _ = call_llm_json(
        prompt=user_msg, system=sys_prompt,
        state=state, agent="director", tier="primary",
        max_tokens=8192, temperature=0.5,
    )

    valid_engines = {"code_video", "ai_gen", "broll", "clip_search",
                     "screen_capture", "reaction", "freeze_frame", "image_motion",
                     "screenshot", "animation"}
    shots: list[Shot] = []
    for sh in sb_data.get("shots", []):
        # 校正 visual_engine
        if sh.get("visual_engine") not in valid_engines:
            sh["visual_engine"] = "image_motion"
        # caption_overlay 长度限制
        cap = (sh.get("caption_overlay") or "").strip()
        if len(cap) > 14:
            sh["caption_overlay"] = cap[:12]
        keep = {k: v for k, v in sh.items() if k in Shot.model_fields}
        try:
            shots.append(Shot(**keep))
        except Exception as e:
            state.add_error(agent="director", severity="warning",
                            message=f"shot 解析失败 (skip): {e}")
            continue

    sb = Storyboard(
        script_id=script.script_id,
        aspect=sb_data.get("aspect", state.target_aspect),
        resolution=tuple(sb_data.get("resolution", target_res)),
        fps=int(sb_data.get("fps", 30)),
        shots=shots,
    )
    state.storyboard = sb
    state.add_decision(
        agent="director",
        decision_type="storyboard",
        chosen={"shots": len(shots), "duration": sum(sh.duration for sh in shots)},
    )
    return state
