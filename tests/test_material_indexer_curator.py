from pathlib import Path

from PIL import Image

from agents import material_curator, material_indexer
from core.state import MaterialAsset, MaterialPack, PipiState, Script, Segment


def test_material_indexer_turns_open_video_into_time_bounded_clips(tmp_path, monkeypatch):
    video = tmp_path / "source.webm"
    video.write_bytes(b"video")
    state = PipiState(
        config={
            "data_dir": str(tmp_path / "data"),
            "material_indexer": {
                "enabled": True,
                "clip_seconds": 5,
                "stride_seconds": 6,
                "max_clips_per_video": 3,
                "start_skip_seconds": 2,
            },
        },
        material_pack=MaterialPack(
            topic_id="topic_1",
            assets=[
                MaterialAsset(
                    kind="open_video",
                    provider="wikimedia",
                    source_url="https://upload.wikimedia.org/demo.webm",
                    title="Cline coding assistant setup",
                    purpose="开放许可素材",
                    local_path=str(video),
                    status="ready",
                )
            ],
        ),
    )
    monkeypatch.setattr(material_indexer, "_probe_video_duration", lambda path: 24.0)

    updated = material_indexer.run(state)

    clips = [asset for asset in updated.material_pack.assets if asset.kind == "video_clip"]
    assert len(clips) == 3
    assert clips[0].metadata["start_seconds"] == 2.0
    assert clips[0].metadata["end_seconds"] == 7.0
    assert clips[0].metadata["index_method"] == "sentrysearch_lightweight_segments"
    assert clips[0].metadata["action_unit_id"]
    assert clips[0].metadata["complete_action"] is False
    assert clips[0].metadata["action_unit_boundary_source"] == "fixed_window"
    assert clips[0].metadata["action_units"][0]["split_reason"] == "no_scene_boundary"
    assert (Path(state.config["data_dir"]) / "runs" / updated.run_id / "materials" / "video_index.json").exists()


def test_material_indexer_uses_pyscenedetect_scene_ranges_before_fixed_stride(tmp_path, monkeypatch):
    video = tmp_path / "source.webm"
    video.write_bytes(b"video")
    state = PipiState(
        config={
            "data_dir": str(tmp_path / "data"),
            "material_indexer": {
                "enabled": True,
                "clip_seconds": 4,
                "stride_seconds": 9,
                "max_clips_per_video": 4,
                "start_skip_seconds": 0,
                "extract_frames": False,
                "scene_detect_enabled": True,
                "scene_min_seconds": 1,
                "scene_max_seconds": 4,
            },
        },
        material_pack=MaterialPack(
            topic_id="topic_1",
            assets=[
                MaterialAsset(
                    kind="open_video",
                    provider="source",
                    source_url="https://example.com/source.webm",
                    title="Cline workflow demo",
                    local_path=str(video),
                    status="ready",
                )
            ],
        ),
    )
    monkeypatch.setattr(material_indexer, "_probe_video_duration", lambda path: 12.0)
    monkeypatch.setattr(
        material_indexer,
        "_detect_scene_ranges",
        lambda path, **kwargs: [(0.0, 2.0), (2.0, 5.0), (5.0, 9.0), (9.0, 12.0)],
    )

    updated = material_indexer.run(state)

    clips = [asset for asset in updated.material_pack.assets if asset.kind == "video_clip"]
    assert [(clip.metadata["start_seconds"], clip.metadata["end_seconds"]) for clip in clips] == [
        (0.0, 2.0),
        (2.0, 5.0),
        (5.0, 9.0),
        (9.0, 12.0),
    ]
    assert {clip.metadata["index_method"] for clip in clips} == {"pyscenedetect_scene_segments"}
    assert clips[0].metadata["scene_detector"] == "pyscenedetect_content"
    assert clips[0].metadata["source_scene_key"].endswith(":scene:0")
    assert clips[0].metadata["complete_action"] is True
    assert clips[0].metadata["action_unit_boundary_source"] == "pyscenedetect_content"
    assert clips[0].metadata["action_units"][0]["source_scene_key"].endswith(":scene:0")


