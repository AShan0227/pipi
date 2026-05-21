"""Generate speech audio with OpenAI TTS.

Usage examples:

    OPENAI_API_KEY=sk-... .venv/bin/python scripts/openai_tts.py "你好，欢迎来到 PIPI 播客"

    .venv/bin/python scripts/openai_tts.py \
      --voice marin \
      --format wav \
      --instructions "自然、清楚、有短视频新闻感，英文品牌名读准。" \
      --out ~/Desktop/pipi_openai_tts.wav \
      "Codex 抢的不是热度，而是开发者入口。"

If no text argument is provided, the script will prompt for text in the terminal.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime
from pathlib import Path

import httpx


DEFAULT_MODEL = "gpt-4o-mini-tts"
DEFAULT_VOICE = "marin"
DEFAULT_INSTRUCTIONS = "自然、清楚、有短视频新闻感；中文流畅，英文品牌名和模型名读准。"
SUPPORTED_FORMATS = {"mp3", "wav", "opus", "aac", "flac", "pcm"}
SUPPORTED_VOICES = {
    "alloy",
    "ash",
    "ballad",
    "coral",
    "echo",
    "fable",
    "nova",
    "onyx",
    "sage",
    "shimmer",
    "verse",
    "marin",
    "cedar",
}


def _env_api_key() -> str:
    return os.getenv("OPENAI_API_KEY") or os.getenv("PIPI_OPENAI_API_KEY") or ""


def _default_output_path(fmt: str) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return Path("data") / "tts" / f"openai_tts_{stamp}.{fmt}"


def _read_text(args: argparse.Namespace) -> str:
    if args.text_file:
        return Path(args.text_file).expanduser().read_text(encoding="utf-8").strip()
    if args.text:
        return " ".join(args.text).strip()
    print("请输入要转成语音的文字，结束后按 Enter：", file=sys.stderr)
    return sys.stdin.readline().strip()


def _build_payload(args: argparse.Namespace, text: str) -> dict:
    payload = {
        "model": args.model,
        "voice": args.voice,
        "input": text,
        "response_format": args.format,
    }
    if args.instructions:
        payload["instructions"] = args.instructions
    return payload


def synthesize(args: argparse.Namespace) -> Path:
    api_key = args.api_key or _env_api_key()
    if not api_key:
        raise SystemExit(
            "缺少 OpenAI API Key。请先设置：\n"
            "  export OPENAI_API_KEY='你的 key'\n"
            "或者使用：\n"
            "  .venv/bin/python scripts/openai_tts.py --api-key '你的 key' \"要转语音的文字\""
        )

    text = _read_text(args)
    if not text:
        raise SystemExit("输入文字为空，已取消。")

    if args.voice not in SUPPORTED_VOICES:
        raise SystemExit(f"不支持的 voice={args.voice!r}。可选：{', '.join(sorted(SUPPORTED_VOICES))}")
    if args.format not in SUPPORTED_FORMATS:
        raise SystemExit(f"不支持的 format={args.format!r}。可选：{', '.join(sorted(SUPPORTED_FORMATS))}")

    out_path = Path(args.out).expanduser() if args.out else _default_output_path(args.format)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = _build_payload(args, text)

    with httpx.Client(timeout=httpx.Timeout(args.timeout, connect=10.0)) as client:
        response = client.post(
            "https://api.openai.com/v1/audio/speech",
            headers=headers,
            json=payload,
        )
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            body = response.text[:800]
            raise SystemExit(f"OpenAI TTS 请求失败：{exc}\n{body}") from exc

    out_path.write_bytes(response.content)
    return out_path


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="把输入文字转换成 OpenAI TTS 语音文件。")
    parser.add_argument("text", nargs="*", help="要转成语音的文字。不传则从终端读取一行。")
    parser.add_argument("--text-file", help="从文本文件读取要转语音的内容。")
    parser.add_argument("--out", help="输出音频路径。默认写入 data/tts/openai_tts_时间戳.mp3")
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"OpenAI TTS 模型，默认 {DEFAULT_MODEL}")
    parser.add_argument("--voice", default=DEFAULT_VOICE, help=f"音色，默认 {DEFAULT_VOICE}")
    parser.add_argument("--format", default="mp3", choices=sorted(SUPPORTED_FORMATS), help="输出格式")
    parser.add_argument("--instructions", default=DEFAULT_INSTRUCTIONS, help="语气/风格控制提示词")
    parser.add_argument("--timeout", type=float, default=120.0, help="请求超时时间秒数")
    parser.add_argument("--api-key", help="OpenAI API Key。建议优先用 OPENAI_API_KEY 环境变量。")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    out_path = synthesize(args)
    print(f"已生成：{out_path.resolve()}")
    print("提示：这段声音由 AI 生成，发布时请按平台要求做好披露。")


if __name__ == "__main__":
    main()
