"""Publisher - 生成抖音文案/标签 + 调用平台发布 + KB 标记"""
from __future__ import annotations

from agents._helpers import call_llm_json, load_prompt, render_brand_block
from core.decision_trace import export_trace
from core.state import PipiState, PublishRecord
from publishing.douyin import upload as douyin_upload


def run(state: PipiState) -> PipiState:
    if not state.render_output or not state.final_script:
        return state

    sys_prompt = render_brand_block(state.brand) + "\n\n" + load_prompt("publisher/caption.md")
    user_msg = f"""## 视频
标题: {state.final_script.title}
钩子: {state.final_script.hook}
结尾: {state.final_script.outro}
时长: {state.render_output.duration}s

## 选题切入点
{state.selected_topic.angle if state.selected_topic else ''}

按 prompt 输出 JSON。
"""
    pkg, _ = call_llm_json(
        prompt=user_msg, system=sys_prompt,
        state=state, agent="publisher", tier="primary",
        max_tokens=2048, temperature=0.6,
    )

    auto = state.config.get("publishing", {}).get("auto_publish", False)

    for platform in state.target_platforms:
        rec = PublishRecord(platform=platform, status="draft" if not auto else "scheduled")
        if auto and platform == "douyin":
            try:
                result = douyin_upload(
                    video_path=state.render_output.video_path,
                    title=pkg.get("title", state.final_script.title),
                    description=pkg.get("description", ""),
                    hashtags=pkg.get("hashtags", []),
                    cover_text=pkg.get("cover_text", []),
                )
                rec.status = "published" if result.get("ok") else "failed"
                rec.platform_video_id = result.get("video_id")
                rec.platform_url = result.get("url")
                rec.error = result.get("error")
            except Exception as e:
                rec.status = "failed"
                rec.error = str(e)
        state.publish_records.append(rec)

    state.add_decision(
        agent="publisher",
        decision_type="publish_package",
        chosen=pkg,
    )

    # 导出 decision trace 给反馈层
    from pathlib import Path
    out_dir = Path(state.config.get("data_dir", "./data")) / "runs" / state.run_id
    export_trace(state, out_dir)

    # 标记 KB 已讲过此话题（去重用）
    try:
        from kb.store import get_store
        store = get_store()
        if state.selected_topic:
            store.mark_topic_used(
                run_id=state.run_id,
                topic_title=state.selected_topic.title,
                keywords=state.selected_topic.keywords or [],
                item_ids=[it.item_id for it in state.selected_topic.source_items],
            )
    except Exception as e:
        state.add_error(agent="publisher", severity="warning",
                        message=f"KB 标记失败: {e}")

    return state
