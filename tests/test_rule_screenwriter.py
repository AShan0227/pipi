from agents.rule_screenwriter import build_script_payload
from agents.podcastfy_screenwriter import build_script_payload as build_podcastfy_payload
from agents.fallbacks import fallback_json
from core.state import MaterialAsset, MaterialPack, PipiState, ResearchPack, SourceItem, Topic


def _state() -> PipiState:
    topic = Topic(
        title="2026-05-07 AI 大事汇总：ActCam、Scaling Trusted Access、AlphaEvolve",
        angle="真正的信号是 AI 从炫技转向落地和可信",
        category="daily_digest",
        source_items=[
            SourceItem(
                source="arxiv",
                url="http://arxiv.org/abs/2605.06667v1",
                title="ActCam: Zero-Shot Joint Camera and 3D Motion Control for Video Generation",
            ),
            SourceItem(
                source="openai",
                url="https://openai.com/index/gpt-5-5-with-trusted-access-for-cyber",
                title="Scaling Trusted Access for Cyber with GPT-5.5 and GPT-5.5-Cyber",
            ),
            SourceItem(
                source="deepmind",
                url="https://deepmind.google/blog/alphaevolve-impact/",
                title="AlphaEvolve: Gemini-powered coding agent scaling impact across fields",
            ),
        ],
    )
    return PipiState(
        target_length_seconds=75,
        selected_topic=topic,
        script_plan={
            "core_conflict": "表面是几条 AI 新闻，真正是落地和可信开始变重要",
            "hook_candidates": ["三条AI新闻，一个信号！"],
        },
        research_pack=ResearchPack(
            topic_id=topic.topic_id,
            facts=[
                {"text": "ActCam: Zero-Shot Joint Camera and 3D Motion Control for Video Generation", "url": "http://arxiv.org/abs/2605.06667v1"},
                {"text": "Scaling Trusted Access for Cyber with GPT-5.5 and GPT-5.5-Cyber", "url": "https://openai.com/index/gpt-5-5-with-trusted-access-for-cyber"},
                {"text": "AlphaEvolve: Gemini-powered coding agent scaling impact across fields", "url": "https://deepmind.google/blog/alphaevolve-impact/"},
            ],
        ),
    )


def test_rule_screenwriter_generates_watchable_chinese_fallback():
    payload = build_script_payload(_state())

    assert payload["hook"] == "AI落地开始拼信任！"
    assert len(payload["segments"]) >= 8
    assert payload["segments"][0]["text"] != "2026！"
    joined = " ".join(seg["text"] for seg in payload["segments"])
    assert "Zero-ShotJointCamera" not in joined
    assert "3D 动作控制" in joined
    assert "网络安全" in joined
    assert "Google DeepMind" in joined


def test_screenwriter_fallback_uses_rule_screenwriter():
    payload = fallback_json("screenwriter", _state(), RuntimeError("timeout"))

    assert payload["notes"].startswith("podcastfy_screenwriter delegated_to_rule")
    assert payload["segments"][0]["purpose"] == "hook"
    assert payload["segments"][0]["text"] == "AI落地开始拼信任！"


def test_podcastfy_screenwriter_builds_material_backed_spoken_script(tmp_path):
    state = _state()
    shot_1 = tmp_path / "anthropic.png"
    shot_2 = tmp_path / "meta.png"
    shot_1.write_bytes(b"png")
    shot_2.write_bytes(b"png")
    state.story_package = {
        "title": "AI行业最分裂的一天：Anthropic狂飙10倍，Meta员工却在痛苦",
        "core_conflict": "一边是 Anthropic 10x 增长，另一边是 Meta 员工因 AI 转型而痛苦",
    }
    state.material_pack = MaterialPack(
        topic_id=state.selected_topic.topic_id,
        assets=[
            MaterialAsset(
                kind="web_screenshot",
                title="Anthropic growing 10x/year",
                source_url="https://www.latent.space/p/ainews-anthropic-growing-10xyear",
                local_path=str(shot_1),
                status="ready",
                description="Anthropic growing 10x/year while AI companies compete for enterprise adoption",
            ),
            MaterialAsset(
                kind="web_screenshot",
                title="Meta's embrace of AI is making its employees miserable",
                source_url="https://news.ycombinator.com/item?id=1",
                local_path=str(shot_2),
                status="ready",
                description="Meta employees feel pressure from AI transformation and layoffs",
            ),
        ],
    )

    payload = build_podcastfy_payload(state, RuntimeError("timeout"))

    assert payload["notes"].startswith("podcastfy_screenwriter fallback")
    assert payload["hook"] == "AI行业分裂了！"
    assert len(payload["segments"]) >= 6
    joined = " ".join(seg["text"] for seg in payload["segments"])
    assert "Anthropic" in joined
    assert "Meta" in joined
    assert any("material_id=" in seg["visual_hint"] for seg in payload["segments"])


def test_podcastfy_screenwriter_expands_for_long_target(tmp_path):
    state = _state()
    state.target_length_seconds = 120
    assets = []
    for idx, title in enumerate(
        [
            "Anthropic growing 10x/year",
            "Meta employees feel AI pressure",
            "AlphaEvolve improves production systems",
            "ActCam camera and motion control",
            "AI safety benchmark update",
            "Healthcare AI agent launch",
        ],
        start=1,
    ):
        shot = tmp_path / f"source_{idx}.png"
        shot.write_bytes(b"png")
        assets.append(
            MaterialAsset(
                kind="web_screenshot",
                title=title,
                source_url=f"https://example.com/{idx}",
                local_path=str(shot),
                status="ready",
                description=f"{title} shows a concrete AI industry signal",
            )
        )
    state.material_pack = MaterialPack(topic_id=state.selected_topic.topic_id, assets=assets)

    payload = build_podcastfy_payload(state, RuntimeError("timeout"))

    assert len(payload["segments"]) >= 12
    assert payload["estimated_duration"] >= 100
    assert all(seg["visual_hint"].startswith("material_id=") for seg in payload["segments"][:10])


def test_podcastfy_screenwriter_does_not_narrate_youtube_domain(tmp_path):
    state = _state()
    state.target_length_seconds = 95
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    state.material_pack = MaterialPack(
        topic_id=state.selected_topic.topic_id,
        assets=[
            MaterialAsset(
                kind="open_video",
                title="OpenAI's ChatGPT 5.5 Instant: The Good, The Bad And The Insane",
                source_url="https://www.youtube.com/watch?v=abc",
                local_path=str(video),
                status="ready",
                description="OpenAI ChatGPT 5.5 Instant model release analysis",
            ),
            MaterialAsset(
                kind="web_screenshot",
                title="DeepSeek V4 AI Beats Billion Dollar Systems",
                source_url="https://example.com/deepseek-v4",
                local_path=str(tmp_path / "deepseek.png"),
                status="ready",
                description="DeepSeek V4 benchmark result",
            ),
        ],
    )
    (tmp_path / "deepseek.png").write_bytes(b"png")

    payload = build_podcastfy_payload(state, RuntimeError("timeout"))
    joined = " ".join(seg["text"] for seg in payload["segments"])

    assert "youtube.com" not in joined
    assert "example.com" not in joined
    assert "OpenAI" in joined