def test_material_indexer_falls_back_to_fixed_windows_when_scene_detect_finds_nothing(tmp_path, monkeypatch):
    video = tmp_path / "source.webm"
    video.write_bytes(b"video")
    state = PipiState(
        config={
            "data_dir": str(tmp_path / "data"),
            "material_indexer": {
                "enabled": True,
                "clip_seconds": 5,
                "stride_seconds": 6,
                "max_clips_per_video": 2,
                "start_skip_seconds": 2,
                "extract_frames": False,
                "scene_detect_enabled": True,
            },
        },
        material_pack=MaterialPack(
            topic_id="topic_1",
            assets=[
                MaterialAsset(
                    kind="open_video",
                    provider="source",
                    source_url="https://example.com/source.webm",
                    title="Cline workflow demo",
                    local_path=str(video),
                    status="ready",
                )
            ],
        ),
    )
    monkeypatch.setattr(material_indexer, "_probe_video_duration", lambda path: 18.0)
    monkeypatch.setattr(material_indexer, "_detect_scene_ranges", lambda path, **kwargs: [])

    updated = material_indexer.run(state)

    clips = [asset for asset in updated.material_pack.assets if asset.kind == "video_clip"]
    assert [(clip.metadata["start_seconds"], clip.metadata["end_seconds"]) for clip in clips] == [
        (2.0, 7.0),
        (13.0, 18.0),
    ]
    assert clips[0].metadata["index_method"] == "sentrysearch_lightweight_segments"
    assert "source_scene_key" not in clips[0].metadata
    assert clips[0].metadata["action_units"][0]["boundary_source"] == "fixed_window"
    assert clips[0].metadata["action_units"][0]["complete_action"] is False


def test_frame_visual_features_create_local_vector_metadata(tmp_path):
    frame = tmp_path / "frame.jpg"
    Image.new("RGB", (120, 90), (18, 24, 32)).save(frame)

    features = material_indexer._frame_visual_features(frame)

    assert features["frame_path"] == str(frame)
    assert features["frame_hash"]
    assert "visual_vector" in features
    assert len(features["visual_vector"]) == 8
    assert "visual_profile" in features


def test_clip_visual_features_merge_multiple_frames_and_embeddings(tmp_path, monkeypatch):
    frame_a = tmp_path / "a.jpg"
    frame_b = tmp_path / "b.jpg"
    Image.new("RGB", (120, 90), (18, 24, 32)).save(frame_a)
    Image.new("RGB", (120, 90), (240, 240, 240)).save(frame_b)
    calls = []

    def fake_open_clip_image_embedding(path, **kwargs):
        calls.append(kwargs)
        return [1.0, 0.0] if Path(path).name == "a.jpg" else [0.0, 1.0]

    monkeypatch.setattr(material_indexer, "open_clip_image_embedding", fake_open_clip_image_embedding)

    features = material_indexer._clip_visual_features(
        [frame_a, frame_b],
        clip_embedding_enabled=True,
    )

    assert features["visual_index_method"] == "local_multiframe_features_v1"
    assert features["frame_paths"] == [str(frame_a), str(frame_b)]
    assert len(features["frame_hashes"]) == 2
    assert features["scene_motion_score"] >= 0
    assert 0 <= features["clip_quality_score"] <= 1
    assert features["visual_diversity_key"]
    assert features["clip_embedding"] == [0.5, 0.5]
    assert features["clip_embedding_dim"] == 2
    assert features["clip_embedding_backend"] == "subprocess"
    assert all(call["backend"] == "subprocess" for call in calls)


def test_material_curator_matches_script_segments_to_indexed_clips(tmp_path):
    video = tmp_path / "source.webm"
    video.write_bytes(b"video")
    clip = MaterialAsset(
        kind="video_clip",
        provider="wikimedia:indexed",
        source_url="https://upload.wikimedia.org/demo.webm",
        title="Cline coding assistant setup [2.0-7.0s]",
        purpose="可检索视频片段",
        local_path=str(video),
        status="ready",
        metadata={
            "parent_asset_id": "mat_video",
            "clip_key": "mat_video:2.00:7.00",
            "start_seconds": 2.0,
            "end_seconds": 7.0,
            "index_text": "Cline coding assistant setup VS Code OpenRouter agent workflow",
        },
    )
    state = PipiState(
        config={"data_dir": str(tmp_path / "data"), "material_curator": {"enabled": True}},
        material_pack=MaterialPack(topic_id="topic_1", assets=[clip]),
        final_script=Script(
            topic_id="topic_1",
            title="AI coding assistant",
            hook="AI 工具变了",
            outro="关注我",
            segments=[
                Segment(order=1, purpose="hook", text="AI 工具变了"),
                Segment(order=2, purpose="setup", text="Cline 这类 coding assistant 正在进入 VS Code 工作流"),
            ],
        ),
    )

    updated = material_curator.run(state)

    semantic = [asset for asset in updated.material_pack.assets if asset.kind == "semantic_clip"]
    assert len(semantic) == 1
    assert semantic[0].metadata["segment_purpose"] == "setup"
    assert semantic[0].metadata["start_seconds"] == 2.0
    assert semantic[0].metadata["match_score"] > 0
    assert semantic[0].metadata["curation_method"] == "sentrysearch_lightweight_retrieval"


