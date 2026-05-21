from agents import duo_conversation_planner
from core.state import ConversationTurn, PipiState, ResearchPack, Script, Segment, Speaker, Topic


def _script() -> Script:
    return Script(
        topic_id="topic_1",
        title="排行榜可信度被质疑",
        hook="AI排行榜真要塌了吗?",
        outro="评论区聊聊。",
        dialogue_mode="duo",
        segments=[
            Segment(
                seg_id="seg_hook",
                order=1,
                purpose="hook",
                text="AI排行榜真要塌了吗?",
                speaker=Speaker.OLD_P,
                estimated_duration=3,
            ),
            Segment(
                seg_id="seg_setup",
                order=2,
                purpose="setup",
                text="研究分析了 52 个模型和 116 种语言。",
                speaker=Speaker.XIAO_PI,
                estimated_duration=6,
                visual_hint="material_id=mat_paper; LLM leaderboard paper",
            ),
            Segment(
                seg_id="seg_evidence",
                order=3,
                purpose="evidence",
                text="证据是, 多语言结果和英文榜单的排名差异很大。",
                speaker=Speaker.XIAO_PI,
                estimated_duration=6,
                visual_hint="material_id=mat_chart; benchmark chart",
            ),
            Segment(
                seg_id="seg_counter",
                order=4,
                purpose="counter",
                text="但这是不是也可能被高估?",
                estimated_duration=4,
            ),
            Segment(
                seg_id="seg_analogy",
                order=5,
                purpose="explain",
                text="翻译成人话, 就像只拿一种考卷给全班排名。",
                estimated_duration=5,
            ),
            Segment(
                seg_id="seg_data",
                order=6,
                purpose="data",
                text="关键数字是 116 种语言, 不是只看英文。",
                estimated_duration=5,
            ),
            Segment(
                seg_id="seg_takeaway",
                order=7,
                purpose="takeaway",
                text="所以真正的问题不是谁第一, 而是榜单能不能代表真实使用。",
                estimated_duration=6,
            ),
            Segment(
                seg_id="seg_cta",
                order=8,
                purpose="cta",
                text="你还会相信模型排行榜吗?",
                estimated_duration=3,
            ),
        ],
    )


def _duo_state() -> PipiState:
    topic = Topic(
        topic_id="topic_1",
        title="LLM 排行榜可信度",
        angle="排行榜不能只看英文榜单",
        category="benchmark",
    )
    return PipiState(
        dialogue_mode="duo",
        selected_topic=topic,
        research_pack=ResearchPack(
            topic_id="topic_1",
            facts=[
                {"text": "研究分析了 52 个模型和 116 种语言。"},
                {"text": "多语言结果和英文榜单的排名差异很大。"},
            ],
            numbers=[{"label": "语言数量", "value": "116", "unit": "种"}],
        ),
        final_script=_script(),
    )


def test_conversation_turn_schema_has_required_fields():
    assert {
        "turn_id",
        "order",
        "speaker",
        "intent",
        "stance",
        "text_goal",
        "evidence_ids",
        "material_ids",
        "emotion",
        "target_seconds",
        "handoff_to",
    }.issubset(ConversationTurn.model_fields)


def test_duo_mode_generates_structured_conversation_plan():
    state = duo_conversation_planner.run(_duo_state())

    plan = state.conversation_plan

    assert len(plan) == 8
    assert plan[0].speaker == Speaker.XIAO_PI
    assert plan[0].intent == "hook_question"
    assert plan[1].speaker == Speaker.OLD_P
    assert plan[1].intent == "hook_answer"
    assert plan[1].evidence_ids
    assert "mat_paper" in plan[1].material_ids
    assert "mat_chart" in plan[2].material_ids
    assert plan[3].speaker == Speaker.XIAO_PI
    assert plan[3].intent == "challenge"
    assert plan[4].speaker == Speaker.XIAO_PI
    assert plan[4].intent == "analogy"
    assert plan[-1].handoff_to is None
    assert any(decision.agent == "duo_conversation_planner" for decision in state.decisions)


def test_duo_conversation_plan_speaker_balance_and_fact_ownership():
    state = duo_conversation_planner.run(_duo_state())
    plan = state.conversation_plan
    counts = {speaker: sum(1 for turn in plan if turn.speaker == speaker) for speaker in {Speaker.OLD_P, Speaker.XIAO_PI}}

    assert abs(counts[Speaker.OLD_P] - counts[Speaker.XIAO_PI]) <= 1
    for first, second, third in zip(plan, plan[1:], plan[2:], strict=False):
        assert not (first.speaker == second.speaker == third.speaker)

    fact_turns = [turn for turn in plan if turn.intent in {"hook_answer", "fact", "evidence", "data"}]
    assert fact_turns
    assert all(turn.speaker == Speaker.OLD_P for turn in fact_turns)
    assert all(turn.evidence_ids for turn in fact_turns)


def test_balance_bridges_do_not_break_opening_pair():
    script = Script(
        topic_id="topic_1",
        title="连续质疑",
        hook="这个结论靠谱吗?",
        outro="",
        dialogue_mode="duo",
        segments=[
            Segment(order=1, purpose="hook", text="这个结论靠谱吗?"),
            Segment(order=2, purpose="counter", text="但第一个问题是证据够不够?"),
            Segment(order=3, purpose="counter", text="第二个问题是样本是不是太窄?"),
            Segment(order=4, purpose="cta", text="你会怎么判断?"),
        ],
    )
    state = PipiState(
        dialogue_mode="duo",
        selected_topic=Topic(topic_id="topic_1", title="连续质疑", angle="先问清证据边界", category="analysis"),
        research_pack=ResearchPack(topic_id="topic_1", facts=[{"text": "证据边界需要先讲清楚。"}]),
        final_script=script,
    )

    updated = duo_conversation_planner.run(state)

    assert updated.conversation_plan[0].intent == "hook_question"
    assert updated.conversation_plan[0].speaker == Speaker.XIAO_PI
    assert updated.conversation_plan[1].intent == "hook_answer"
    assert updated.conversation_plan[1].speaker == Speaker.OLD_P


def test_single_mode_does_not_generate_conversation_plan():
    state = PipiState(dialogue_mode="single", final_script=_script())

    updated = duo_conversation_planner.run(state)

    assert updated.conversation_plan == []
    assert not any(decision.agent == "duo_conversation_planner" for decision in updated.decisions)
