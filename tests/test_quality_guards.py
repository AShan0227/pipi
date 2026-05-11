import json
from datetime import datetime, timezone

from core.quality_guards import (
    clean_script_text,
    clean_source_items,
    enforce_script_guards,
    enforce_storyboard_guards,
    ensure_research_visual_assets,
    shorten_hook_text,
)
from core.state import ResearchPack, Script, Segment, Shot, SourceItem, Speaker, Storyboard, Topic, TopicScore
from core.visual_spec import parse_visual_spec
from agents.researcher import _dict_items, _string_items


def test_clean_source_items_dedups_and_fills_blanks():
    published = datetime(2026, 5, 5, tzinfo=timezone.utc)
    items = [
        SourceItem(source="rss", url="https://example.com/a", title="A", summary="", published_at=published),
        SourceItem(source="rss", url="https://example.com/a", title="A duplicate", summary="dup", published_at=published),
        SourceItem(source="rss", url="", title="No URL", summary="", published_at=published),
    ]

    cleaned = clean_source_items(items)

    assert len(cleaned) == 2
    assert cleaned[0].summary == "A"
    assert cleaned[1].url.startswith("about:pipi-source/")
    assert cleaned[1].summary == "No URL"


def test_research_pack_gets_visual_targets_from_sources_and_numbers():
    item = SourceItem(
        source="official",
        url="https://example.com/news",
        title="Official AI news",
        summary="summary",
    )
    topic = Topic(
        title="AI news",
        angle="angle",
        category="news",
        source_items=[item],
        score=TopicScore(total=0.8),
    )
    pack = ResearchPack(
        topic_id=topic.topic_id,
        facts=[{"text": "Official fact", "url": item.url}],
        numbers=[{"label": "ARR", "value": "$500M+"}, {"label": "Agents", "value": "10"}],
    )

    guarded = ensure_research_visual_assets(pack, topic)

    assert guarded.screenshot_targets
    assert guarded.animation_data


def test_researcher_coerces_provider_shape_variants():
    assert _string_items([{"text": "反方观点"}, {"claim": "另一种看法"}]) == ["反方观点", "另一种看法"]
    assert _dict_items(["事实 A"]) == [{"text": "事实 A"}]


def test_script_guards_shorten_hook_and_exercise_duo():
    script = Script(
        topic_id="t",
        title="title",
        hook="昨天 AI 圈最重要的信号，不是又出了一个更聪明的模型，而是模型开始拿现实世界的入场券。",
        segments=[
            Segment(order=1, purpose="hook", text="昨天 AI 圈最重要的信号，不是又出了一个更聪明的模型，而是模型开始拿现实世界的入场券。"),
            Segment(order=2, purpose="setup", text="第二段信息"),
        ],
        outro="outro",
    )

    guarded = enforce_script_guards(script, "duo")

    assert len(guarded.hook) <= 24
    assert len({s.speaker for s in guarded.segments}) == 2
    assert guarded.segments[0].estimated_duration <= 3.0


def test_script_guards_rebalance_duo_when_editor_returns_narrator_block():
    script = Script(
        topic_id="t",
        title="title",
        hook="开头要短",
        segments=[
            Segment(order=1, purpose="hook", text="开头要短", speaker=Speaker.NARRATOR),
            Segment(order=2, purpose="setup", text="背景来了", speaker=Speaker.NARRATOR),
            Segment(order=3, purpose="evidence", text="证据来了", speaker=Speaker.NARRATOR),
            Segment(order=4, purpose="opinion", text="我的判断", speaker=Speaker.NARRATOR),
        ],
        outro="outro",
    )

    guarded = enforce_script_guards(script, "duo")

    assert Speaker.NARRATOR not in {seg.speaker for seg in guarded.segments}
    assert {Speaker.OLD_P, Speaker.XIAO_PI}.issubset({seg.speaker for seg in guarded.segments})
    assert all(
        not (
            guarded.segments[idx].speaker
            == guarded.segments[idx + 1].speaker
            == guarded.segments[idx + 2].speaker
        )
        for idx in range(len(guarded.segments) - 2)
    )


