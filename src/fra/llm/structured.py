"""Get a validated pydantic object out of an LLM, with exactly one repair attempt.

Structured output means asking the model for JSON that matches a schema, then checking
it in code. Even with API-side schema enforcement, the result must be validated: the
provider may support only part of JSON Schema, and our models add rules (closed
vocabularies, value ranges) that the API cannot enforce.

If validation fails, we send the error back once ("field X is missing") and let the
model correct itself. A second failure stops the run: endless repair loops cost money
and hide real problems.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from fra.errors import LLMOutputError
from fra.llm.types import LLMClient, LLMResponse, Message

T = TypeVar("T", bound=BaseModel)

_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL)


def extract_json(text: str) -> Any:
    """Parse JSON, tolerating a Markdown code fence around it (a common model habit)."""
    match = _FENCE.match(text)
    return json.loads(match.group(1) if match else text)


def complete_structured(
    client: LLMClient,
    messages: list[Message],
    model_cls: type[T],
    *,
    schema_name: str,
    temperature: float = 0.2,
    on_response: Callable[[LLMResponse, str], None] = lambda r, step: None,
    step: str = "llm",
) -> T:
    schema = model_cls.model_json_schema()
    conversation = list(messages)

    for attempt in (1, 2):
        response = client.complete(conversation, json_schema=schema, schema_name=schema_name, temperature=temperature)
        on_response(response, step if attempt == 1 else f"{step}_repair")
        try:
            return model_cls.model_validate(extract_json(response.text))
        except (json.JSONDecodeError, ValidationError) as exc:
            if attempt == 2:
                raise LLMOutputError(f"{schema_name}: invalid output after one repair attempt: {exc}") from exc
            conversation += [
                Message(role="assistant", content=response.text),
                Message(
                    role="user",
                    content=(
                        "Your previous answer was not valid for the required JSON schema. "
                        f"Error:\n{exc}\nReturn only the corrected JSON object."
                    ),
                ),
            ]
    raise AssertionError("unreachable")  # pragma: no cover
