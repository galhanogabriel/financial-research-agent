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

Tool calling (Phase 2) uses the same endpoint. One cycle is two calls:

    1. request adds   "tools": [{"type": "function", "function": {"name": "...", "description": "...",
                                                                  "parameters": {...JSON Schema...}}}]
       response has   "message": {"content": null, "tool_calls": [{"id": "call_1", "type": "function",
                          "function": {"name": "...", "arguments": "{\"key\": \"value\"}"}}]}
    2. request repeats that assistant message and appends the result our code produced:
                      {"role": "tool", "tool_call_id": "call_1", "content": "..."}

`arguments` is a string of JSON written by the model. This module passes it on untouched:
it translates messages, it never parses arguments and never runs a tool.
"""

from __future__ import annotations

import json
import re
import time
from typing import Any

import httpx

from fra.data.http import EventSink, _noop, send_with_retries
from fra.errors import InvalidRequest, SourceFormatError
from fra.llm.pricing import estimate_cost
from fra.llm.types import LLMResponse, Message, ToolCall, ToolSpec, Usage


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


# How a provider says "I do not take this parameter". Used only next to the parameter's exact name.
_REJECTION_PHRASES = ("unsupported", "not supported", "unknown", "unrecognized", "unrecognised", "unexpected",
                      "not permitted", "not allowed", "invalid", "cannot find field")
_REASONING_EFFORT = re.compile(r"(?<![a-z0-9_])reasoning_effort(?![a-z0-9_])")


def rejects_reasoning_effort(exc: InvalidRequest) -> bool:
    """Did the provider say that `reasoning_effort` itself is what it will not accept?

    Deliberately narrow. It reads the provider's own error object, never the raw text:
    - HTTP 400 only, and the body must be JSON holding an `error` (object or text), or a
      one-element list holding that, as Google's compatibility layer sends;
    - either `error.param` is exactly `reasoning_effort`,
    - or `error.message` names `reasoning_effort` as a whole word together with a phrase
      that rejects it, and `error.param` does not blame something else.

    Anything else (the word "reasoning" alone, plain text, HTML, a cut-off body) is not a
    clear rejection: the caller raises the error instead of changing the request on a guess.
    """
    if exc.status != 400 or not exc.body:
        return False
    try:
        data = json.loads(exc.body)
    except ValueError:
        return False
    if isinstance(data, list) and len(data) == 1:
        data = data[0]
    error = data.get("error") if isinstance(data, dict) else None
    if isinstance(error, str):
        param, message = None, error
    elif isinstance(error, dict):
        param, message = error.get("param"), error.get("message")
    else:
        return False
    if param == "reasoning_effort":
        return True
    if param or not isinstance(message, str):
        return False
    text = message.lower()
    return bool(_REASONING_EFFORT.search(text)) and any(phrase in text for phrase in _REJECTION_PHRASES)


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
        self._generated_ids = 0
        self._client = httpx.Client(
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            timeout=httpx.Timeout(timeout_seconds, connect=5.0),
            transport=transport,
        )

    # -- request building -----------------------------------------------------------------

    def build_payload(
        self, messages: list[Message], json_schema: dict[str, Any] | None, schema_name: str, temperature: float,
        tools: list[ToolSpec] | None = None,
    ) -> dict[str, Any]:
        msgs = [_wire_message(m) for m in messages]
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
        if tools:
            payload["tools"] = [
                {"type": "function",
                 "function": {"name": t.name, "description": t.description, "parameters": inline_refs(t.parameters)}}
                for t in tools
            ]
        return payload

    # -- the call ---------------------------------------------------------------------------

    def complete(
        self,
        messages: list[Message],
        *,
        json_schema: dict[str, Any] | None = None,
        schema_name: str = "response",
        temperature: float = 0.2,
        tools: list[ToolSpec] | None = None,
    ) -> LLMResponse:
        if tools and json_schema is not None:
            # Not every provider accepts both in one request, and the app never needs it:
            # the model either asks for a tool or (in a separate call) returns structured output.
            raise ValueError("tools and json_schema cannot be combined in one LLM call")
        try:
            return self._complete_once(messages, json_schema, schema_name, temperature, tools)
        except InvalidRequest as exc:
            # Graceful degradation for two known provider differences (logged, never silent).
            # Each retries once, outside this `try`: if the retry fails, that error is raised.
            if self.reasoning_effort and rejects_reasoning_effort(exc):
                self.on_event({"event": "llm_fallback", "reason": "provider rejected reasoning_effort; dropping it"})
                self.reasoning_effort = None    # for the rest of the run: the provider said it does not take it
                return self._complete_once(messages, json_schema, schema_name, temperature, tools)
            if json_schema is not None and self.structured_output == "json_schema":
                self.on_event({"event": "llm_fallback", "reason": "provider rejected json_schema; using json_object"})
                self.structured_output = "json_object"
                return self._complete_once(messages, json_schema, schema_name, temperature, tools)
            raise

    def _complete_once(
        self, messages: list[Message], json_schema: dict[str, Any] | None, schema_name: str, temperature: float,
        tools: list[ToolSpec] | None = None,
    ) -> LLMResponse:
        payload = self.build_payload(messages, json_schema, schema_name, temperature, tools)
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
            text = choice["message"].get("content") or ""   # null when the model only asks for tools
            tool_calls = [self._parse_tool_call(c) for c in choice["message"].get("tool_calls") or []]
        except (KeyError, IndexError, TypeError, AttributeError) as exc:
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
            tool_calls=tool_calls,
            model=self.model,
            finish_reason=choice.get("finish_reason"),
            usage=usage,
            latency_ms=latency_ms,
            cost_usd=estimate_cost(self.model, usage),
            raw=data,
        )

    def _parse_tool_call(self, call: dict[str, Any]) -> ToolCall:
        function = call["function"]
        name = function["name"]
        if not isinstance(name, str) or not name:
            raise TypeError("tool call without a function name")
        arguments = function.get("arguments")
        if arguments is None:
            arguments = "{}"
        elif not isinstance(arguments, str):
            arguments = json.dumps(arguments, ensure_ascii=False)  # a few providers send an object
        call_id = call.get("id")
        if not isinstance(call_id, str) or not call_id:
            # Some compatibility layers omit the id. A result is paired with its request by id,
            # so we supply one that is unique for the whole conversation.
            self._generated_ids += 1
            call_id = f"fra_call_{self._generated_ids}"
        extra = {k: v for k, v in call.items() if k not in ("id", "type", "function")}
        return ToolCall(id=call_id, name=name, arguments=arguments, provider_extra=extra)

    def close(self) -> None:
        self._client.close()


def _wire_message(message: Message) -> dict[str, Any]:
    """One of our messages in the provider's format. Plain messages are just role and content."""
    wire: dict[str, Any] = {"role": message.role, "content": message.content}
    if message.tool_calls:
        if not message.content:
            wire["content"] = None  # as the provider sent it: a turn that only requests tools has no text
        wire["tool_calls"] = [
            {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": c.arguments},
             **c.provider_extra}
            for c in message.tool_calls
        ]
    if message.tool_call_id is not None:
        wire["tool_call_id"] = message.tool_call_id
    return wire
