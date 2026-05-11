"""Claude API 客户端 - 所有 agent 调用 LLM 都通过这里

设计：
- 统一接口 chat(messages, system, json_mode, tools)
- 自动重试、tokens/cost 记账
- 支持 prompt cache（system 和大段固定上下文）
- 默认走官方 API，可通过 OPENAI_BASE_URL 走兼容代理
"""
from __future__ import annotations

import json
import os
import time
from typing import Any

from anthropic import Anthropic
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

# 极简价格表（人民币换算 ≈ 1 USD = 7.2）
USD2CNY = 7.2
PRICES = {
    "claude-opus-4-7": {"in": 15.0, "out": 75.0},          # USD per 1M tokens
    "claude-sonnet-4-6": {"in": 3.0, "out": 15.0},
    "claude-haiku-4-5-20251001": {"in": 0.8, "out": 4.0},
}


class ClaudeClient:
    def __init__(self, model: str = "claude-opus-4-7", base_url: str | None = None):
        self.model = model
        self.base_url = base_url or os.getenv("OPENAI_BASE_URL")
        api_key = os.getenv("ANTHROPIC_API_KEY")
        if not api_key:
            raise RuntimeError("ANTHROPIC_API_KEY not set")
        kwargs = {"api_key": api_key}
        if self.base_url:
            kwargs["base_url"] = self.base_url
        self.client = Anthropic(**kwargs)

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type(Exception),
        reraise=True,
    )
    def chat(
        self,
        messages: list[dict] | str,
        system: str | None = None,
        json_mode: bool = False,
        max_tokens: int = 4096,
        temperature: float = 0.7,
        cache_system: bool = True,
    ) -> tuple[str, dict]:
        """通用 chat 接口

        Returns:
            (content_text, meta) where meta = {input_tokens, output_tokens, yuan, ...}
        """
        if isinstance(messages, str):
            messages = [{"role": "user", "content": messages}]

        # JSON 模式：把要求加到 system
        if json_mode:
            json_hint = "\n\n严格输出合法 JSON，不要包裹任何 markdown 代码块标记。"
            system = (system or "") + json_hint

        kwargs: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": messages,
        }
        if system:
            if cache_system and len(system) > 1024:
                # 启用 prompt cache (system 必须是 list-of-blocks 形式)
                kwargs["system"] = [
                    {
                        "type": "text",
                        "text": system,
                        "cache_control": {"type": "ephemeral"},
                    }
                ]
            else:
                kwargs["system"] = system

        t0 = time.time()
        resp = self.client.messages.create(**kwargs)
        latency = time.time() - t0

        text = "".join(block.text for block in resp.content if hasattr(block, "text"))

        in_tokens = resp.usage.input_tokens
        out_tokens = resp.usage.output_tokens
        cache_read = getattr(resp.usage, "cache_read_input_tokens", 0) or 0
        cache_create = getattr(resp.usage, "cache_creation_input_tokens", 0) or 0

        prices = PRICES.get(self.model, PRICES["claude-haiku-4-5-20251001"])
        cost_usd = (
            in_tokens * prices["in"] / 1_000_000
            + out_tokens * prices["out"] / 1_000_000
            + cache_read * prices["in"] * 0.1 / 1_000_000      # cache 读 10%
            + cache_create * prices["in"] * 1.25 / 1_000_000   # cache 写 +25%
        )

        meta = {
            "model": self.model,
            "provider": "anthropic",
            "via": "anthropic",
            "input_tokens": in_tokens,
            "output_tokens": out_tokens,
            "cache_read_tokens": cache_read,
            "cache_create_tokens": cache_create,
            "latency_seconds": round(latency, 2),
            "yuan": round(cost_usd * USD2CNY, 4),
        }
        return text, meta

    def chat_json(
        self,
        messages: list[dict] | str,
        system: str | None = None,
        max_tokens: int = 4096,
        temperature: float = 0.4,
    ) -> tuple[Any, dict]:
        """JSON 输出版本 - 自动解析"""
        text, meta = self.chat(
            messages=messages,
            system=system,
            json_mode=True,
            max_tokens=max_tokens,
            temperature=temperature,
        )
        # 容错解析
        text = text.strip()
        if text.startswith("```"):
            text = text.split("```", 2)[1]
            if text.startswith("json"):
                text = text[4:].strip()
            text = text.rsplit("```", 1)[0].strip()
        try:
            return json.loads(text), meta
        except json.JSONDecodeError:
            # 尝试找第一个 { 或 [
            for i, c in enumerate(text):
                if c in "{[":
                    try:
                        return json.loads(text[i:]), meta
                    except Exception:
                        pass
            raise ValueError(f"LLM did not return valid JSON: {text[:200]}")
