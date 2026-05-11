"""Claude Code CLI 包装 - 用你订阅版的 opus 4.7

用法等价于 ClaudeClient，但走 subprocess `claude -p` 不消耗 API key。
要求：
  - 已 `claude login` 过（缓存在 ~/.claude/）
  - PATH 中有 `claude` 可执行（默认 ~/.local/bin/claude）
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from typing import Any


class ClaudeCLIError(RuntimeError):
    pass


class ClaudeCLIClient:
    """与 ClaudeClient 同接口的 CLI 实现"""

    def __init__(
        self,
        model: str = "opus",
        bin_path: str | None = None,
        timeout: int | None = None,
    ):
        self.model = model
        self.bin = bin_path or os.getenv("CLAUDE_CLI_PATH") or shutil.which("claude") or "/Users/sylvan/.local/bin/claude"
        self.timeout = timeout or int(os.getenv("PIPI_CLI_TIMEOUT_SECONDS", "45"))
        self.max_attempts = max(1, int(os.getenv("PIPI_CLI_MAX_ATTEMPTS", "1")))
        if not os.path.exists(self.bin):
            raise ClaudeCLIError(f"claude CLI 未找到: {self.bin}")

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
        """通用 chat 接口（与 ClaudeClient 同签名）"""

        # 拼接消息：CLI 模式下用一个 user prompt（messages 合并）
        if isinstance(messages, str):
            user_text = messages
        else:
            parts = []
            for m in messages:
                if isinstance(m, dict):
                    role = m.get("role", "user")
                    content = m.get("content", "")
                    if isinstance(content, list):
                        # 兼容 anthropic 风格的 blocks
                        content = "\n".join(b.get("text", "") for b in content if isinstance(b, dict))
                    parts.append(f"[{role}] {content}" if role != "user" else content)
                else:
                    parts.append(str(m))
            user_text = "\n\n".join(parts)

        if json_mode:
            json_hint = "\n\nIMPORTANT: 严格输出合法 JSON，不要包裹任何 markdown 代码块标记。"
            user_text = user_text + json_hint

        cmd = [
            self.bin, "-p",
            "--no-session-persistence",
            "--disable-slash-commands",
            "--allowed-tools", "",                  # 禁用所有 tool
            "--output-format", "json",
            "--model", self.model,
        ]
        if system:
            cmd.extend(["--append-system-prompt", system])
        if json_schema:
            cmd.extend(["--json-schema", json.dumps(json_schema)])

        t0 = time.time()
        last_error: ClaudeCLIError | None = None
        proc = None
        for attempt in range(1, self.max_attempts + 1):
            try:
                proc = subprocess.run(
                    cmd, input=user_text, capture_output=True, text=True,
                    timeout=self.timeout,
                )
                last_error = None
                break
            except subprocess.TimeoutExpired:
                last_error = ClaudeCLIError(
                    f"claude CLI 超时 ({self.timeout}s, attempt={attempt}/{self.max_attempts})"
                )
        if last_error is not None:
            raise last_error
        if proc is None:
            raise ClaudeCLIError("claude CLI 未返回结果")

        latency = time.time() - t0
        raw = (proc.stdout or proc.stderr or "").strip()
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as e:
            if proc.returncode != 0:
                raise ClaudeCLIError(f"claude CLI 失败 (rc={proc.returncode}): {raw[:300]}")
            raise ClaudeCLIError(f"CLI JSON 解析失败: {e}; raw[:300]={raw[:300]}")

        if payload.get("is_error", False):
            err = payload.get("result") or payload.get("error", "unknown")
            status = payload.get("api_error_status")
            prefix = f"Claude CLI API error {status}" if status else "CLI returned error"
            raise ClaudeCLIError(f"{prefix}: {err[:300]}")

        if proc.returncode != 0:
            raise ClaudeCLIError(f"claude CLI 失败 (rc={proc.returncode}): {raw[:300]}")

        text = payload.get("result", "")
        usage = payload.get("usage", {})
        meta = {
            "model": self.model,
            "provider": "claude_cli",
            "input_tokens": usage.get("input_tokens", 0),
            "output_tokens": usage.get("output_tokens", 0),
            "cache_read_tokens": usage.get("cache_read_input_tokens", 0),
            "cache_create_tokens": usage.get("cache_creation_input_tokens", 0),
            "latency_seconds": round(latency, 2),
            "yuan": 0.0,        # 订阅版不额外计费
            "session_id": payload.get("session_id"),
            "via": "cli",
        }
        return text, meta

    def chat_json(
        self,
        messages: list[dict] | str,
        system: str | None = None,
        max_tokens: int = 4096,
        temperature: float = 0.4,
    ) -> tuple[Any, dict]:
        text, meta = self.chat(
            messages=messages, system=system, json_mode=True,
            max_tokens=max_tokens, temperature=temperature,
        )
        text = text.strip()
        if text.startswith("```"):
            text = text.split("```", 2)[1]
            if text.startswith("json"):
                text = text[4:].strip()
            text = text.rsplit("```", 1)[0].strip()
        # 多策略解析（处理控制字符 / 字符串中的 newline）
        try:
            return json.loads(text, strict=False), meta
        except json.JSONDecodeError:
            pass
        # 优先匹配第一个 { 开头的对象，再尝试 [
        decoder = json.JSONDecoder(strict=False)
        for opening in ("{", "["):
            for i in range(len(text)):
                if text[i] == opening:
                    try:
                        obj, _ = decoder.raw_decode(text[i:])
                        return obj, meta
                    except Exception:
                        continue
        raise ClaudeCLIError(f"CLI did not return valid JSON: {text[:200]}")
