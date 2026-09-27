"""Provider-neutral LLM types. The rest of the app only ever sees these.

Phase 1 needs plain chat messages and structured (JSON) output. Tool-call types will be
added in Phase 2, when there is code that uses them — not before.
"""

from __future__ import annotations

from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field


class Message(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class Usage(BaseModel):
    input_tokens: int = 0          # everything we sent (prompt, instructions, data)
    output_tokens: int = 0         # everything generated and billed, INCLUDING hidden thinking
    reasoning_tokens: int = 0      # the thinking part of output_tokens, when the provider reports it
    cached_input_tokens: int = 0   # input tokens served from the provider's prompt cache


class LLMResponse(BaseModel):
    text: str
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
    ) -> LLMResponse:
        """Send messages; if `json_schema` is given, ask for JSON matching it."""
        ...
