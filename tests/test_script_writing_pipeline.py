from agents import script_editor, script_planner, screenwriter
from agents.hook_engineer import _clean_hook_text, _hook_edit_is_safe
from core.material_contract import bind_script_to_material, material_contract
from core.state import MaterialAsset, MaterialPack, PipiState, ResearchPack, Script, Segment, SourceItem, Topic


def test_script_planner_clean_plan_replaces_vague_hook_and_builds_storyline():
    topic = Topic(
        title="0507 AI 大事",
        angle="真正的信号是排行榜可信度被质疑",
        category="daily_digest",
        source_items=[SourceItem(source="blog", url="https://example.com/a", title="Arena study")],
    )
    state = PipiState(
        selected_topic=topic,
        research_pack=ResearchPack(
            topic_id=topic.topic_id,
            facts=[{"text": "研究分析了 52 个模型和 116 种语言", "url": "https://example.com/a"}],
            numbers=[{"label": "模型", "value": "52"}],
        ),
    )

    plan = script_planner._clean_plan({"core_conflict": "你猜怎么着！"}, state)

    assert "你猜怎么着" not in plan["core_conflict"]
    assert len(plan["storyline"]) >= 5
    assert plan["must_use_facts"]
    assert plan["source_map"][0]["fact_id"] == "fact_1"


def test_screenwriter_selects_specific_hook_over_vague_candidate():
    state = PipiState(
        target_length_seconds=75,
        script_plan={"core_conflict": "排行榜可能要塌了"},
    )
    weak = Script(
        topic_id="topic",
        title="弱稿",
        hook="你猜怎么着！",
        segments=[Segment(order=1, purpose="hook", text="你猜怎么着！")],
        outro="结束",
    )
    strong = Script(
        topic_id="topic",
        title="强稿",
        hook="AI排行榜要塌了！",
        segments=[
            Segment(order=1, purpose="hook", text="AI排行榜要塌了！", expected_comments=["真的假的？"]),
            Segment(order=2, purpose="setup", text="先说一个关键事实。"),
            Segment(order=3, purpose="opinion", text="我的判断是，这会改变大家看模型的方式。"),
        ],
        outro="下条继续拆。",
        estimated_duration=72,
    )

    selected, scored = screenwriter._select_best_script([weak, strong], state)

    assert selected is strong
    assert len(scored) == 2


def test_material_contract_preserves_video_clip_time_bounds(tmp_path):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    clip = MaterialAsset(
        kind="video_clip",
        provider="source:indexed",
        source_url="https://example.com/video",
        title="DeepSeek V4 scene",
        purpose="DeepSeek V4 open model benchmark",
        local_path=str(video),
        status="ready",
        metadata={
            "clip_key": "mat_video:7.00:12.00",
            "parent_asset_id": "mat_video",
            "start_seconds": 7.0,
            "end_seconds": 12.0,
            "source_scene_key": "mat_video:scene:1",
            "source_scene_index": 1,
            "scene_detector": "pyscenedetect_content",
        },
    )
    state = PipiState(material_pack=MaterialPack(topic_id="topic", assets=[clip]))

    contract = material_contract(state)
    unit = contract["units"][0]

    assert unit["clip_key"] == "mat_video:7.00:12.00"
    assert unit["start_seconds"] == 7.0
    assert unit["end_seconds"] == 12.0
    assert unit["source_scene_key"] == "mat_video:scene:1"


def test_material_contract_exposes_ready_visual_units(tmp_path):
    shot = tmp_path / "source.png"
    shot.write_bytes(b"png")
    state = PipiState(
        material_pack=MaterialPack(
            topic_id="topic",
            assets=[
                MaterialAsset(
                    kind="web_screenshot",
                    title="OncoAgent paper",
                    source_url="https://huggingface.co/oncoagent",
                    local_path=str(shot),
                    status="ready",
                    purpose="OncoAgent oncology clinical decision paper",
                )
            ],
        )
    )

    contract = material_contract(state)

    assert contract["unit_count"] == 1
    assert contract["units"][0]["visual_style"] == "screenshot"
    assert contract["units"][0]["source_url"] == "https://huggingface.co/oncoagent"


