"""OpenAI-compatible chat client.

This covers DeepSeek, Qwen, Kimi, OpenAI-compatible gateways, and local Ollama
servers that expose ``/v1/chat/completions``.
"""
from __future__ import annotations

import json
import os
import time
from typing import Any

import httpx


class OpenAICompatibleError(RuntimeError):
    pass


class OpenAICompatibleClient:
    def __init__(
        self,
        model: str | None = None,
        base_url: str | None = None,
        api_key: str | None = None,
        provider: str = "openai_compatible",
    ):
        self.model = model or os.getenv("PIPI_MODEL_PRIMARY") or os.getenv("OPENAI_MODEL") or "deepseek-chat"
        self.base_url = (base_url or os.getenv("OPENAI_BASE_URL") or "http://localhost:11434/v1").rstrip("/")
        self.api_key = api_key or os.getenv("OPENAI_API_KEY") or os.getenv("PIPI_OPENAI_API_KEY") or "ollama"
        self.timeout = float(os.getenv("PIPI_OPENAI_TIMEOUT_SECONDS", "45"))
        self.max_attempts = max(1, int(os.getenv("PIPI_OPENAI_MAX_ATTEMPTS", "1")))
        self.provider = provider

    def _endpoint(self) -> str:
        if self.base_url.endswith("/chat/completions"):
            return self.base_url
        if self.base_url.endswith("/v1"):
            return f"{self.base_url}/chat/completions"
        return f"{self.base_url}/v1/chat/completions"

    @staticmethod
    def _normalize_messages(messages: list[dict] | str, system: str | None, json_mode: bool) -> list[dict]:
        out: list[dict] = []
        if system:
            out.append({"role": "system", "content": system})
        if isinstance(messages, str):
            user_text = messages
            if json_mode:
                user_text += "\n\nIMPORTANT: 严格输出合法 JSON，不要包裹任何 markdown 代码块标记。"
            out.append({"role": "user", "content": user_text})
            return out

        for message in messages:
            if not isinstance(message, dict):
                out.append({"role": "user", "content": str(message)})
                continue
            content = message.get("content", "")
            if isinstance(content, list):
                content = "\n".join(
                    block.get("text", "") for block in content if isinstance(block, dict)
                )
            out.append({"role": message.get("role", "user"), "content": str(content)})
        if json_mode:
            out.append({"role": "user", "content": "请严格输出合法 JSON，不要包裹 markdown 代码块。"})
        return out

    def chat(
        self,
        messages: list[dict] | str,
        system: str | None = None,
        json_mode: bool = False,
        max_tokens: int = 4096,
        temperature: float = 0.7,
        cache_system: bool = True,
    ) -> tuple[str, dict]:
        errors: list[str] = []
        for attempt in range(1, self.max_attempts + 1):
            try:
                return self._chat_once(
                    messages=messages,
                    system=system,
                    json_mode=json_mode,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    attempt=attempt,
                )
            except (httpx.HTTPError, OpenAICompatibleError) as e:
                errors.append(str(e)[:240])
                if attempt >= self.max_attempts:
                    detail = "; ".join(errors[-3:])
                    raise OpenAICompatibleError(
                        f"{self.provider} request failed after {self.max_attempts} attempt(s) "
                        f"(timeout={self.timeout}s): {detail}"
                    ) from e
                time.sleep(min(5, attempt))
        raise OpenAICompatibleError(f"{self.provider} request failed unexpectedly")

    def _chat_once(
        self,
        *,
        messages: list[dict] | str,
        system: str | None,
        json_mode: bool,
        max_tokens: int,
        temperature: float,
        attempt: int,
    ) -> tuple[str, dict]:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": self._normalize_messages(messages, system, json_mode),
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if json_mode and os.getenv("PIPI_OPENAI_RESPONSE_FORMAT", "0") == "1":
            payload["response_format"] = {"type": "json_object"}

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        t0 = time.time()
        timeout = httpx.Timeout(
            self.timeout,
            connect=min(10.0, self.timeout),
            write=min(20.0, self.timeout),
            pool=min(10.0, self.timeout),
        )
        with httpx.Client(timeout=timeout, follow_redirects=True) as client:
            resp = client.post(self._endpoint(), headers=headers, json=payload)
            if (
                resp.status_code == 400
                and "max_tokens" in resp.text
                and "max_completion_tokens" in resp.text
            ):
                payload["max_completion_tokens"] = payload.pop("max_tokens")
                resp = client.post(self._endpoint(), headers=headers, json=payload)
        latency = time.time() - t0
        if resp.status_code >= 400:
            raise OpenAICompatibleError(f"OpenAI-compatible API failed {resp.status_code}: {resp.text[:500]}")

        data = resp.json()
        try:
            text = data["choices"][0]["message"]["content"] or ""
        except Exception as e:
            raise OpenAICompatibleError(f"Unexpected response shape: {e}; raw={str(data)[:500]}")

        usage = data.get("usage") or {}
        return text, {
            "model": self.model,
            "input_tokens": int(usage.get("prompt_tokens") or 0),
            "output_tokens": int(usage.get("completion_tokens") or 0),
            "latency_seconds": round(latency, 2),
            "yuan": 0.0,
            "via": "openai_compatible",
            "provider": self.provider,
            "base_url": self.base_url,
            "attempts": attempt,
            "timeout_seconds": self.timeout,
        }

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
                if char == opening:
                    try:
                        obj, _ = decoder.raw_decode(text[i:])
                        return obj, meta
                    except Exception:
                        continue
        raise OpenAICompatibleError(f"LLM did not return valid JSON: {text[:200]}")