def test_material_curator_can_score_clip_embedding_without_text_overlap(tmp_path, monkeypatch):
    video = tmp_path / "source.webm"
    video.write_bytes(b"video")
    clip = MaterialAsset(
        kind="video_clip",
        provider="source:indexed",
        source_url="https://example.com/demo.webm",
        title="generic source clip",
        local_path=str(video),
        status="ready",
        metadata={
            "parent_asset_id": "mat_video",
            "clip_key": "mat_video:2.00:7.00",
            "start_seconds": 2.0,
            "end_seconds": 7.0,
            "index_text": "generic source clip",
            "clip_embedding": [1.0, 0.0],
            "clip_embedding_model": "ViT-B-32",
        },
    )
    monkeypatch.setattr(material_curator, "open_clip_text_embedding", lambda text, **kwargs: [1.0, 0.0])

    score, matched = material_curator._score("演示操作界面", clip, {"clip_embedding_match": True})

    assert score > 0.2
    assert "visual:clip_embedding" in matched


def test_material_curator_uses_visual_terms_when_text_scores_are_close(tmp_path):
    video = tmp_path / "source.webm"
    video.write_bytes(b"video")
    base_meta = {
        "parent_asset_id": "mat_video",
        "start_seconds": 2.0,
        "end_seconds": 7.0,
        "index_text": "AI assistant workflow",
    }
    clips = [
        MaterialAsset(
            kind="video_clip",
            provider="wikimedia:indexed",
            source_url="https://upload.wikimedia.org/a.webm",
            title="AI assistant workflow [plain]",
            local_path=str(video),
            status="ready",
            metadata={**base_meta, "clip_key": "plain", "visual_terms": ["document_like"]},
        ),
        MaterialAsset(
            kind="video_clip",
            provider="wikimedia:indexed",
            source_url="https://upload.wikimedia.org/b.webm",
            title="AI assistant workflow [screen]",
            local_path=str(video),
            status="ready",
            metadata={
                **base_meta,
                "clip_key": "screen",
                "visual_terms": ["screen_like", "interface", "dark_ui"],
                "visual_profile": {"edge_density": 0.2, "contrast": 0.3, "saturation": 0.2},
            },
        ),
    ]
    state = PipiState(
        config={
            "data_dir": str(tmp_path / "data"),
            "material_curator": {"enabled": True, "max_assignments": 1, "max_per_segment": 1},
        },
        material_pack=MaterialPack(topic_id="topic_1", assets=clips),
        final_script=Script(
            topic_id="topic_1",
            title="AI coding assistant",
            hook="AI 工具变了",
            outro="关注我",
            segments=[
                Segment(order=1, purpose="setup", text="coding assistant 进入 VS Code 界面工作流"),
            ],
        ),
    )

    updated = material_curator.run(state)

    semantic = [asset for asset in updated.material_pack.assets if asset.kind == "semantic_clip"]
    assert semantic[0].metadata["clip_key"] == "screen"
    assert "interface" in semantic[0].metadata["visual_terms_used"]


