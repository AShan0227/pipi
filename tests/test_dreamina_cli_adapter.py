from __future__ import annotations

from types import SimpleNamespace

import pytest

from apis.video_gen import dreamina_cli


def test_dreamina_generate_submits_queries_and_copies_download(monkeypatch, tmp_path):
    calls = []

    def fake_run(args, text, capture_output, timeout, check):
        calls.append(args)
        if args[1] == "text2video":
            return SimpleNamespace(
                returncode=0,
                stdout='{"submit_id":"sub_123","gen_status":"querying"}',
                stderr="",
            )
        if args[1] == "query_result":
            download_dir = next(arg.split("=", 1)[1] for arg in args if arg.startswith("--download_dir="))
            source = tmp_path / download_dir / "dreamina-result.mp4"
            source.parent.mkdir(parents=True, exist_ok=True)
            source.write_bytes(b"video-bytes")
            return SimpleNamespace(
                returncode=0,
                stdout='{"submit_id":"sub_123","gen_status":"success"}',
                stderr="",
            )
        raise AssertionError(args)

    monkeypatch.setenv("DREAMINA_MODEL_VERSION", "seedance2.0fast")
    monkeypatch.setenv("DREAMINA_VIDEO_RESOLUTION", "720p")
    monkeypatch.setenv("DREAMINA_POLL_INTERVAL_SECONDS", "0")
    monkeypatch.setattr(dreamina_cli.shutil, "which", lambda _: "/usr/local/bin/dreamina")
    monkeypatch.setattr(dreamina_cli.subprocess, "run", fake_run)

    out_path = tmp_path / "shot.mp4"
    result = dreamina_cli.generate(
        "AI podcast b-roll",
        {"out_path": str(out_path), "duration": 3, "aspect": "portrait"},
    )

    assert result == str(out_path)
    assert out_path.read_bytes() == b"video-bytes"
    submit = calls[0]
    assert submit[:2] == ["/usr/local/bin/dreamina", "text2video"]
    assert "--duration=4" in submit
    assert "--ratio=9:16" in submit
    assert "--model_version=seedance2.0fast" in submit
    assert "--video_resolution=720p" in submit
    assert calls[1][1] == "query_result"
    assert "--submit_id=sub_123" in calls[1]


def test_dreamina_generate_requires_cli(monkeypatch, tmp_path):
    monkeypatch.setattr(dreamina_cli.shutil, "which", lambda _: None)

    with pytest.raises(RuntimeError, match="Dreamina CLI 未安装"):
        dreamina_cli.generate("prompt", {"out_path": str(tmp_path / "shot.mp4")})


def test_dreamina_extract_submit_id_from_log_line():
    output = "[SubmitTask] submit generation task finished submit_id=abc123 task_status=querying"

    assert dreamina_cli._extract_submit_id(output) == "abc123"
    assert dreamina_cli._extract_status(output) == "querying"
