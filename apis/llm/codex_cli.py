"""Codex CLI wrapper for using the signed-in Codex desktop/CLI account.

This client intentionally treats Codex as a pure text/JSON completion backend:
it asks ``codex exec`` to run read-only, ephemeral, and with project rules
ignored so PIPI agents get a final answer instead of a coding session.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any


class CodexCLIError(RuntimeError):
    pass


DEFAULT_DISABLED_FEATURES = [
    "plugins",
    "apps",
    "browser_use",
    "browser_use_external",
    "computer_use",
    "tool_search",
    "multi_agent",
    "image_generation",
]


class CodexCLIClient:
    """LLM client backed by ``codex exec``."""

    def __init__(
        self,
        model: str = "gpt-5.5",
        bin_path: str | None = None,
        timeout: int | None = None,
    ):
        self.model = model
        self.bin = (
            bin_path
            or os.getenv("CODEX_CLI_PATH")
            or shutil.which("codex")
            or "/Applications/Codex.app/Contents/Resources/codex"
        )
        self.timeout = timeout or int(
            os.getenv("PIPI_CODEX_CLI_TIMEOUT_SECONDS")
            or os.getenv("PIPI_CLI_TIMEOUT_SECONDS")
            or os.getenv("PIPI_OPENAI_TIMEOUT_SECONDS")
            or "180"
        )
        self.reasoning_effort = (
            os.getenv("PIPI_CODEX_REASONING_EFFORT")
            or os.getenv("PIPI_CODEX_CLI_REASONING_EFFORT")
            or "none"
        ).strip()
        self.ignore_user_config = os.getenv("PIPI_CODEX_IGNORE_USER_CONFIG", "1") != "0"
        self.disabled_features = self._disabled_features()
        self.max_attempts = max(1, int(os.getenv("PIPI_CODEX_CLI_MAX_ATTEMPTS", "1")))
        if not Path(self.bin).exists():
            raise CodexCLIError(f"codex CLI 未找到: {self.bin}")

    @staticmethod
    def _disabled_features() -> list[str]:
        if os.getenv("PIPI_CODEX_DISABLE_AGENT_FEATURES", "1") == "0":
            return []
        raw = os.getenv("PIPI_CODEX_DISABLED_FEATURES")
        if not raw:
            return list(DEFAULT_DISABLED_FEATURES)
        return [item.strip() for item in raw.replace(";", ",").split(",") if item.strip()]

    @staticmethod
    def _messages_to_text(messages: list[dict] | str) -> str:
        if isinstance(messages, str):
            return messages
        parts: list[str] = []
        for message in messages:
            if not isinstance(message, dict):
                parts.append(str(message))
                continue
            role = message.get("role", "user")
            content = message.get("content", "")
            if isinstance(content, list):
                content = "\n".join(
                    block.get("text", "") for block in content if isinstance(block, dict)
                )
            parts.append(f"[{role}] {content}" if role != "user" else str(content))
        return "\n\n".join(parts)

    @staticmethod
    def _extract_total_tokens(text: str) -> int:
        matches = re.findall(r"tokens used\s*\n\s*([0-9,]+)", text or "", flags=re.I)
        if not matches:
            return 0
        try:
            return int(matches[-1].replace(",", ""))
        except Exception:
            return 0

    def _prompt(self, messages: list[dict] | str, system: str | None, json_mode: bool) -> str:
        user_text = self._messages_to_text(messages)
        json_hint = ""
        if json_mode:
            json_hint = "\n\nIMPORTANT: 严格输出合法 JSON，不要包裹任何 markdown 代码块标记。"
        system_block = f"\n\nSYSTEM INSTRUCTIONS:\n{system.strip()}\n" if system else ""
        return (
            "You are a pure LLM completion backend for the PIPI video pipeline.\n"
            "Do not inspect files, run commands, call tools, or modify the workspace.\n"
            "Return only the requested answer content.\n"
            f"{system_block}\nUSER TASK:\n{user_text}{json_hint}"
        )

    def chat(
        self,
        messages: list[dict] | str,
        system: str | None = None,
        json_mode: bool = False,
        max_tokens: int = 4096,
        temperature: float = 0.7,
        cache_system: bool = True,
        json_schema: dict | None = None,
    ) -> tuple[str, dict]:
        prompt = self._prompt(messages, system, json_mode)
        cwd = os.getenv("PIPI_CODEX_WORKDIR") or str(Path.cwd())

        last_error: Exception | None = None
        t0 = time.time()
        for attempt in range(1, self.max_attempts + 1):
            out_path = Path(tempfile.mkstemp(prefix="pipi_codex_", suffix=".txt")[1])
            schema_path: Path | None = None
            try:
                cmd = [
                    self.bin,
                    "exec",
                    "-m",
                    self.model,
                    "--sandbox",
                    "read-only",
                    "--skip-git-repo-check",
                    "--ephemeral",
                    "-C",
                    cwd,
                    "-o",
                    str(out_path),
                ]
                if self.ignore_user_config:
                    cmd.append("--ignore-user-config")
                for feature in self.disabled_features:
                    cmd.extend(["--disable", feature])
                if self.reasoning_effort:
                    cmd.extend(["-c", f"model_reasoning_effort={self.reasoning_effort}"])
                if os.getenv("PIPI_CODEX_IGNORE_RULES", "1") != "0":
                    cmd.append("--ignore-rules")
                if json_schema:
                    fd, raw_schema_path = tempfile.mkstemp(prefix="pipi_codex_schema_", suffix=".json")
                    schema_path = Path(raw_schema_path)
                    with os.fdopen(fd, "w", encoding="utf-8") as fh:
                        json.dump(json_schema, fh, ensure_ascii=False)
                    cmd.extend(["--output-schema", str(schema_path)])
                cmd.append("-")

                proc = subprocess.run(
                    cmd,
                    input=prompt,
                    capture_output=True,
                    text=True,
                    timeout=self.timeout,
                )
                raw_log = "\n".join(part for part in [proc.stdout, proc.stderr] if part)
                result = out_path.read_text(encoding="utf-8").strip() if out_path.exists() else ""
                if proc.returncode != 0:
                    raise CodexCLIError(f"codex CLI 失败 (rc={proc.returncode}): {(raw_log or result)[:500]}")
                if not result:
                    raise CodexCLIError(f"codex CLI 未返回最终消息: {raw_log[:500]}")

                latency = time.time() - t0
                return result, {
                    "model": self.model,
                    "provider": "codex_cli",
                    "via": "codex_cli",
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "total_tokens": self._extract_total_tokens(raw_log),
                    "latency_seconds": round(latency, 2),
                    "yuan": 0.0,
                    "attempts": attempt,
                    "timeout_seconds": self.timeout,
                    "reasoning_effort": self.reasoning_effort,
                    "ignore_user_config": self.ignore_user_config,
                    "disabled_features": self.disabled_features,
                    "prompt_chars": len(prompt),
                }
            except subprocess.TimeoutExpired as e:
                last_error = CodexCLIError(
                    "codex CLI 超时 "
                    f"({self.timeout}s, model={self.model}, "
                    f"reasoning={self.reasoning_effort or 'default'}, "
                    f"ignore_user_config={self.ignore_user_config})"
                )
                if attempt >= self.max_attempts:
                    break
                time.sleep(min(3, attempt))
            except CodexCLIError as e:
                last_error = e
                if attempt >= self.max_attempts:
                    break
                time.sleep(min(3, attempt))
            finally:
                out_path.unlink(missing_ok=True)
                if schema_path:
                    schema_path.unlink(missing_ok=True)

        raise CodexCLIError(str(last_error or "codex CLI request failed"))

    def chat_json(
        self,
        messages: list[dict] | str,
        system: str | None = None,
        max_tokens: int = 4096,
        temperature: float = 0.4,
    ) -> tuple[Any, dict]:
        text, meta = self.chat(
            messages=messages,
            system=system,
            json_mode=True,
            max_tokens=max_tokens,
            temperature=temperature,
        )
        text = text.strip()
        if text.startswith("```"):
            text = text.split("```", 2)[1]
            if text.startswith("json"):
                text = text[4:].strip()
            text = text.rsplit("```", 1)[0].strip()
        try:
            return json.loads(text, strict=False), meta
        except json.JSONDecodeError:
            pass

        decoder = json.JSONDecoder(strict=False)
        for opening in ("{", "["):
            for i, char in enumerate(text):
                if char != opening:
                    continue
                try:
                    obj, _ = decoder.raw_decode(text[i:])
                    return obj, meta
                except Exception:
                    continue
        raise CodexCLIError(f"codex CLI did not return valid JSON: {text[:200]}")
