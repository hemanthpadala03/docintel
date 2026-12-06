"""OpenAI-compatible chat client (Groq by default) with retries, a fallback model and token accounting."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any

from docintel.config import get_settings


class LLMUnavailable(RuntimeError):
    pass


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    calls: int = 0
    seconds: float = 0.0
    models: list[str] = field(default_factory=list)

    def add(self, other: Usage) -> None:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.calls += other.calls
        self.seconds += other.seconds
        self.models += [m for m in other.models if m not in self.models]

    def to_dict(self) -> dict:
        return {"input_tokens": self.input_tokens, "output_tokens": self.output_tokens, "llm_calls": self.calls,
                "llm_seconds": round(self.seconds, 3), "models": self.models}


def _retry_after(exc: Exception) -> float | None:
    resp = getattr(exc, "response", None)
    headers = getattr(resp, "headers", None) or {}
    if headers.get("retry-after"):
        try:
            return float(headers["retry-after"])
        except ValueError:
            pass
    m = re.search(r"try again in (?:(\d+)m)?([\d.]+)(ms|s)", str(exc))
    if m:
        mins, num, unit = m.groups()
        secs = float(num) / (1000 if unit == "ms" else 1)
        return secs + 60 * int(mins or 0)
    return None


class ChatClient:
    def __init__(self, api_key: str | None = None, model: str | None = None, fallback_model: str | None = None,
                 base_url: str | None = None, max_wait: float = 20.0, sleep=time.sleep):
        s = get_settings()
        self.api_key = api_key or s.llm_api_key
        if not self.api_key:
            raise LLMUnavailable("no LLM API key configured (set GROQ_API_KEY)")
        from openai import OpenAI

        self.model = model or s.llm_model
        self.fallback_model = fallback_model if fallback_model is not None else s.llm_fallback_model
        self.client = OpenAI(api_key=self.api_key, base_url=base_url or s.llm_base_url, max_retries=0, timeout=60)
        self.max_wait = max_wait
        self.sleep = sleep

    def complete(self, messages: list[dict], *, json_mode: bool = False, tools: list[dict] | None = None,
                 temperature: float = 0.0, max_tokens: int = 1200) -> tuple[Any, Usage]:
        """One chat completion. Returns (message, usage). Waits on short rate limits, then falls back."""
        usage = Usage()
        models = [self.model]
        if self.fallback_model and self.fallback_model != self.model:
            models.append(self.fallback_model)
        last: Exception | None = None
        for model in models:
            use_json_mode = json_mode
            for attempt in range(8):
                kwargs: dict[str, Any] = {"model": model, "messages": messages, "temperature": temperature,
                                          "max_tokens": max_tokens}
                if model.startswith("openai/gpt-oss"):
                    # Reasoning models spend hidden tokens before the answer; keep that short and leave room.
                    kwargs["reasoning_effort"] = "low"
                    kwargs["max_tokens"] = max(max_tokens, 4000)
                if use_json_mode:
                    kwargs["response_format"] = {"type": "json_object"}
                if tools:
                    kwargs["tools"] = tools
                t0 = time.perf_counter()
                try:
                    resp = self.client.chat.completions.create(**kwargs)
                except Exception as exc:  # noqa: BLE001 - provider errors vary; classify below
                    last = exc
                    status = getattr(exc, "status_code", None)
                    wait = _retry_after(exc)
                    if status == 429 and wait is not None and wait <= self.max_wait:
                        self.sleep(wait + 0.5)
                        continue
                    if status in (429, 404, 503) or "model" in str(exc).lower() and status == 400:
                        break  # try the fallback model
                    if status == 400 and use_json_mode and "json" in str(exc).lower():
                        # The provider rejected the model's JSON. Retry once in JSON mode, then once as plain
                        # text: complete_json() still extracts and parses the object from the reply.
                        if attempt >= 1:
                            use_json_mode = False
                        continue
                    raise
                usage.seconds += time.perf_counter() - t0
                usage.calls += 1
                if resp.usage:
                    usage.input_tokens += resp.usage.prompt_tokens or 0
                    usage.output_tokens += resp.usage.completion_tokens or 0
                usage.models.append(model)
                return resp.choices[0].message, usage
        raise LLMUnavailable(f"LLM request failed: {last}")

    def complete_json(self, messages: list[dict], **kw) -> tuple[dict, Usage]:
        msg, usage = self.complete(messages, json_mode=True, **kw)
        text = (msg.content or "").strip()
        try:
            return json.loads(text), usage
        except json.JSONDecodeError:
            m = re.search(r"\{.*\}", text, re.S)
            if m:
                return json.loads(m.group(0)), usage
            raise