def test_material_curator_prefers_higher_quality_clip_when_text_matches(tmp_path):
    low = tmp_path / "low.webm"
    high = tmp_path / "high.webm"
    low.write_bytes(b"video")
    high.write_bytes(b"video")
    base_meta = {
        "parent_asset_id": "mat_video",
        "start_seconds": 2.0,
        "end_seconds": 7.0,
        "index_text": "coding assistant workflow VS Code screen demo",
    }
    clips = [
        MaterialAsset(
            kind="video_clip",
            provider="source:indexed",
            source_url="https://example.com/low.webm",
            title="coding assistant workflow low quality",
            local_path=str(low),
            status="ready",
            metadata={**base_meta, "clip_key": "low", "clip_quality_score": 0.05, "visual_diversity_key": "dim|aaaa"},
        ),
        MaterialAsset(
            kind="video_clip",
            provider="source:indexed",
            source_url="https://example.com/high.webm",
            title="coding assistant workflow high quality",
            local_path=str(high),
            status="ready",
            metadata={**base_meta, "clip_key": "high", "clip_quality_score": 0.95, "visual_diversity_key": "screen|bbbb"},
        ),
    ]
    state = PipiState(
        config={
            "data_dir": str(tmp_path / "data"),
            "material_curator": {"enabled": True, "max_assignments": 1, "max_per_segment": 1},
        },
        material_pack=MaterialPack(topic_id="topic_1", assets=clips),
        final_script=Script(
            topic_id="topic_1",
            title="AI coding assistant",
            hook="AI 工具变了",
            outro="关注我",
            segments=[
                Segment(order=1, purpose="setup", text="coding assistant workflow 进入 VS Code screen demo"),
            ],
        ),
    )

    updated = material_curator.run(state)

    semantic = [asset for asset in updated.material_pack.assets if asset.kind == "semantic_clip"]
    assert semantic[0].metadata["clip_key"] == "high"


def test_material_curator_prefers_scene_detected_clip_when_text_matches(tmp_path):
    fixed_video = tmp_path / "fixed.webm"
    scene_video = tmp_path / "scene.webm"
    fixed_video.write_bytes(b"video")
    scene_video.write_bytes(b"video")
    base_meta = {
        "parent_asset_id": "mat_video",
        "start_seconds": 2.0,
        "end_seconds": 6.0,
        "duration_seconds": 4.0,
        "index_text": "Cline coding assistant workflow VS Code screen demo",
    }
    clips = [
        MaterialAsset(
            kind="video_clip",
            provider="source:indexed",
            source_url="https://example.com/fixed.webm",
            title="coding assistant workflow fixed window",
            local_path=str(fixed_video),
            status="ready",
            metadata={**base_meta, "clip_key": "fixed", "visual_diversity_key": "fixed|aaaa"},
        ),
        MaterialAsset(
            kind="video_clip",
            provider="source:indexed",
            source_url="https://example.com/scene.webm",
            title="coding assistant workflow scene cut",
            local_path=str(scene_video),
            status="ready",
            metadata={
                **base_meta,
                "clip_key": "scene",
                "index_method": "pyscenedetect_scene_segments",
                "scene_detector": "pyscenedetect_content",
                "source_scene_key": "mat_scene:scene:2",
                "source_scene_index": 2,
                "scene_motion_score": 0.2,
                "visual_diversity_key": "scene|bbbb",
            },
        ),
    ]
    state = PipiState(
        config={
            "data_dir": str(tmp_path / "data"),
            "material_curator": {"enabled": True, "max_assignments": 1, "max_per_segment": 1},
        },
        material_pack=MaterialPack(topic_id="topic_1", assets=clips),
        final_script=Script(
            topic_id="topic_1",
            title="AI coding assistant",
            hook="AI 工具变了",
            outro="关注我",
            segments=[
                Segment(order=1, purpose="setup", text="coding assistant workflow 进入 VS Code screen demo"),
            ],
        ),
    )

    updated = material_curator.run(state)

    semantic = [asset for asset in updated.material_pack.assets if asset.kind == "semantic_clip"]
    assert semantic[0].metadata["clip_key"] == "scene"
    assert "scene_cut" in semantic[0].metadata["visual_terms_used"]


