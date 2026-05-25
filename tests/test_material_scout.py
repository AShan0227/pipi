from pathlib import Path

from PIL import Image, ImageDraw

from agents import material_scout
from core.state import MaterialAsset, PipiState, ResearchPack, SourceItem, Topic, TopicScore


def test_material_scout_builds_material_pack_and_enriches_research_pack(tmp_path, monkeypatch):
    item = SourceItem(
        source="official",
        url="https://openai.com/news/demo",
        title="OpenAI launches a new agent demo",
        summary="summary",
    )
    topic = Topic(
        title="OpenAI agent demo",
        angle="why it matters",
        category="demo",
        source_items=[item],
        score=TopicScore(total=0.9),
        keywords=["OpenAI", "agent"],
    )
    state = PipiState(
        config={
            "data_dir": str(tmp_path / "data"),
            "cache_dir": str(tmp_path / "cache"),
            "material_scout": {
                "enabled": True,
                "fetch_articles": True,
                "prefetch_screenshots": True,
                "open_media": True,
                "stock_video_search": True,
                "max_source_urls": 3,
                "max_open_media": 2,
            },
        },
        selected_topic=topic,
        research_pack=ResearchPack(
            topic_id=topic.topic_id,
            facts=[{"text": "Official fact", "url": item.url}],
            clip_search_queries=[{"query": "OpenAI agent demo keynote", "purpose": "官方演示"}],
        ),
    )

    article_file = tmp_path / "article.md"
    article_file.write_text("# Cached article\n\nbody", encoding="utf-8")
    screenshot_file = tmp_path / "shot.png"
    screenshot_file.write_bytes(b"png")

    monkeypatch.setattr(
        material_scout,
        "_fetch_article_asset",
        lambda url, purpose, out_dir: MaterialAsset(
            kind="article",
            provider="trafilatura",
            source_url=url,
            title="Cached article",
            description="body",
            purpose=purpose,
            local_path=str(article_file),
            status="ready",
        ),
    )
    monkeypatch.setattr(
        material_scout,
        "_warm_screenshot_asset",
        lambda url, purpose, state: MaterialAsset(
            kind="web_screenshot",
            provider="playwright",
            source_url=url,
            title="example.com",
            description=purpose,
            purpose=purpose,
            local_path=str(screenshot_file),
            status="ready",
        ),
    )
    monkeypatch.setattr(
        material_scout,
        "_open_media_assets",
        lambda query, count: [
            MaterialAsset(
                kind="open_image",
                provider="wikimedia",
                source_url="https://upload.wikimedia.org/example.jpg",
                title="Open license image",
                purpose="开放许可素材",
                status="candidate",
                license="CC BY-SA",
            )
        ],
    )
    monkeypatch.setattr(material_scout, "_stock_video_assets", lambda query, count: [])
    monkeypatch.setattr(
        material_scout,
        "_probe_video_query",
        lambda query, timeout=20: ("ready", [{"title": "demo", "url": "https://youtube.com/watch?v=abc"}]),
    )

    updated = material_scout.run(state)

    assert updated.material_pack is not None
    assert {a.kind for a in updated.material_pack.assets} >= {"article", "web_screenshot", "open_image", "video_query"}
    assert any(a.status == "ready" for a in updated.material_pack.assets)
    assert any(t.get("url") == item.url for t in updated.research_pack.screenshot_targets)
    assert any(t.get("url", "").endswith("example.jpg") for t in updated.research_pack.screenshot_targets)
    assert any(q.get("query") == "OpenAI agent demo keynote" for q in updated.research_pack.clip_search_queries)
    assert (Path(state.config["data_dir"]) / "runs" / updated.run_id / "materials" / "material_pack.json").exists()
    assert any(d.agent == "material_scout" for d in updated.decisions)


def test_fetch_article_skips_video_platform_pages(tmp_path):
    asset = material_scout._fetch_article_asset(
        "https://www.youtube.com/watch?v=abc123",
        "公开视频候选",
        tmp_path,
    )

    assert asset.status == "skipped"
    assert asset.provider == "video_page"
    assert asset.metadata["skip_reason"] == "video_platform_page"


