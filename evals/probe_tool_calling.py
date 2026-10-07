"""Live probe of the provider's tool calling: `uv run python evals/probe_tool_calling.py`.

The offline adapter tests prove that our code matches the documented OpenAI wire format.
They cannot prove that the configured provider behaves that way. This probe runs one real
tool cycle against the model in .env and reports what actually came back:

    request 1 (question + one toy tool)  ->  the model asks for the tool
    our code runs the toy tool           ->  results appended as `tool` messages
    request 2 (the longer conversation)  ->  the model answers in text

The toy tool returns invented warehouse codes the model cannot know, so a correct final
answer proves the tool results were read. No SEC data and nothing private is sent.

It makes 2 LLM calls (at most 4) and writes the raw requests and responses to
tests/fixtures/llm/tool_probe.json, which tests/unit/test_llm_tool_contract.py replays offline.
Run it again whenever the model or the provider changes, and review the diff before committing.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from fra.config import load_settings
from fra.errors import FraError
from fra.llm.openai_compat import OpenAICompatClient
from fra.llm.types import LLMResponse, Message, ToolSpec

DEFAULT_OUT = Path(__file__).parents[1] / "tests" / "fixtures" / "llm" / "tool_probe.json"
MAX_REQUESTS = 4

CODES = {"teal": "TK-4471", "amber": "AM-9082"}
TOOL = ToolSpec(
    name="get_warehouse_code",
    description="Return the warehouse code for one paint colour. Call it once per colour.",
    parameters={
        "type": "object",
        "properties": {"colour": {"type": "string", "description": "Colour name in lowercase, e.g. teal."}},
        "required": ["colour"],
    },
)
SYSTEM = ("You answer questions about warehouse codes. You do not know any code: get every code from the "
          "get_warehouse_code tool, then answer in one sentence that states each code exactly.")
QUESTION = "What are the warehouse codes for teal and amber?"


def run_toy_tool(arguments: str) -> str:
    """What the tool registry will do later, in miniature: parse, validate, run, or report an error."""
    try:
        colour = json.loads(arguments)["colour"]
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        return json.dumps({"status": "error", "detail": f"invalid arguments: {exc}"})
    code = CODES.get(str(colour).strip().lower())
    if code is None:
        return json.dumps({"status": "error", "detail": f"unknown colour: {colour}"})
    return json.dumps({"status": "ok", "colour": colour, "code": code})


def observe(response: LLMResponse) -> dict[str, Any]:
    """Facts about one raw response that the adapter's design depends on."""
    choice = response.raw["choices"][0]
    message = choice["message"]
    raw_calls = message.get("tool_calls") or []
    return {
        "finish_reason": choice.get("finish_reason"),
        "content": "absent" if "content" not in message else "null" if message["content"] is None
                   else "empty string" if message["content"] == "" else "text",
        "message_keys": sorted(message),
        "tool_calls": len(raw_calls),
        "ids_from_provider": [c.get("id") for c in raw_calls],
        "ids_used": [c.id for c in response.tool_calls],
        "arguments_types": [type(c.get("function", {}).get("arguments")).__name__ for c in raw_calls],
        "arguments": [c.arguments for c in response.tool_calls],
        "tool_call_keys": [sorted(c) for c in raw_calls],
        "provider_extra_keys": [sorted(c.provider_extra) for c in response.tool_calls],
        "usage": response.usage.model_dump(),
        "cost_usd": response.cost_usd,
    }


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="where to write the recorded exchange")
    args = parser.parse_args()

    settings = load_settings()
    events: list[dict[str, Any]] = []
    client = OpenAICompatClient(
        base_url=settings.llm_base_url, api_key=settings.llm_api_key, model=settings.llm_model,
        reasoning_effort=settings.llm_reasoning_effort, timeout_seconds=settings.llm_timeout_seconds,
        on_event=events.append,
    )
    messages = [Message(role="system", content=SYSTEM), Message(role="user", content=QUESTION)]
    exchanges: list[dict[str, Any]] = []
    final: LLMResponse | None = None
    error: str | None = None

    print(f"Probing tool calling on {settings.llm_model} at {settings.llm_host}\n")
    try:
        for n in range(1, MAX_REQUESTS + 1):
            response = client.complete(messages, temperature=0.0, tools=[TOOL])
            # Rebuilt after the call so it reflects any fallback the adapter applied. The payload
            # holds no secrets: the API key travels in a header, not in the body.
            request = client.build_payload(messages, None, "response", 0.0, [TOOL])
            seen = observe(response)
            exchanges.append({"request": request, "response": response.raw, "observed": seen})
            print(f"Request {n}: finish_reason={seen['finish_reason']}, content={seen['content']}, "
                  f"tool_calls={seen['tool_calls']}")
            for call, raw_id, keys in zip(response.tool_calls, seen["ids_from_provider"], seen["tool_call_keys"],
                                          strict=True):
                print(f"    {call.name}({call.arguments})  id={raw_id!r}  keys={keys}")
            if not response.tool_calls:
                final = response
                break
            messages.append(Message(role="assistant", content=response.text, tool_calls=response.tool_calls))
            for call in response.tool_calls:
                messages.append(Message(role="tool", content=run_toy_tool(call.arguments), tool_call_id=call.id))
    except FraError as exc:
        error = f"{type(exc).__name__}: {exc}"
        print(f"\nThe provider rejected a request:\n  {error}")

    called = [c for e in exchanges for c in e["observed"]["arguments"]]
    checks = {
        "the model asked for the tool": bool(called),
        "every tool call had an id from the provider": bool(called) and all(
            isinstance(i, str) and i for e in exchanges for i in e["observed"]["ids_from_provider"]),
        "arguments arrived as JSON text": bool(called) and all(
            t == "str" for e in exchanges for t in e["observed"]["arguments_types"]),
        "the replayed tool calls and results were accepted": error is None and len(exchanges) >= 2,
        "the final answer states both codes": final is not None and all(c in final.text for c in CODES.values()),
    }
    notes = {
        "parallel tool calls in one response": any(e["observed"]["tool_calls"] > 1 for e in exchanges),
        "provider attached extra data to tool calls": any(k for e in exchanges for k in e["observed"]["provider_extra_keys"]),
        "requests made": len(exchanges),
        "fallbacks and retries": events,
    }

    print("\nChecks")
    for name, ok in checks.items():
        print(f"  {'PASS' if ok else 'FAIL'}  {name}")
    print("Observations")
    for name, value in notes.items():
        print(f"  {name}: {value}")
    if final is not None:
        print(f"Final answer: {final.text.strip()}")
    known = [e["observed"]["cost_usd"] for e in exchanges if e["observed"]["cost_usd"] is not None]
    print(f"Estimated cost: ${sum(known):.5f} at paid prices")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({
        "model": settings.llm_model, "host": settings.llm_host, "recorded": datetime.now().isoformat(timespec="seconds"),
        "reasoning_effort": settings.llm_reasoning_effort, "checks": checks, "notes": notes, "error": error,
        "exchanges": exchanges,
    }, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"\nRecorded to {args.out}")
    client.close()
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
