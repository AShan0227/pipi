from pathlib import Path

from core.material_source_router import (
    OPEN_LICENSE,
    READY_PUBLISH,
    READY_TEST,
    REFERENCE,
    STOCK,
    route_material_asset,
)
from core.material_readiness import ready_visual_assets
from core.state import MaterialAsset, MaterialPack, PipiState


def test_router_marks_youtube_cc_candidate_as_publishable_after_download(tmp_path):
    video = tmp_path / "cc.mp4"
    video.write_bytes(b"video")
    asset = MaterialAsset(
        kind="open_video",
        provider="yt-dlp:query-candidate",
        source_url="https://www.youtube.com/watch?v=cc",
        title="CC AI demo",
        local_path=str(video),
        status="ready",
        license="Creative Commons",
        metadata={"youtube_license": "creativeCommon", "local_video_probe": {"ok": True}},
    )

    routed = route_material_asset(asset)

    assert routed.metadata["source_type"] == OPEN_LICENSE
    assert routed.metadata["publish_status"] == READY_PUBLISH
    assert routed.metadata["eligible_for_director"] is True
    assert routed.metadata["material_quality_score"] >= 0.45


def test_router_keeps_plain_youtube_download_as_test_only(tmp_path):
    video = tmp_path / "candidate.mp4"
    video.write_bytes(b"video")
    asset = MaterialAsset(
        kind="open_video",
        provider="yt-dlp:query-candidate",
        source_url="https://www.youtube.com/watch?v=plain",
        title="Plain public candidate",
        local_path=str(video),
        status="ready",
        metadata={"local_video_probe": {"ok": True}},
    )

    routed = route_material_asset(asset)

    assert routed.metadata["publish_status"] == READY_TEST
    assert routed.metadata["eligible_for_director"] is True


def test_router_marks_stock_video_ready_publish(tmp_path):
    video = tmp_path / "stock.mp4"
    video.write_bytes(b"video")
    asset = MaterialAsset(
        kind="stock_video",
        provider="pexels/pixabay",
        source_url="https://videos.pexels.com/video-files/ai.mp4",
        title="AI office",
        local_path=str(video),
        status="ready",
        metadata={"duration": 12},
    )

    routed = route_material_asset(asset)

    assert routed.metadata["source_type"] == STOCK
    assert routed.metadata["publish_status"] == READY_PUBLISH
    assert routed.metadata["eligible_for_director"] is True


def test_router_keeps_douyin_reference_out_of_director():
    asset = MaterialAsset(
        kind="platform_video_reference",
        provider="douyin:reference",
        source_url="https://v.douyin.com/example/",
        title="reference style",
        status="candidate",
    )

    routed = route_material_asset(asset)

    assert routed.metadata["publish_status"] == REFERENCE
    assert routed.metadata["eligible_for_script"] is False
    assert routed.metadata["eligible_for_director"] is False


def test_material_gate_ignores_low_quality_routed_visual(tmp_path):
    video = tmp_path / "low.mp4"
    video.write_bytes(b"video")
    low = MaterialAsset(
        kind="open_video",
        provider="yt-dlp:query-candidate",
        source_url="https://www.youtube.com/watch?v=low",
        title="low quality",
        local_path=str(video),
        status="ready",
        metadata={"eligible_for_director": False, "material_quality_score": 0.12},
    )
    state = PipiState(material_pack=MaterialPack(topic_id="topic", assets=[low]))

    assert ready_visual_assets(state) == []
