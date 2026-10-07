"""Provider-neutral LLM types. The rest of the app only ever sees these.

Phase 1 uses plain chat messages and structured (JSON) output. Phase 2 adds tool calling:
the model may answer with requests to run named tools (`ToolCall`) instead of text. These
types only describe that conversation. Parsing the arguments and running a tool belong to
the agent code, never to the LLM layer.
"""

from __future__ import annotations

from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field


class ToolSpec(BaseModel):
    """A tool the model may ask for: what it is called, what it does, what arguments it takes."""

    name: str
    description: str
    parameters: dict[str, Any]     # JSON Schema of the arguments (flat: no oneOf, no recursion)


class ToolCall(BaseModel):
    """One request from the model to run a tool. The model only asks; our code decides and runs."""

    id: str                        # pairs this request with its result message
    name: str
    arguments: str                 # JSON text exactly as the model wrote it: may be malformed or invalid
    # Anything else the provider attached to the call. Opaque to the app; the adapter that
    # produced it sends it back unchanged when the call is replayed in the next request.
    provider_extra: dict[str, Any] = Field(default_factory=dict)


class Message(BaseModel):
    role: Literal["system", "user", "assistant", "tool"]
    content: str
    tool_calls: list[ToolCall] = Field(default_factory=list)   # assistant turns that requested tools
    tool_call_id: str | None = None                            # tool turns: which request this result answers


class Usage(BaseModel):
    input_tokens: int = 0          # everything we sent (prompt, instructions, data)
    output_tokens: int = 0         # everything generated and billed, INCLUDING hidden thinking
    reasoning_tokens: int = 0      # the thinking part of output_tokens, when the provider reports it
    cached_input_tokens: int = 0   # input tokens served from the provider's prompt cache


class LLMResponse(BaseModel):
    text: str
    tool_calls: list[ToolCall] = Field(default_factory=list)   # empty unless the model asked for tools
    model: str
    finish_reason: str | None
    usage: Usage
    latency_ms: int
    cost_usd: float | None          # estimated at paid list price; None if the model isn't in pricing.py
    raw: dict[str, Any] = Field(default_factory=dict, exclude=True)  # full provider response, for debugging


class LLMClient(Protocol):
    """The one interface the application depends on (ADR-0001)."""

    model: str

    def complete(
        self,
        messages: list[Message],
        *,
        json_schema: dict[str, Any] | None = None,
        schema_name: str = "response",
        temperature: float = 0.2,
        tools: list[ToolSpec] | None = None,
    ) -> LLMResponse:
        """Send messages; if `json_schema` is given, ask for JSON matching it.

        If `tools` is given, the model may answer with `tool_calls` instead of text.
        `tools` and `json_schema` cannot be combined in one call.
        """
        ...
