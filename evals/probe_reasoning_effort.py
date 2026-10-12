"""Live check of how the provider treats `reasoning_effort`:
`uv run python evals/probe_reasoning_effort.py`.

The adapter drops `reasoning_effort` and retries only when the provider clearly rejects that
parameter (`fra.llm.openai_compat.rejects_reasoning_effort`). That rule was written from
documented error formats, not from an observation. This sends TWO small requests with
`reasoning_effort` set, whatever `.env` says:

    1. a plain request (the shape of the plan and write calls);
    2. a request offering one toy tool (the shape of an agent-loop call).

For each it reports one of:
    accepted               the provider took the parameter;
    rejected, fallback     the provider rejected it clearly; the adapter retried without it;
    rejected, raised       the provider answered HTTP 400 in a way the rule does not recognise;
    failed                 an outage or another error, which says nothing about the parameter.

No tool is executed and no SEC request is made. Every request body actually sent and every
error body received is written to tests/fixtures/llm/reasoning_effort_probe.json. The API
key travels in a header and is never recorded or printed.

Cost and bounds: two calls of a few dozen tokens each. Each call is at most one request plus
one fallback request, and each of those is retried at most 3 times on HTTP 429/5xx, so the
script can never send more than 16 HTTP requests. It then stops, whatever happened.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

from fra.config import load_settings
from fra.errors import FraError, InvalidRequest
from fra.llm.openai_compat import OpenAICompatClient, rejects_reasoning_effort
from fra.llm.types import Message, ToolSpec

DEFAULT_OUT = Path(__file__).parents[1] / "tests" / "fixtures" / "llm" / "reasoning_effort_probe.json"
LOOKUP = ToolSpec(
    name="get_warehouse_code",
    description="Look up the warehouse code of a paint colour.",
    parameters={"type": "object", "properties": {"colour": {"type": "string"}}, "required": ["colour"],
                "additionalProperties": False},
)
REQUESTS: dict[str, tuple[list[Message], list[ToolSpec] | None]] = {
    "plain": ([Message(role="user", content="Reply with the single word: ok")], None),
    "tools": ([Message(role="system", content="Use the tool to answer. Never answer from memory."),
               Message(role="user", content="What is the warehouse code for teal?")], [LOOKUP]),
}


def scrub(text: str, secret: str) -> str:
    """Belt and braces: the key is only ever sent in a header, but it must never reach a file or the screen."""
    return text.replace(secret, "[redacted]") if secret else text


class Recorder(httpx.BaseTransport):
    """Passes requests through and keeps what went over the wire: bodies only, never headers."""

    def __init__(self, inner: httpx.BaseTransport):
        self.inner = inner
        self.wire: list[dict[str, Any]] = []

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        response = self.inner.handle_request(request)
        response.read()
        self.wire.append({
            "request": json.loads(request.content),
            "status": response.status_code,
            "error_body": response.text[:2000] if response.status_code >= 400 else None,
        })
        return response


def probe_one(settings, effort: str, messages: list[Message], tools: list[ToolSpec] | None,
              inner: httpx.BaseTransport) -> dict[str, Any]:
    """One logical call on a fresh client, so a fallback in one request cannot hide the other's result."""
    events: list[dict[str, Any]] = []
    recorder = Recorder(inner)
    client = OpenAICompatClient(
        base_url=settings.llm_base_url, api_key=settings.llm_api_key, model=settings.llm_model,
        reasoning_effort=effort, timeout_seconds=settings.llm_timeout_seconds, transport=recorder,
        on_event=events.append,
    )
    response, error, recognised = None, None, None
    try:
        response = client.complete(messages, temperature=0.0, tools=tools)
    except InvalidRequest as exc:
        error, recognised = f"{type(exc).__name__}: {exc}", rejects_reasoning_effort(exc)
    except FraError as exc:
        error = f"{type(exc).__name__}: {exc}"
    finally:
        client.close()

    fell_back = any(e.get("event") == "llm_fallback" for e in events)
    answered = [w for w in recorder.wire if w["status"] == 200]
    if fell_back:
        outcome = "rejected, fallback" if response is not None else "rejected, fallback, then failed"
    elif response is not None:
        outcome = "accepted"
    elif recognised is not None:
        outcome = "rejected, raised"
    else:
        outcome = "failed"
    return {
        "outcome": outcome,
        "error": error,
        "events": events,
        "wire": recorder.wire,
        "checks": {
            "the first request carried reasoning_effort": bool(recorder.wire) and
                recorder.wire[0]["request"].get("reasoning_effort") == effort,
            "the answered request carried reasoning_effort": bool(answered) and
                answered[-1]["request"].get("reasoning_effort") == effort,
            "a fallback changed nothing but reasoning_effort": (not fell_back) or (
                len(recorder.wire) >= 2 and recorder.wire[-1]["request"] ==
                {k: v for k, v in recorder.wire[0]["request"].items() if k != "reasoning_effort"}),
        },
        "tool_calls": [] if response is None else [{"name": c.name, "arguments": c.arguments,
                                                    "provider_extra_keys": sorted(c.provider_extra)}
                                                   for c in response.tool_calls],
        "text": None if response is None else response.text[:200],
        "usage": None if response is None else response.usage.model_dump(),
        "cost_usd": None if response is None else response.cost_usd,
    }


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--effort", default="low", help="the reasoning_effort value to send (default: low)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="where to write the recorded exchange")
    args = parser.parse_args()

    settings = load_settings()
    print(f"Sending reasoning_effort={args.effort!r} to {settings.llm_model} at {settings.llm_host} "
          f"(.env has LLM_REASONING_EFFORT={settings.llm_reasoning_effort!r})\n")
    inner = httpx.HTTPTransport()
    results = {name: probe_one(settings, args.effort, messages, tools, inner)
               for name, (messages, tools) in REQUESTS.items()}
    inner.close()

    # Everything shown or saved below comes from this one scrubbed copy.
    results = json.loads(scrub(json.dumps(results, ensure_ascii=False), settings.llm_api_key))
    total = 0.0
    for name, r in results.items():
        print(f"{name}: {r['outcome']}")
        for w in r["wire"]:
            sent = "with" if "reasoning_effort" in w["request"] else "without"
            print(f"    HTTP {w['status']}, sent {sent} reasoning_effort" +
                  (f"\n      {w['error_body'][:300]}" if w["error_body"] else ""))
        for e in r["events"]:
            print(f"    event: {e}")
        for c in r["tool_calls"]:
            print(f"    tool call: {c['name']}({c['arguments']})")
        if r["usage"]:
            u = r["usage"]
            print(f"    tokens: {u['input_tokens']} in / {u['output_tokens']} out (thinking {u['reasoning_tokens']})")
        if r["error"]:
            print(f"    error: {r['error'][:300]}")
        total += r["cost_usd"] or 0.0
    print(f"\nEstimated cost of the answered calls: ${total:.5f} at paid prices")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({
        "model": settings.llm_model, "host": settings.llm_host, "recorded": datetime.now().isoformat(timespec="seconds"),
        "reasoning_effort_sent": args.effort, "reasoning_effort_in_env": settings.llm_reasoning_effort,
        "results": results,
    }, indent=1, ensure_ascii=False), encoding="utf-8", newline="\n")
    print(f"Recorded to {args.out}")
    informative = all(r["outcome"] != "failed" for r in results.values())
    return 0 if informative else 1


if __name__ == "__main__":
    sys.exit(main())