def test_material_scout_rewrites_openyak_to_visual_ai_queries():
    item = SourceItem(
        source="github_trending",
        url="https://github.com/openyak/openyak",
        title="OpenYak local AI agent",
        summary="coding assistant",
    )
    topic = Topic(
        title="openyak/openyak local AI agent",
        angle="AI coding assistant",
        category="github",
        source_items=[item],
        score=TopicScore(total=0.8),
        keywords=["OpenYak", "AI", "agent", "terminal"],
    )
    state = PipiState(selected_topic=topic, research_pack=ResearchPack(topic_id=topic.topic_id))

    queries = material_scout._media_queries(state)

    assert "AI coding assistant" in queries
    assert "OpenYak" not in queries[:3]


def test_material_scout_media_query_rows_prioritize_specific_sources():
    item = SourceItem(
        source="arxiv",
        url="https://arxiv.org/abs/2605.06667",
        title="ActCam: Zero-Shot Camera and 3D Motion Control for Video Generation",
        summary="A research paper about camera control.",
    )
    topic = Topic(
        title="AI video generation papers",
        angle="ActCam and MoE changes",
        category="research",
        source_items=[item],
        score=TopicScore(total=0.8),
        keywords=["ActCam", "UniPool", "MoE"],
    )
    state = PipiState(selected_topic=topic, research_pack=ResearchPack(topic_id=topic.topic_id))

    rows = material_scout._media_query_rows(state)

    assert rows[0]["specificity"] >= rows[-1]["specificity"]
    assert any("ActCam" in row["query"] for row in rows[:3])
    assert all(row["query"].lower() not in {"zero-shot", "joint"} for row in rows)


def test_media_query_cleaner_removes_urls_html_and_visual_directions():
    query = material_scout._clean_media_query_for_search(
        '显示Gowers博客页面，高亮627 points，快速切换模型logo <p>Article URL: '
        '<a href="https://gowers.wordpress.com/post">https://gowers.wordpress.com</a>'
    )

    assert "https" not in query
    assert "<" not in query
    assert "显示" not in query
    assert "高亮" not in query
    assert "Gowers" in query
    assert "627" not in query


def test_media_query_cleaner_removes_video_search_noise():
    query = material_scout._clean_media_query_for_search(
        "DeepSeek V4 open model benchmark 48077126 filetype:video 00"
    )

    assert "filetype" not in query.lower()
    assert "video" not in query.lower()
    assert "48077126" not in query
    assert "00" not in query.split()


def test_media_query_cleaner_prefers_entities_over_full_script_sentence():
    query = material_scout._clean_media_query_for_search(
        "先说数字 Anthropic 去年营收涨了 10 倍。而同一时间，其他 AI 公司平均裁员超过 10%",
        80,
    )

    assert query == "Anthropic Claude AI growth revenue Anthropic AI 10倍 10%"
    assert "先说数字" not in query
    assert "其他 AI 公司平均裁员" not in query


def test_material_scout_query_rows_include_scene_material_plan_first():
    state = PipiState(
        story_package={
            "scene_material_plan": [
                {
                    "segment_id": "seg_1",
                    "role": "evidence_beat",
                    "semantic_query": "Anthropic revenue growth",
                    "search_terms": ["Anthropic Claude AI growth revenue", "Meta AI employee morale"],
                }
            ]
        }
    )

    rows = material_scout._segment_media_query_rows(state)

    assert rows[0]["source"] == "scene_material_plan:seg_1"
    assert rows[0]["query"].startswith("Anthropic Claude AI growth revenue")
    assert any(row["query"].startswith("Meta AI Llama employee morale") for row in rows)


def test_open_media_filter_requires_named_entity_match():
    relevant = MaterialAsset(
        kind="open_image",
        provider="wikimedia",
        source_url="https://upload.wikimedia.org/actcam-demo.png",
        title="ActCam demo frame",
        status="candidate",
    )
    noisy = MaterialAsset(
        kind="open_image",
        provider="wikimedia",
        source_url="https://upload.wikimedia.org/big-shot.jpg",
        title="Big Shot Strat.jpg",
        status="candidate",
    )

    filtered = material_scout._filter_open_media_assets(
        "ActCam: Zero-Shot Joint Camera and 3D Motion Control for Video Generation",
        [noisy, relevant],
    )

    assert [asset.title for asset in filtered] == ["ActCam demo frame"]
    assert filtered[0].metadata["query_entities"] == ["actcam"]