def test_script_guards_drop_editor_delete_marks():
    script = Script(
        topic_id="t",
        title="title",
        hook="开头",
        segments=[
            Segment(order=1, purpose="hook", text="开头"),
            Segment(order=2, purpose="evidence", text="（删除）"),
            Segment(order=3, purpose="opinion", text="这里才是真正要说的判断。"),
        ],
        outro="outro",
    )

    guarded = enforce_script_guards(script, "single")

    assert [segment.text for segment in guarded.segments] == ["开头！", "这里才是真正要说的判断"]
    assert [segment.order for segment in guarded.segments] == [1, 2]


def test_clean_script_text_removes_broken_punctuation_and_trailing_fragments():
    assert clean_script_text("但财报上，。") == ""
    assert clean_script_text("前面是完整判断。但财报上。") == "前面是完整判断"
    assert clean_script_text("机会在那里，。") == "机会在那里"
    assert "反正某个版本" not in clean_script_text("GPT-5.5发布——等等，我记得是GPT-5.1？反正某个版本")


def test_clean_script_text_removes_fetch_errors_from_public_copy():
    text = "但这条来源也提醒我们：Client error '403 Forbidden' for url 'https://example.com/paywall'"

    cleaned = clean_script_text(text)

    assert "Client error" not in cleaned
    assert "403" not in cleaned
    assert "Forbidden" not in cleaned


def test_script_guards_fit_to_target_after_hook_edits():
    script = Script(
        topic_id="t",
        title="title",
        hook="开头",
        segments=[
            Segment(order=1, purpose="hook", text="开头"),
            Segment(order=2, purpose="setup", text="这是一段很长的解释。" * 20),
            Segment(order=3, purpose="reveal", text="这里还有一段更长的反问和补充。" * 20),
        ],
        outro="outro",
    )

    guarded = enforce_script_guards(script, "single", target_length_seconds=30)

    assert guarded.estimated_duration <= 31.5
    assert len(guarded.segments[1].text) < 20 * len("这是一段很长的解释。")


def test_storyboard_guards_enforce_resolution_and_visual_mix():
    script = Script(
        topic_id="t",
        title="title",
        hook="AI 抢现实入场券了！",
        segments=[
            Segment(order=1, purpose="hook", text="AI 抢现实入场券了！"),
            Segment(order=2, purpose="setup", text="官方发布了安全测试协议。"),
            Segment(order=3, purpose="data", text="ARR 超过 500M，估值 11B。"),
        ],
        outro="outro",
    )
    pack = ResearchPack(
        topic_id="t",
        screenshot_targets=[{"url": "https://example.com/news", "purpose": "官方来源"}],
        animation_data=[{"chart": "bar", "data": {"ARR": 500, "Valuation": 11}}],
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        resolution=(720, 1280),
        shots=[
            Shot(segment_id=script.segments[0].seg_id, order=1, duration=2.0, visual_engine="code_video"),
            Shot(segment_id=script.segments[1].seg_id, order=2, duration=4.0, visual_engine="code_video"),
            Shot(segment_id=script.segments[2].seg_id, order=3, duration=4.0, visual_engine="code_video"),
        ],
    )

    guarded = enforce_storyboard_guards(storyboard, script, pack, (1080, 1920))
    engines = {shot.visual_engine for shot in guarded.shots}

    assert guarded.resolution == (1080, 1920)
    assert "animation" in engines
    assert len(engines) >= 3