def test_bind_script_to_material_rewrites_unbacked_fact_segment(tmp_path):
    shot = tmp_path / "source.png"
    shot.write_bytes(b"png")
    state = PipiState(
        config={"writing": {"rewrite_unbacked_segments": True, "material_max_reuse_per_unit": 2}},
        material_pack=MaterialPack(
            topic_id="topic",
            assets=[
                MaterialAsset(
                    kind="web_screenshot",
                    title="OncoAgent paper",
                    source_url="https://huggingface.co/oncoagent",
                    local_path=str(shot),
                    status="ready",
                    purpose="OncoAgent oncology clinical decision paper",
                    description="OncoAgent 双层级多智能体框架用于肿瘤决策支持",
                )
            ],
        ),
    )
    script = Script(
        topic_id="topic",
        title="AI news",
        hook="今天看一个信号",
        segments=[
            Segment(order=1, purpose="setup", text="Meta 员工正在吐槽内部流程。", visual_style="screenshot"),
        ],
        outro="",
    )

    updated, report = bind_script_to_material(script, state)

    assert report["bound_segments"] == 1
    assert report["rewritten_segments"] == 1
    assert "OncoAgent" in updated.segments[0].text
    assert updated.segments[0].visual_style == "screenshot"
    assert "material_id=" in updated.segments[0].visual_hint


def test_material_contract_enriches_screenshot_with_article_title(tmp_path):
    shot = tmp_path / "latent.png"
    shot.write_bytes(b"png")
    url = "https://www.latent.space/p/ainews-anthropic-growing-10xyear"
    state = PipiState(
        material_pack=MaterialPack(
            topic_id="topic",
            assets=[
                MaterialAsset(kind="article", title="Anthropic growing 10x/year", source_url=url, status="ready"),
                MaterialAsset(kind="web_screenshot", title="latent.space", source_url=url, local_path=str(shot), status="ready"),
            ],
        ),
    )

    contract = material_contract(state)

    assert contract["units"][0]["title"] == "Anthropic growing 10x/year"
    assert "Anthropic" in contract["units"][0]["support_text"]


def test_material_contract_uses_purpose_when_screenshot_title_is_generic_host(tmp_path):
    shot = tmp_path / "youtube.png"
    shot.write_bytes(b"png")
    state = PipiState(
        material_pack=MaterialPack(
            topic_id="topic",
            assets=[
                MaterialAsset(
                    kind="article",
                    title="youtube.com",
                    source_url="https://www.youtube.com/watch?v=abc",
                    status="skipped",
                    description="视频平台页面不做正文抓取",
                ),
                MaterialAsset(
                    kind="web_screenshot",
                    title="youtube.com",
                    source_url="https://www.youtube.com/watch?v=abc",
                    local_path=str(shot),
                    status="ready",
                    purpose="OpenAI's ChatGPT 5.5 Instant: The Good, The Bad And The Insane",
                    description="OpenAI's ChatGPT 5.5 Instant: The Good, The Bad And The Insane",
                ),
            ],
        ),
    )

    contract = material_contract(state)

    assert contract["units"][0]["title"].startswith("OpenAI")
    assert "youtube.com" not in contract["units"][0]["title"]