def test_material_curator_prefers_complete_action_unit_when_text_matches(tmp_path):
    complete_video = tmp_path / "complete.webm"
    sliced_video = tmp_path / "sliced.webm"
    complete_video.write_bytes(b"video")
    sliced_video.write_bytes(b"video")
    base_meta = {
        "parent_asset_id": "mat_video",
        "start_seconds": 2.0,
        "end_seconds": 6.0,
        "duration_seconds": 4.0,
        "index_text": "Cline coding assistant workflow VS Code screen demo",
        "visual_terms": ["screen_like", "interface"],
    }
    clips = [
        MaterialAsset(
            kind="video_clip",
            provider="source:indexed",
            source_url="https://example.com/sliced.webm",
            title="coding assistant workflow sliced window",
            local_path=str(sliced_video),
            status="ready",
            metadata={
                **base_meta,
                "clip_key": "sliced",
                "complete_action": False,
                "action_unit_id": "sliced:au:window_0",
                "action_units": [
                    {
                        "unit_id": "sliced:au:window_0",
                        "start_seconds": 2.0,
                        "end_seconds": 6.0,
                        "complete_action": False,
                        "boundary_source": "fixed_window",
                    }
                ],
            },
        ),
        MaterialAsset(
            kind="video_clip",
            provider="source:indexed",
            source_url="https://example.com/complete.webm",
            title="coding assistant workflow complete scene",
            local_path=str(complete_video),
            status="ready",
            metadata={
                **base_meta,
                "clip_key": "complete",
                "complete_action": True,
                "action_unit_id": "complete:au:scene_0",
                "action_units": [
                    {
                        "unit_id": "complete:au:scene_0",
                        "start_seconds": 2.0,
                        "end_seconds": 6.0,
                        "complete_action": True,
                        "keep_whole_action": True,
                        "boundary_source": "pyscenedetect_content",
                    }
                ],
            },
        ),
    ]
    state = PipiState(
        config={
            "data_dir": str(tmp_path / "data"),
            "material_curator": {"enabled": True, "max_assignments": 1, "max_per_segment": 1},
        },
        material_pack=MaterialPack(topic_id="topic_1", assets=clips),
        final_script=Script(
            topic_id="topic_1",
            title="AI coding assistant",
            hook="AI 工具变了",
            outro="关注我",
            segments=[
                Segment(order=1, purpose="setup", text="Cline coding assistant 进入 VS Code screen demo"),
            ],
        ),
    )

    updated = material_curator.run(state)

    semantic = [asset for asset in updated.material_pack.assets if asset.kind == "semantic_clip"]
    assert semantic[0].metadata["clip_key"] == "complete"
    assert semantic[0].metadata["action_unit_id"] == "complete:au:scene_0"
    assert "complete_action" in semantic[0].metadata["visual_terms_used"]


def test_material_curator_does_not_reuse_the_same_clip_key_across_segments(tmp_path):
    video = tmp_path / "source.webm"
    video.write_bytes(b"video")
    clip = MaterialAsset(
        kind="video_clip",
        provider="wikimedia:indexed",
        source_url="https://upload.wikimedia.org/demo.webm",
        title="Cline coding assistant setup [2.0-7.0s]",
        purpose="可检索视频片段",
        local_path=str(video),
        status="ready",
        metadata={
            "parent_asset_id": "mat_video",
            "clip_key": "mat_video:2.00:7.00",
            "start_seconds": 2.0,
            "end_seconds": 7.0,
            "index_text": "Cline coding assistant setup VS Code OpenRouter agent workflow",
        },
    )
    state = PipiState(
        config={"data_dir": str(tmp_path / "data"), "material_curator": {"enabled": True, "max_assignments": 3}},
        material_pack=MaterialPack(topic_id="topic_1", assets=[clip]),
        final_script=Script(
            topic_id="topic_1",
            title="AI coding assistant",
            hook="AI 工具变了",
            outro="关注我",
            segments=[
                Segment(order=1, purpose="setup", text="Cline coding assistant 正在进入 VS Code 工作流"),
                Segment(order=2, purpose="reveal", text="OpenRouter agent workflow 让 coding assistant 更容易部署"),
            ],
        ),
    )

    updated = material_curator.run(state)

    semantic = [asset for asset in updated.material_pack.assets if asset.kind == "semantic_clip"]
    assert len(semantic) == 1
    assert semantic[0].metadata["clip_key"] == "mat_video:2.00:7.00"