def test_storyboard_guards_add_numeric_fact_animation_for_multi_fact_segment():
    script = Script(
        topic_id="t",
        title="title",
        hook="排行榜不一定可信。",
        segments=[
            Segment(order=1, purpose="evidence", text="这篇论文分析了89000次对比，覆盖116种语言和52个模型。"),
        ],
        outro="outro",
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        resolution=(1080, 1920),
        shots=[
            Shot(
                segment_id=script.segments[0].seg_id,
                order=1,
                duration=4.0,
                visual_engine="screenshot",
                visual_prompt="https://arxiv.org/abs/2605.06667",
            ),
            Shot(
                segment_id=script.segments[0].seg_id,
                order=2,
                duration=3.0,
                visual_engine="animation",
                visual_prompt=json.dumps({"chart": "counter", "target": 89000, "label": "比较数"}, ensure_ascii=False),
            ),
        ],
    )

    guarded = enforce_storyboard_guards(storyboard, script, None, (1080, 1920))
    fact_shot = next(
        shot
        for shot in guarded.shots
        if shot.visual_engine == "animation" and json.loads(shot.visual_prompt).get("chart") == "fact_grid"
    )
    payload = json.loads(fact_shot.visual_prompt)

    assert payload["chart"] == "fact_grid"
    assert {fact["label"] for fact in payload["facts"]} >= {"对比次数", "语言数", "模型数"}


def test_storyboard_guards_split_long_source_into_context_visual():
    script = Script(
        topic_id="t",
        title="title",
        hook="AI 抢现实入场券了！",
        segments=[
            Segment(order=1, purpose="reveal", text="OpenAI 和 Anthropic 相关企业服务公司，被报道在谈收购 AI 服务公司。"),
        ],
        outro="outro",
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        resolution=(1080, 1920),
        shots=[
            Shot(
                segment_id=script.segments[0].seg_id,
                order=1,
                duration=8.0,
                visual_engine="screenshot",
                visual_prompt="https://example.com/news official source",
                caption_overlay="企业服务并购",
            ),
        ],
    )

    guarded = enforce_storyboard_guards(storyboard, script, None, (1080, 1920))

    assert len(guarded.shots) == 2
    assert guarded.shots[0].visual_engine == "screenshot"
    assert guarded.shots[0].duration <= 3.0
    assert guarded.shots[1].visual_engine == "image_motion"
    assert "no text" in guarded.shots[1].visual_prompt
    assert round(sum(shot.duration for shot in guarded.shots), 2) == 8.0


def test_storyboard_guards_split_long_story_shots_into_beats():
    script = Script(
        topic_id="t",
        title="title",
        hook="AI 抢现实入场券了！",
        segments=[
            Segment(order=1, purpose="reveal", text="准入、场景、普及和体验，正在决定 AI 的下一条护城河。"),
        ],
        outro="outro",
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        resolution=(1080, 1920),
        shots=[
            Shot(
                segment_id=script.segments[0].seg_id,
                order=1,
                duration=10.0,
                visual_engine="code_video",
                visual_prompt="准入、场景、普及和体验，决定 AI 的下一条护城河",
                caption_overlay="护城河在流程里",
            ),
        ],
    )

    guarded = enforce_storyboard_guards(storyboard, script, None, (1080, 1920))

    assert len(guarded.shots) >= 2
    assert max(shot.duration for shot in guarded.shots) <= 5.2
    assert round(sum(shot.duration for shot in guarded.shots), 2) == 10.0
    assert all(parse_visual_spec(shot.visual_prompt) for shot in guarded.shots if shot.visual_engine == "code_video")
    assert sum(1 for shot in guarded.shots if shot.visual_engine == "code_video") == 0
    assert all(shot.caption_overlay == "" for shot in guarded.shots)


def test_storyboard_guards_do_not_turn_date_hook_into_animation():
    script = Script(
        topic_id="t",
        title="title",
        hook="5.05日AI新闻：监管！",
        segments=[
            Segment(order=1, purpose="hook", text="5.05日AI新闻：监管！"),
        ],
        outro="outro",
    )
    pack = ResearchPack(
        topic_id="t",
        animation_data=[{"chart": "bar", "title": "核心来源热度", "data": {"fallback": 1}}],
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        resolution=(1080, 1920),
        shots=[
            Shot(
                segment_id=script.segments[0].seg_id,
                order=1,
                duration=3.0,
                visual_engine="freeze_frame",
                visual_prompt="5.05日AI新闻：监管！",
                caption_overlay="AI监管",
            ),
        ],
    )

    guarded = enforce_storyboard_guards(storyboard, script, pack, (1080, 1920))

    assert guarded.shots[0].visual_engine == "image_motion"
    assert guarded.shots[0].caption_overlay == ""


