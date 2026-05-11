from types import SimpleNamespace

from core.state import PipiState, Shot, Storyboard
from expression.visual import clip_search


def test_clip_search_uses_video_query_candidate_url(monkeypatch, tmp_path):
    source_video = tmp_path / "candidate.mp4"
    source_video.write_bytes(b"video")
    out = tmp_path / "shot.mp4"
    seen = {}

    def fake_download(url, cache_dir, cache_key=None):
        seen["url"] = url
        seen["cache_key"] = cache_key
        return source_video

    def fail_search(query, cache_dir, max_dur=600, min_dur=60):
        raise AssertionError("candidate URL should be tried before YouTube search")

    monkeypatch.setattr(clip_search, "_download_video_url", fake_download)
    monkeypatch.setattr(clip_search, "_ytdlp_search", fail_search)
    monkeypatch.setattr(clip_search, "_pick_dynamic_segment", lambda video, target_dur: (0.0, target_dur))
    monkeypatch.setattr(clip_search.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=0))

    prompt = (
        '{"kind":"video_query","query":"AI product demo May 2026",'
        '"candidate_url":"https://www.youtube.com/watch?v=abc123"}'
    )
    shot = Shot(
        shot_id="shot_video",
        segment_id="seg_hook",
        order=1,
        duration=3.0,
        visual_engine="clip_search",
        visual_prompt=prompt,
    )
    state = PipiState(
        config={"cache_dir": str(tmp_path / "cache")},
        storyboard=Storyboard(script_id="script_1", shots=[shot], resolution=(1080, 1920)),
    )

    result = clip_search.render(shot, str(out), state)

    assert result == str(out)
    assert seen["url"] == "https://www.youtube.com/watch?v=abc123"
    assert seen["cache_key"] == "AI product demo May 2026|https://www.youtube.com/watch?v=abc123"
    assert shot.asset_status == "ready_clip_search_video"


def test_clip_search_tries_multiple_video_query_candidates(monkeypatch, tmp_path):
    source_video = tmp_path / "candidate.mp4"
    source_video.write_bytes(b"video")
    out = tmp_path / "shot.mp4"
    tried = []

    def fake_download(url, cache_dir, cache_key=None):
        tried.append(url)
        return source_video if url.endswith("second") else None

    def fail_search(query, cache_dir, max_dur=600, min_dur=60):
        raise AssertionError("search should not run when a later candidate works")

    monkeypatch.setattr(clip_search, "_download_video_url", fake_download)
    monkeypatch.setattr(clip_search, "_ytdlp_search", fail_search)
    monkeypatch.setattr(clip_search, "_pick_dynamic_segment", lambda video, target_dur: (0.0, target_dur))
    monkeypatch.setattr(clip_search.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=0))

    prompt = (
        '{"kind":"video_query","query":"ActCam video generation demo",'
        '"candidate_url":"https://www.youtube.com/watch?v=first",'
        '"candidate_urls":["https://www.youtube.com/watch?v=first","https://www.youtube.com/watch?v=second"]}'
    )
    shot = Shot(
        shot_id="shot_video",
        segment_id="seg_hook",
        order=1,
        duration=3.0,
        visual_engine="clip_search",
        visual_prompt=prompt,
    )
    state = PipiState(
        config={"cache_dir": str(tmp_path / "cache")},
        storyboard=Storyboard(script_id="script_1", shots=[shot], resolution=(1080, 1920)),
    )

    result = clip_search.render(shot, str(out), state)

    assert result == str(out)
    assert tried == ["https://www.youtube.com/watch?v=first", "https://www.youtube.com/watch?v=second"]
    assert shot.asset_status == "ready_clip_search_video"