def test_open_media_filter_rejects_generic_video_for_specific_entity():
    generic = MaterialAsset(
        kind="open_video",
        provider="wikimedia",
        source_url="https://upload.wikimedia.org/cline-demo.webm",
        title="Free AI coding assistant Cline demo",
        status="candidate",
        mime_type="video/webm",
    )
    relevant = MaterialAsset(
        kind="open_video",
        provider="wikimedia",
        source_url="https://upload.wikimedia.org/actcam-demo.webm",
        title="ActCam demo video",
        status="candidate",
        mime_type="video/webm",
    )

    filtered = material_scout._filter_open_media_assets(
        "ActCam Zero-Shot Camera and 3D Motion Control",
        [generic, relevant],
    )

    assert [asset.title for asset in filtered] == ["ActCam demo video"]
    assert filtered[0].metadata["query_hard_entities"] == ["actcam"]


def test_video_query_precheck_keeps_query_candidate_separate_from_ready_material(monkeypatch):
    item = SourceItem(
        source="official",
        url="https://example.com/ai",
        title="AI agent demo",
        summary="AI",
    )
    topic = Topic(
        title="AI agent demo",
        angle="demo",
        category="demo",
        source_items=[item],
        score=TopicScore(total=0.8),
    )
    state = PipiState(
        selected_topic=topic,
        research_pack=ResearchPack(
            topic_id=topic.topic_id,
            clip_search_queries=[{"query": "OpenAI agent demo keynote", "purpose": "演示"}],
        ),
    )
    monkeypatch.setattr(
        material_scout,
        "_probe_video_query",
        lambda query, timeout=20: (
            "ready",
            [{"title": "OpenAI agent demo keynote", "url": "https://youtube.com/watch?v=1"}],
        ),
    )

    assets = material_scout._video_queries(state, 2, precheck=True)
    material_scout._sync_research_pack(state, assets)

    assert assets[0].status == "candidate"
    assert assets[0].source_url.startswith("https://www.youtube.com/results?search_query=")
    assert assets[0].metadata["candidates"]
    assert assets[0].metadata["precheck_status"] == "ready"
    assert assets[0].metadata["ready_material"] is False
    assert any(q.get("query") == "OpenAI agent demo keynote" for q in state.research_pack.clip_search_queries)


def test_materialize_video_query_assets_downloads_relevant_candidate(tmp_path, monkeypatch):
    video_query = MaterialAsset(
        kind="video_query",
        provider="yt-dlp:prechecked-query",
        source_url="https://www.youtube.com/results?search_query=OpenAI",
        title="OpenAI agent demo keynote",
        status="candidate",
        metadata={
            "query": "OpenAI agent demo keynote",
            "candidates": [
                {
                    "title": "OpenAI agent demo keynote",
                    "url": "https://www.youtube.com/watch?v=abc",
                    "relevance_score": 0.9,
                }
            ],
        },
    )

    def fake_download(query, candidate, videos_dir, max_mb=120, timeout=240):
        local = videos_dir / "candidate.mp4"
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(b"video")
        return MaterialAsset(
            kind="open_video",
            provider="yt-dlp:query-candidate",
            source_url=candidate["url"],
            title=candidate["title"],
            local_path=str(local),
            status="ready",
            metadata={"query": query, "rights_note": "public_video_candidate_verify_before_publish"},
        )

    monkeypatch.setattr(material_scout, "_download_video_query_candidate_asset", fake_download)

    assets = material_scout._materialize_video_query_assets(
        [video_query],
        tmp_path / "videos",
        max_downloads=1,
    )

    assert len(assets) == 1
    assert assets[0].kind == "open_video"
    assert assets[0].status == "ready"
    assert assets[0].local_path
    assert assets[0].metadata["rights_note"] == "public_video_candidate_verify_before_publish"


