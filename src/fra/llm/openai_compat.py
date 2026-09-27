"""Adapter for any OpenAI-compatible Chat Completions API (Gemini, DeepSeek, Groq, OpenRouter, OpenAI).

This is the ONLY module that knows the provider's wire format. What one call looks like:

    POST {base_url}/chat/completions
    Authorization: Bearer <API key>
    {"model": "gemini-3.1-flash-lite",
     "messages": [{"role": "system", "content": "..."}, {"role": "user", "content": "..."}],
     "temperature": 0.2,
     "response_format": {"type": "json_schema", "json_schema": {"name": "...", "schema": {...}}}}

    → {"choices": [{"message": {"content": "{...json...}"}, "finish_reason": "stop"}],
       "usage": {"prompt_tokens": 1234, "completion_tokens": 256, "total_tokens": 1490}}

The API is stateless: it remembers nothing between calls, so every call carries the
full conversation. That is why input tokens (and cost) grow with each step of a run.
"""

from __future__ import annotations

import json
import time
from typing import Any

import httpx

from fra.data.http import EventSink, _noop, send_with_retries
from fra.errors import InvalidRequest, SourceFormatError
from fra.llm.pricing import estimate_cost
from fra.llm.types import LLMResponse, Message, Usage


def inline_refs(schema: dict[str, Any]) -> dict[str, Any]:
    """Replace `$ref` pointers with the referenced definitions.

    pydantic puts nested models under `$defs` and points to them with `$ref`. Some
    providers (including Gemini's compatibility layer) support only a subset of JSON
    Schema, so we send a flat, self-contained schema. Our schemas are never recursive.
    """
    defs = schema.get("$defs", {})

    def resolve(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                name = node["$ref"].split("/")[-1]
                return resolve(defs[name])
            return {k: resolve(v) for k, v in node.items() if k != "$defs"}
        if isinstance(node, list):
            return [resolve(x) for x in node]
        return node

    return resolve(schema)


class OpenAICompatClient:
    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        structured_output: str = "json_schema",
        reasoning_effort: str | None = None,
        timeout_seconds: float = 120.0,
        max_retries: int = 3,
        transport: httpx.BaseTransport | None = None,
        sleep=time.sleep,
        on_event: EventSink = _noop,
    ):
        self.model = model
        self.url = f"{base_url.rstrip('/')}/chat/completions"
        self.structured_output = structured_output
        self.reasoning_effort = reasoning_effort
        self.max_retries = max_retries
        self._sleep = sleep
        self.on_event = on_event
        self._client = httpx.Client(
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            timeout=httpx.Timeout(timeout_seconds, connect=5.0),
            transport=transport,
        )

    # -- request building -----------------------------------------------------------------

    def build_payload(
        self, messages: list[Message], json_schema: dict[str, Any] | None, schema_name: str, temperature: float
    ) -> dict[str, Any]:
        msgs = [m.model_dump() for m in messages]
        payload: dict[str, Any] = {"model": self.model, "messages": msgs, "temperature": temperature}
        if self.reasoning_effort:
            payload["reasoning_effort"] = self.reasoning_effort
        if json_schema is not None:
            flat = inline_refs(json_schema)
            if self.structured_output == "json_schema":
                # The API constrains generation to the schema.
                payload["response_format"] = {"type": "json_schema", "json_schema": {"name": schema_name, "schema": flat}}
            else:
                # Weaker mode: ask for any JSON and describe the schema in the prompt.
                payload["response_format"] = {"type": "json_object"}
                instruction = (
                    "Respond with a single JSON object that conforms to this JSON Schema:\n"
                    + json.dumps(flat, ensure_ascii=False)
                )
                msgs.append({"role": "user", "content": instruction})
        return payload

    # -- the call ---------------------------------------------------------------------------

    def complete(
        self,
        messages: list[Message],
        *,
        json_schema: dict[str, Any] | None = None,
        schema_name: str = "response",
        temperature: float = 0.2,
    ) -> LLMResponse:
        try:
            return self._complete_once(messages, json_schema, schema_name, temperature)
        except InvalidRequest as exc:
            # Graceful degradation for two known provider differences (logged, never silent):
            text = str(exc).lower()
            if self.reasoning_effort and "reasoning" in text:
                self.on_event({"event": "llm_fallback", "reason": "provider rejected reasoning_effort; dropping it"})
                self.reasoning_effort = None
                return self._complete_once(messages, json_schema, schema_name, temperature)
            if json_schema is not None and self.structured_output == "json_schema":
                self.on_event({"event": "llm_fallback", "reason": "provider rejected json_schema; using json_object"})
                self.structured_output = "json_object"
                return self._complete_once(messages, json_schema, schema_name, temperature)
            raise

    def _complete_once(
        self, messages: list[Message], json_schema: dict[str, Any] | None, schema_name: str, temperature: float
    ) -> LLMResponse:
        payload = self.build_payload(messages, json_schema, schema_name, temperature)
        started = time.monotonic()
        response = send_with_retries(
            lambda: self._client.post(self.url, json=payload),
            url=self.url,
            max_retries=self.max_retries,
            sleep=self._sleep,
            on_event=self.on_event,
        )
        latency_ms = round((time.monotonic() - started) * 1000)
        return self.parse_response(response.json(), latency_ms)

    def parse_response(self, data: dict[str, Any], latency_ms: int) -> LLMResponse:
        try:
            choice = data["choices"][0]
            text = choice["message"].get("content") or ""
        except (KeyError, IndexError, TypeError) as exc:
            raise SourceFormatError(f"Unexpected LLM response shape: {str(data)[:500]}") from exc

        u = data.get("usage") or {}
        prompt = int(u.get("prompt_tokens") or 0)
        completion = int(u.get("completion_tokens") or 0)
        total = int(u.get("total_tokens") or 0)
        reasoning = int((u.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0)
        cached = int((u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
        # Providers differ on whether hidden thinking tokens are inside `completion_tokens`.
        # If total > prompt + completion, the difference is billed output we must count.
        output = max(completion, total - prompt)
        usage = Usage(input_tokens=prompt, output_tokens=output, reasoning_tokens=reasoning, cached_input_tokens=cached)

        return LLMResponse(
            text=text,
            model=self.model,
            finish_reason=choice.get("finish_reason"),
            usage=usage,
            latency_ms=latency_ms,
            cost_usd=estimate_cost(self.model, usage),
            raw=data,
        )

    def close(self) -> None:
        self._client.close()