def test_storyboard_guards_demote_text_impact_cards_to_no_text_visuals():
    script = Script(
        topic_id="t",
        title="title",
        hook="开头",
        segments=[
            Segment(order=1, purpose="outro", text="下次看到刷榜新闻，先问一句：这排名真的有意义吗？"),
            Segment(order=2, purpose="opinion", text="真正要看的是原始来源和评测方法。"),
        ],
        outro="outro",
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        resolution=(1080, 1920),
        shots=[
            Shot(
                segment_id=script.segments[0].seg_id,
                order=1,
                duration=3.0,
                visual_engine="freeze_frame",
                visual_prompt="large question mark on screen",
                caption_overlay="有意义吗？",
            ),
            Shot(
                segment_id=script.segments[1].seg_id,
                order=2,
                duration=3.0,
                visual_engine="reaction",
                visual_prompt="dramatic reaction",
                caption_overlay="重点来了",
            ),
        ],
    )

    guarded = enforce_storyboard_guards(storyboard, script, None, (1080, 1920))

    assert [shot.visual_engine for shot in guarded.shots] == ["image_motion", "image_motion"]
    assert all(shot.caption_overlay == "" for shot in guarded.shots)
    assert all("no text" in shot.visual_prompt for shot in guarded.shots)


def test_english_hook_gets_short_chinese_fallback():
    hook = shorten_hook_text("Agents can now create Cloudflare accounts, buy domains, and deploy")

    assert hook == "AI开始自己办事了！"


def test_chinese_hook_prefers_first_clause_for_three_second_overlay():
    hook = shorten_hook_text("今天AI圈炸了四件事，每一件都够你消化一周！")

    assert hook == "今天AI圈炸了四件事！"


def test_hook_rewriter_removes_date_prefix_and_keeps_real_conflict():
    hook = shorten_hook_text("5月9日AI大事：别只盯模型，AI正在变成基础设施")

    assert hook == "别盯模型，盯基础设施！"


def test_hook_rewriter_rejects_half_sentence_hook_fragments():
    hook = shorten_hook_text("真正吓人的不是")

    assert hook == "别只看热闹！"


def test_hook_rewriter_turns_growth_and_layoffs_into_pattern_interrupt():
    hook = shorten_hook_text("一边 10x 增长，一边 10%+ 裁员，AI行业正在分裂")

    assert hook == "AI一边暴涨一边裁员？"


def test_storyboard_guards_replace_long_english_hook_overlay():
    script = Script(
        topic_id="t",
        title="title",
        hook="Agents can now create Cloudflare accounts, buy domains, and deploy",
        segments=[
            Segment(
                order=1,
                purpose="hook",
                text="Agents can now create Cloudflare accounts, buy domains, and deploy",
            ),
        ],
        outro="outro",
    )
    storyboard = Storyboard(
        script_id=script.script_id,
        resolution=(1080, 1920),
        shots=[
            Shot(
                segment_id=script.segments[0].seg_id,
                order=1,
                duration=3.0,
                visual_engine="code_video",
                visual_prompt="Agents can now create Cloudflare accounts, buy domains, and deploy",
                caption_overlay="Agents can now create Cloudflare accounts, buy domains, and deploy",
            ),
        ],
    )

    guarded = enforce_storyboard_guards(storyboard, script, None, (1080, 1920))

    assert guarded.shots[0].visual_engine == "image_motion"
    assert guarded.shots[0].caption_overlay == ""
