import httpx

from agents.scout import _is_soft_source_error


def test_arxiv_429_is_soft_source_error():
    request = httpx.Request("GET", "https://export.arxiv.org/api/query")
    response = httpx.Response(429, request=request)
    error = httpx.HTTPStatusError("429 Too Many Requests", request=request, response=response)

    assert _is_soft_source_error("arxiv", error)
    assert not _is_soft_source_error("github_trending", error)