def test_youtube_data_api_candidates_are_preferred_before_ytdlp(tmp_path, monkeypatch):
    item = SourceItem(
        source="official",
        url="https://example.com/ai",
        title="OpenAI agent demo",
        summary="AI",
    )
    topic = Topic(
        title="OpenAI agent demo",
        angle="demo",
        category="demo",
        source_items=[item],
        score=TopicScore(total=0.8),
    )
    state = PipiState(selected_topic=topic, research_pack=ResearchPack(topic_id=topic.topic_id))
    monkeypatch.setattr(
        material_scout,
        "search_creative_commons_videos",
        lambda query, count=3, timeout=20: [
            {
                "title": "OpenAI agent demo CC",
                "url": "https://www.youtube.com/watch?v=cc",
                "channel": "Official-ish",
                "license": "creativeCommon",
            }
        ],
    )

    assets = material_scout._youtube_cc_video_queries(
        state,
        1,
        cache_dir=tmp_path / "cache",
        rate_config={"youtube_data_min_interval_seconds": 0},
    )

    assert assets[0].provider == "youtube-data-api:creative-common"
    assert assets[0].metadata["youtube_filter"]["videoLicense"] == "creativeCommon"
    assert assets[0].metadata["candidates"][0]["url"] == "https://www.youtube.com/watch?v=cc"


def test_platform_reference_assets_keep_douyin_out_of_publish_mainline():
    item = SourceItem(
        source="douyin",
        url="https://v.douyin.com/example/",
        title="参考视频",
        summary="只做风格参考",
    )
    topic = Topic(title="参考视频", angle="style", category="reference", source_items=[item], score=TopicScore(total=0.1))
    state = PipiState(selected_topic=topic, research_pack=ResearchPack(topic_id=topic.topic_id))

    assets = material_scout._platform_reference_assets(state)

    assert assets[0].provider == "douyin:reference"
    assert assets[0].metadata["reference_only"] is True


def test_video_query_filter_rejects_instructional_candidate_for_news_query():
    candidates = material_scout._filter_video_query_candidates(
        "carousel website AI chatbot",
        [
            {
                "title": "How To Make Carousel With Gemini AI (FAST & EASY) | NO Yapping",
                "url": "https://www.youtube.com/watch?v=tutorial",
            },
            {
                "title": "All my clients wanted a carousel, now it's an AI chatbot",
                "url": "https://www.youtube.com/watch?v=news",
            },
        ],
    )

    assert [row["url"] for row in candidates] == ["https://www.youtube.com/watch?v=news"]


def test_video_query_filter_keeps_strong_entity_news_candidate():
    candidates = material_scout._filter_video_query_candidates(
        "Anthropic Claude AI growth revenue",
        [
            {
                "title": "Why the OpenAI and Anthropic rivalry is heating up",
                "url": "https://www.youtube.com/watch?v=anthropic",
            }
        ],
    )

    assert candidates
    assert candidates[0]["relevance_score"] > 0


def test_open_media_assets_use_shared_cache_and_rate_limit(tmp_path, monkeypatch):
    calls = {"wikimedia": 0, "openverse": 0}

    def fake_wikimedia(query, count):
        calls["wikimedia"] += 1
        return [
            {
                "provider": "wikimedia",
                "url": "https://upload.wikimedia.org/actcam-demo.jpg",
                "title": "ActCam demo",
                "mime_type": "image/jpeg",
                "metadata": {},
            }
        ]

    def fake_openverse(query, count, media_type):
        calls["openverse"] += 1
        return []

    monkeypatch.setattr(material_scout, "search_wikimedia", fake_wikimedia)
    monkeypatch.setattr(material_scout, "search_openverse", fake_openverse)

    first = material_scout._open_media_assets(
        "ActCam demo",
        1,
        cache_dir=tmp_path / "cache",
        rate_config={"wikimedia_min_interval_seconds": 0, "openverse_min_interval_seconds": 0},
    )
    second = material_scout._open_media_assets(
        "ActCam demo",
        1,
        cache_dir=tmp_path / "cache",
        rate_config={"wikimedia_min_interval_seconds": 0, "openverse_min_interval_seconds": 0},
    )

    assert [asset.title for asset in first] == ["ActCam demo"]
    assert [asset.title for asset in second] == ["ActCam demo"]
    assert calls == {"wikimedia": 1, "openverse": 0}