def test_bind_specific_fact_prefers_source_screenshot_over_generic_broll(tmp_path):
    shot = tmp_path / "gowers.png"
    video = tmp_path / "ai-coding.webm"
    shot.write_bytes(b"png")
    video.write_bytes(b"video")
    state = PipiState(
        config={"writing": {"rewrite_unbacked_segments": True, "material_max_reuse_per_unit": 3}},
        material_pack=MaterialPack(
            topic_id="topic",
            assets=[
                MaterialAsset(
                    kind="web_screenshot",
                    title="gowers.wordpress.com",
                    source_url="https://gowers.wordpress.com/2026/05/08/a-recent-experience-with-chatgpt-5-5-pro/",
                    local_path=str(shot),
                    status="ready",
                    description="Timothy Gowers blog about ChatGPT 5.5 Pro math reasoning",
                ),
                MaterialAsset(
                    kind="open_video",
                    title="Free AI Coding Assistant setup guide",
                    source_url="https://commons.wikimedia.org/wiki/File:ai-coding.webm",
                    local_path=str(video),
                    status="ready",
                    metadata={"media_query": "AI coding assistant"},
                ),
            ],
        ),
    )
    script = Script(
        topic_id="topic",
        title="AI news",
        hook="",
        segments=[
            Segment(
                order=1,
                purpose="setup",
                text="菲尔兹奖得主 Timothy Gowers 说 ChatGPT 5.5 Pro 的数学推理让他震惊",
                visual_style="broll",
            )
        ],
        outro="",
    )

    updated, report = bind_script_to_material(script, state)

    assert report["bound_segments"] == 1
    assert updated.segments[0].visual_style == "screenshot"
    assert "gowers.wordpress.com" in updated.segments[0].visual_hint


def test_bind_non_data_fact_prefers_screenshot_over_animation(tmp_path):
    shot = tmp_path / "latent.png"
    shot.write_bytes(b"png")
    state = PipiState(
        config={"writing": {"rewrite_unbacked_segments": True, "material_max_reuse_per_unit": 3}},
        material_pack=MaterialPack(
            topic_id="topic",
            assets=[
                MaterialAsset(
                    kind="web_screenshot",
                    title="Latent Space Anthropic growing 10x/year",
                    source_url="https://latent.space/p/anthropic",
                    local_path=str(shot),
                    status="ready",
                    description="Anthropic growing 10x/year while other companies lay off workers",
                )
            ],
        ),
        research_pack=ResearchPack(
            topic_id="topic",
            animation_data=[
                {"title": "Anthropic vs 行业", "data": {"Anthropic": 10, "裁员": -10}},
            ],
        ),
    )
    script = Script(
        topic_id="topic",
        title="AI news",
        hook="",
        segments=[
            Segment(order=1, purpose="evidence", text="Anthropic 年增长 10 倍，而其他公司裁员超过 10%", visual_style="animation"),
        ],
        outro="",
    )

    updated, _report = bind_script_to_material(script, state)

    assert updated.segments[0].visual_style == "screenshot"
    assert "latent.space" in updated.segments[0].visual_hint


def test_screenwriter_keeps_valid_llm_script_even_when_short(monkeypatch):
    topic = Topic(
        title="0507 AI 大事",
        angle="AI 从炫技转向落地",
        category="daily_digest",
        source_items=[SourceItem(source="blog", url="https://example.com/a", title="AI workflow")],
    )
    state = PipiState(
        selected_topic=topic,
        research_pack=ResearchPack(
            topic_id=topic.topic_id,
            facts=[{"text": "AI 公司开始把模型放进真实业务流程", "url": "https://example.com/a"}],
        ),
        brand={
            "channel_name": "Pipi",
            "tagline": "AI 新闻短视频",
            "audience": {"core": 0.5, "middle": 0.3, "outer": 0.2},
            "content_formula": {"info": 0.45, "fun": 0.15, "opinion": 0.25, "utility": 0.15},
            "tone": ["清楚", "有观点"],
        },
        target_length_seconds=75,
        script_plan={"core_conflict": "AI 从演示转向落地"},
    )

    def fake_llm(**_kwargs):
        return (
            {
                "title": "短稿",
                "hook": "这不是发布会！",
                "segments": [
                    {
                        "order": 1,
                        "purpose": "hook",
                        "text": "这不是发布会！",
                        "estimated_duration": 3,
                    }
                ],
                "estimated_duration": 3,
            },
            None,
        )

    monkeypatch.setattr(screenwriter, "call_llm_json", fake_llm)

    updated = screenwriter.run(state)

    assert updated.final_script is not None
    assert len(updated.final_script.segments) == 1
    assert updated.final_script.title == "短稿"
    assert not any("LLM 脚本不达标" in err.message for err in updated.errors)


