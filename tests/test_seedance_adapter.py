from __future__ import annotations

import pytest

from apis.quota_pool import APIQuota, pick_best
from apis.video_gen import seedance


class FakeResponse:
    def __init__(self, json_data=None, content: bytes = b""):
        self._json_data = json_data or {}
        self.content = content

    def raise_for_status(self):
        return None

    def json(self):
        return self._json_data


class FakeClient:
    posts = []
    gets = []

    def __init__(self, timeout):
        self.timeout = timeout

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def post(self, url, json, headers):
        self.posts.append((url, json, headers))
        return FakeResponse({"id": "task_123"})

    def get(self, url, headers=None):
        self.gets.append((url, headers))
        if url.endswith("/task_123"):
            return FakeResponse(
                {
                    "status": "succeeded",
                    "content": {"video_url": "https://cdn.example.com/out.mp4"},
                }
            )
        return FakeResponse(content=b"mp4-bytes")


def test_seedance_generate_posts_polls_and_downloads(monkeypatch, tmp_path):
    FakeClient.posts = []
    FakeClient.gets = []
    monkeypatch.setenv("SEEDANCE_API_KEY", "test-key")
    monkeypatch.setenv("SEEDANCE_MODEL", "seedance-test")
    monkeypatch.setenv("SEEDANCE_POLL_INTERVAL_SECONDS", "0")
    monkeypatch.setattr(seedance.httpx, "Client", FakeClient)

    out_path = tmp_path / "shot.mp4"
    result = seedance.generate(
        "cinematic AI podcast b-roll",
        {"out_path": str(out_path), "duration": 3, "aspect": "portrait", "resolution": "720p"},
    )

    assert result == str(out_path)
    assert out_path.read_bytes() == b"mp4-bytes"
    post_url, payload, headers = FakeClient.posts[0]
    assert post_url.endswith("/api/v3/contents/generations/tasks")
    assert headers["Authorization"] == "Bearer test-key"
    assert payload["model"] == "seedance-test"
    assert payload["content"][-1] == {"type": "text", "text": "cinematic AI podcast b-roll"}
    assert payload["duration"] == 5
    assert payload["ratio"] == "9:16"
    assert payload["resolution"] == "720p"
    assert FakeClient.gets[0][0].endswith("/api/v3/contents/generations/tasks/task_123")
    assert FakeClient.gets[1][0] == "https://cdn.example.com/out.mp4"


def test_seedance_generate_requires_ark_api_key(monkeypatch, tmp_path):
    for key in ("SEEDANCE_API_KEY", "ARK_API_KEY", "VOLCENGINE_ARK_API_KEY", "VOLCENGINE_API_KEY"):
        monkeypatch.delenv(key, raising=False)

    with pytest.raises(RuntimeError, match="方舟 API Key"):
        seedance.generate("prompt", {"out_path": str(tmp_path / "shot.mp4")})


def test_pipi_default_video_gen_can_force_seedance(monkeypatch):
    monkeypatch.setenv("PIPI_DEFAULT_VIDEO_GEN", "seedance")
    pool = {
        "kling": APIQuota("kling", daily_limit=0, cost_per_call_yuan=0.0, quality_score=0.90),
        "seedance": APIQuota("seedance", daily_limit=0, cost_per_call_yuan=0.7, quality_score=0.95),
    }

    assert pick_best(pool).name == "seedance"


def test_seedance_15_payload_defaults_audio_off(monkeypatch):
    monkeypatch.setenv("SEEDANCE_MODEL", "doubao-seedance-1-5-pro-251215")
    monkeypatch.delenv("SEEDANCE_GENERATE_AUDIO", raising=False)

    payload = seedance._payload("prompt", {"duration": 15, "aspect": "landscape"})
    short_payload = seedance._payload("prompt", {"duration": 2, "aspect": "portrait"})

    assert payload["model"] == "doubao-seedance-1-5-pro-251215"
    assert payload["duration"] == 12
    assert payload["ratio"] == "16:9"
    assert payload["generate_audio"] is False
    assert short_payload["duration"] == 5