def test_open_media_assets_prioritizes_wikimedia_video_search(tmp_path, monkeypatch):
    calls: list[str] = []

    def fake_wikimedia(query, count):
        calls.append(query)
        if "filetype:video" in query:
            return [
                {
                    "provider": "wikimedia",
                    "url": "https://upload.wikimedia.org/actcam-demo.webm",
                    "title": "ActCam demo video",
                    "mime_type": "video/webm",
                    "metadata": {},
                }
            ]
        return [
            {
                "provider": "wikimedia",
                "url": "https://upload.wikimedia.org/actcam-demo.jpg",
                "title": "ActCam demo image",
                "mime_type": "image/jpeg",
                "metadata": {},
            }
        ]

    monkeypatch.setattr(material_scout, "search_wikimedia", fake_wikimedia)
    monkeypatch.setattr(material_scout, "search_openverse", lambda *args, **kwargs: [])

    assets = material_scout._open_media_assets(
        "ActCam demo",
        2,
        cache_dir=tmp_path / "cache",
        rate_config={"wikimedia_min_interval_seconds": 0, "openverse_min_interval_seconds": 0},
    )

    assert calls[0].endswith("filetype:video")
    assert any(asset.kind == "open_video" for asset in assets)


def test_open_media_assets_skip_generic_wikimedia_video_search(tmp_path, monkeypatch):
    calls: list[str] = []

    def fake_wikimedia(query, count):
        calls.append(query)
        return [
            {
                "provider": "wikimedia",
                "url": "https://upload.wikimedia.org/ai-demo.webm",
                "title": "Artificial intelligence demo video",
                "mime_type": "video/webm",
                "metadata": {},
            }
        ]

    monkeypatch.setattr(material_scout, "search_wikimedia", fake_wikimedia)
    monkeypatch.setattr(material_scout, "search_openverse", lambda *args, **kwargs: [])

    assets = material_scout._open_media_assets(
        "artificial intelligence",
        2,
        cache_dir=tmp_path / "cache",
        rate_config={"wikimedia_min_interval_seconds": 0, "openverse_min_interval_seconds": 0},
    )

    assert not any("filetype:video" in query for query in calls)
    assert not any(asset.kind == "open_video" for asset in assets)
    assert material_scout._should_search_open_video("AI") is False


def test_extract_video_urls_from_source_html():
    urls = material_scout._extract_video_urls_from_html(
        '<html><head><meta property="og:video" content="/media/demo.webm"></head>'
        '<body><video><source src="https://cdn.example.com/clip.mp4"></video></body></html>',
        "https://example.com/news/demo",
    )

    assert urls == ["https://example.com/media/demo.webm", "https://cdn.example.com/clip.mp4"]


def test_source_video_assets_download_explicit_source_media(tmp_path, monkeypatch):
    item = SourceItem(
        source="official",
        url="https://example.com/news/demo",
        title="Example model demo",
        media_urls=["https://cdn.example.com/demo.webm"],
    )
    topic = Topic(
        title="Example model demo",
        angle="demo",
        category="demo",
        source_items=[item],
        score=TopicScore(total=0.8),
    )
    state = PipiState(selected_topic=topic, research_pack=ResearchPack(topic_id=topic.topic_id))

    def fake_download(asset, videos_dir, max_mb=80):
        local = videos_dir / "demo.webm"
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(b"video")
        return asset.model_copy(update={"status": "ready", "local_path": str(local)})

    monkeypatch.setattr(material_scout, "_download_open_video_asset", fake_download)

    assets = material_scout._source_video_assets(
        state,
        targets=[{"url": item.url, "title": item.title}],
        videos_dir=tmp_path / "videos",
        max_videos=2,
        download=True,
    )

    assert len(assets) == 1
    assert assets[0].kind == "open_video"
    assert assets[0].provider == "source_page"
    assert assets[0].status == "ready"
    assert assets[0].metadata["source_page"] == item.url


def test_warm_screenshot_uses_browser_harness_after_playwright_failure(tmp_path, monkeypatch):
    from apis import browser_harness_capture
    from expression.visual import screenshot

    monkeypatch.setattr(screenshot, "_capture_screenshot", lambda url, out_path: False)

    def fake_harness(url, out_path, **kwargs):
        image = Image.new("RGB", (1280, 1600), "white")
        draw = ImageDraw.Draw(image)
        for idx in range(45):
            draw.text((80, 80 + idx * 28), f"Captured source line {idx} OpenAI demo", fill=(20, 20, 20))
        image.save(out_path)
        return True, {"title": "Captured", "final_url": url}

    monkeypatch.setattr(browser_harness_capture, "capture_with_browser_harness", fake_harness)
    state = PipiState(
        config={
            "cache_dir": str(tmp_path / "cache"),
            "material_scout": {
                "browser_harness": {
                    "enabled": True,
                    "prefer": False,
                    "cdp_url": "http://127.0.0.1:9222",
                    "headless": True,
                    "timeout_seconds": 3,
                    "wait_seconds": 0.1,
                }
            },
        }
    )

    asset = material_scout._warm_screenshot_asset("https://openai.com/news/demo", "官方截图", state)

    assert asset.status == "ready"
    assert asset.provider == "browser-harness"
    assert asset.local_path
    assert asset.metadata["browser_harness"]["title"] == "Captured"


