import httpx

from agents.scout import _is_soft_source_error, _read_source_cache, _write_source_cache
from core.state import SourceItem


def test_arxiv_429_is_soft_source_error():
    request = httpx.Request("GET", "https://export.arxiv.org/api/query")
    response = httpx.Response(429, request=request)
    error = httpx.HTTPStatusError("429 Too Many Requests", request=request, response=response)

    assert _is_soft_source_error("arxiv", error)
    assert not _is_soft_source_error("github_trending", error)


def test_source_cache_roundtrip(tmp_path):
    path = tmp_path / "hackernews.json"
    item = SourceItem(source="hackernews", url="https://example.com", title="AI demo")

    _write_source_cache(path, [item])
    cached = _read_source_cache(path, ttl_seconds=60)

    assert cached is not None
    assert cached[0].title == "AI demo"