def test_script_editor_polishes_bad_phrases_and_replaces_empty_hook():
    script = Script(
        topic_id="topic",
        title="今天我们来聊聊 AI 圈炸了",
        hook="你猜怎么着！",
        segments=[
            Segment(order=1, purpose="hook", text="你猜怎么着！"),
            Segment(order=2, purpose="setup", text="据悉，OpenAI 今天发了新东西，。哦不对，反正差不多。"),
        ],
        outro="据了解，下条继续。",
    )

    polished, issues = script_editor._deterministic_polish(
        script,
        {"hook_candidates": ["AI排行榜可能要塌了"], "core_conflict": "AI排行榜可能要塌了"},
    )

    text = " ".join([polished.title, polished.hook, polished.outro, *(seg.text for seg in polished.segments)])
    assert "你猜怎么着" not in polished.hook
    assert "据悉" not in text
    assert "哦不对" not in text
    assert "，。" not in text
    assert "replaced_vague_hook" in issues


def test_script_editor_removes_repeated_real_source_leadins():
    cleaned = script_editor._clean_text(
        "先看真实来源：GPT 5.5 Arrives，DeepSeek V4 Drops，and the Compute War Intensifies"
    )

    assert "先看真实来源" not in cleaned
    assert "看这条真实来源" not in cleaned
    assert cleaned


def test_hook_engineer_clean_text_removes_bad_punctuation_after_edits():
    assert _clean_hook_text("记住，。据悉反正差不多。") == ""


def test_hook_engineer_rejects_correction_bait_edits():
    state = PipiState(
        research_pack=ResearchPack(
            topic_id="topic",
            facts=[{"text": "GPT-5.5 在代码测试上提升明显"}],
        )
    )
    seg = Segment(order=1, purpose="hook", text="GPT-5.5 这次真正变化是可靠性")

    ok, reason = _hook_edit_is_safe(
        {
            "action": "plant",
            "rationale": "故意把版本号说错一位，触发纠错欲",
            "before": seg.text,
            "after": "GPT-5.1 这次真正变化是可靠性",
        },
        seg,
        state,
    )

    assert not ok
    assert reason == "correction_bait"


def test_hook_engineer_rejects_unsupported_new_numbers():
    state = PipiState(
        research_pack=ResearchPack(
            topic_id="topic",
            facts=[{"text": "研究分析了 52 个模型"}],
        )
    )
    seg = Segment(order=1, purpose="hook", text="研究分析了 52 个模型")

    ok, reason = _hook_edit_is_safe(
        {
            "action": "amplify",
            "rationale": "数字更刺激",
            "before": seg.text,
            "after": "研究分析了 890000 次对比",
        },
        seg,
        state,
    )

    assert not ok
    assert reason.startswith("unsupported_fact_tokens")


def test_script_editor_softens_over_absolute_leaderboard_claims():
    assert script_editor._clean_text("所有排行榜都是误导。排行榜造假论文。") == "全球排行榜可能会误导。排行榜质疑论文"


def test_script_editor_preserves_english_spaces_and_repairs_source_titles():
    text = script_editor._clean_text(
        "先看这条真实来源：[AINews]Anthropicgrowing10x/yearwhileeveryoneelseislayingoff10oftheirworkforce"
    )

    assert text == "Anthropic在高增长，其他公司却在裁员"
    assert "先看这条真实来源" not in text
    assert "Anthropicgrowing" not in text
    assert "yearwhile" not in text


def test_script_editor_partial_segment_updates_do_not_drop_rest():
    script = Script(
        topic_id="topic",
        title="AI 新闻",
        hook="三条消息，一个信号！",
        segments=[
            Segment(order=1, purpose="hook", text="三条消息，一个信号！"),
            Segment(order=2, purpose="setup", text="第一条事实。"),
            Segment(order=3, purpose="takeaway", text="最后给判断。"),
        ],
        outro="评论区聊聊。",
        estimated_duration=30,
    )

    edited = script_editor._apply_editor_data(
        script,
        {"segments": [{"order": 1, "text": "真正变化来了！"}]},
    )

    assert len(edited.segments) == 3
    assert edited.segments[0].text == "真正变化来了！"
    assert edited.segments[1].text == "第一条事实。"