def test_screenshot_quality_rejects_near_blank_block_page(tmp_path):
    path = tmp_path / "blocked.png"
    image = Image.new("RGB", (1280, 1600), "white")
    draw = ImageDraw.Draw(image)
    draw.text((520, 760), "Access denied", fill=(170, 170, 170))
    image.save(path)
    path.write_bytes(path.read_bytes() + b"x" * 6000)

    report = material_scout._screenshot_quality_report(path)

    assert report["ok"] is False
    assert report["reason"] in {"blank_or_blocked_page", "near_blank_page"}


def test_screenshot_quality_keeps_text_dense_page(tmp_path):
    path = tmp_path / "article.png"
    image = Image.new("RGB", (1280, 1600), "white")
    draw = ImageDraw.Draw(image)
    for idx in range(45):
        draw.text((80, 80 + idx * 28), f"AI news source line {idx} Anthropic Meta OpenAI", fill=(20, 20, 20))
    image.save(path)

    report = material_scout._screenshot_quality_report(path)

    assert report["ok"] is True
    assert report["edge_density"] > 0


def test_warm_screenshot_marks_bad_cache_candidate(tmp_path, monkeypatch):
    url = "https://example.com/blocked"
    cache_dir = tmp_path / "cache" / "screenshots"
    cache_dir.mkdir(parents=True)
    import hashlib

    raw_png = cache_dir / f"{hashlib.md5(url.encode('utf-8')).hexdigest()[:16]}.png"
    Image.new("RGB", (1280, 1600), "white").save(raw_png)
    raw_png.write_bytes(raw_png.read_bytes() + b"x" * 6000)
    state = PipiState(config={"cache_dir": str(tmp_path / "cache")})
    monkeypatch.setenv("PIPI_DISABLE_LIVE_SCREENSHOT", "1")

    asset = material_scout._warm_screenshot_asset(url, "blocked", state)

    assert asset.status == "candidate"
    assert asset.local_path is None
    assert asset.metadata["screenshot_rejected"]


def test_blocked_article_demotes_matching_ready_screenshot(tmp_path):
    shot = tmp_path / "blocked.png"
    Image.new("RGB", (1280, 1600), (240, 240, 240)).save(shot)
    screenshot = MaterialAsset(
        kind="web_screenshot",
        provider="cache",
        source_url="https://example.com/blocked",
        title="example.com",
        local_path=str(shot),
        status="ready",
    )
    failed_article = MaterialAsset(
        kind="article",
        provider="http",
        source_url="https://example.com/blocked",
        title="example.com",
        status="failed",
        metadata={"http_status": 403},
    )

    assets = material_scout._demote_screenshots_for_blocked_articles([screenshot, failed_article])

    assert assets[0].status == "candidate"
    assert assets[0].local_path is None
    assert assets[0].metadata["screenshot_rejected"] == "source_http_blocked"


def test_download_open_video_asset_marks_ready_after_probe(tmp_path, monkeypatch):
    source = tmp_path / "source.webm"
    source.write_bytes(b"x" * 7000)

    class FakeResponse:
        status_code = 200
        headers = {"content-length": "7000"}

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def iter_bytes(self, chunk_size):
            yield source.read_bytes()

    monkeypatch.setattr(material_scout.httpx, "stream", lambda *args, **kwargs: FakeResponse())
    monkeypatch.setattr(
        material_scout,
        "_probe_local_video",
        lambda path: {"ok": True, "streams": [{"codec_type": "video", "codec_name": "vp9"}]},
    )
    asset = MaterialAsset(
        kind="open_video",
        provider="wikimedia",
        source_url="https://upload.wikimedia.org/example.webm",
        title="Example video",
        status="candidate",
    )

    updated = material_scout._download_open_video_asset(asset, tmp_path / "videos", max_mb=1)

    assert updated.status == "ready"
    assert updated.local_path
    assert Path(updated.local_path).exists()
    assert updated.metadata["local_video_probe"]["ok"] is True