def test_material_curator_rejects_weak_purpose_or_visual_only_matches(tmp_path):
    video = tmp_path / "source.webm"
    video.write_bytes(b"video")
    weak_clip = MaterialAsset(
        kind="video_clip",
        provider="wikimedia:indexed",
        source_url="https://upload.wikimedia.org/cline.webm",
        title="Cline coding assistant tutorial [2.0-7.0s]",
        purpose="可检索视频片段",
        local_path=str(video),
        status="ready",
        metadata={
            "parent_asset_id": "mat_video",
            "clip_key": "mat_video:2.00:7.00",
            "start_seconds": 2.0,
            "end_seconds": 7.0,
            "index_text": "setup 3 Cline coding assistant VS Code",
            "visual_terms": ["high_contrast"],
        },
    )
    state = PipiState(
        config={
            "data_dir": str(tmp_path / "data"),
            "material_curator": {"enabled": True, "max_assignments": 3},
        },
        material_pack=MaterialPack(topic_id="topic_1", assets=[weak_clip]),
        final_script=Script(
            topic_id="topic_1",
            title="ActCam 视频生成",
            hook="视频模型要学镜头语言",
            outro="关注我",
            segments=[
                Segment(
                    order=1,
                    purpose="setup",
                    text="ActCam 研究的是相机参数和 3D 运动控制，重点是视频生成的镜头语言。",
                ),
            ],
        ),
    )

    updated = material_curator.run(state)

    semantic = [asset for asset in updated.material_pack.assets if asset.kind == "semantic_clip"]
    assert semantic == []


def test_material_curator_caps_generic_clip_when_specific_entity_is_missing(tmp_path):
    video = tmp_path / "source.webm"
    video.write_bytes(b"video")
    generic_clip = MaterialAsset(
        kind="video_clip",
        provider="wikimedia:indexed",
        source_url="https://upload.wikimedia.org/cline.webm",
        title="Cline coding assistant workflow [2.0-7.0s]",
        purpose="可检索视频片段",
        local_path=str(video),
        status="ready",
        metadata={
            "parent_asset_id": "mat_video",
            "clip_key": "mat_video:2.00:7.00",
            "start_seconds": 2.0,
            "end_seconds": 7.0,
            "index_text": "Cline coding assistant OpenRouter VS Code workflow",
            "visual_terms": ["screen_like", "interface"],
        },
    )
    state = PipiState(
        config={
            "data_dir": str(tmp_path / "data"),
            "material_curator": {"enabled": True, "min_score": 0.05},
        },
        material_pack=MaterialPack(topic_id="topic_1", assets=[generic_clip]),
        final_script=Script(
            topic_id="topic_1",
            title="ActCam 视频生成",
            hook="视频模型要学镜头语言",
            outro="关注我",
            segments=[
                Segment(
                    order=1,
                    purpose="setup",
                    text="ActCam 和 UniPool 这两个研究在改变视频生成和 MoE 路由。",
                ),
            ],
        ),
    )

    updated = material_curator.run(state)

    semantic = [asset for asset in updated.material_pack.assets if asset.kind == "semantic_clip"]
    assert semantic == []


def test_material_curator_does_not_treat_url_tokens_as_entity_match(tmp_path):
    video = tmp_path / "source.webm"
    video.write_bytes(b"video")
    generic_clip = MaterialAsset(
        kind="video_clip",
        provider="wikimedia:indexed",
        source_url="https://upload.wikimedia.org/cline.webm",
        title="Free AI Coding Assistant setup [82.2-87.2s]",
        purpose="可检索视频片段",
        local_path=str(video),
        status="ready",
        metadata={
            "parent_asset_id": "mat_video",
            "clip_key": "mat_video:82.20:87.20",
            "start_seconds": 82.2,
            "end_seconds": 87.2,
            "index_text": "Free AI Coding Assistant Cline VS Code workflow https upload wikimedia org",
            "visual_terms": ["document_like", "high_contrast"],
        },
    )
    state = PipiState(
        config={
            "data_dir": str(tmp_path / "data"),
            "material_curator": {"enabled": True, "min_score": 0.05},
        },
        material_pack=MaterialPack(topic_id="topic_1", assets=[generic_clip]),
        final_script=Script(
            topic_id="topic_1",
            title="Meta AI 转型",
            hook="AI 公司分裂了",
            outro="关注我",
            segments=[
                Segment(
                    order=1,
                    purpose="setup",
                    text="NYT报道说，Meta强推AI转型让员工士气承压",
                    visual_style="screenshot",
                    visual_hint=(
                        "material_id=mat_meta; kind=web_screenshot; "
                        "title=Meta's embrace of AI is making its employees miserable | Hacker News; "
                        "source_url=https://news.ycombinator.com/item?id=48077126; "
                        "local_path=data/cache/screenshots/meta.png"
                    ),
                ),
            ],
        ),
    )

    updated = material_curator.run(state)

    semantic = [asset for asset in updated.material_pack.assets if asset.kind == "semantic_clip"]
    assert semantic == []
