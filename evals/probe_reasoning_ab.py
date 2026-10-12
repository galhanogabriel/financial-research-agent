"""Live A/B check of what `reasoning_effort` costs: `uv run python evals/probe_reasoning_ab.py`.

`evals/probe_reasoning_effort.py` showed that the provider ACCEPTS the parameter. This asks a
different question: does sending it change how many tokens are billed?

It sends the SAME request twice, on two fresh clients, in this order:

    A   `reasoning_effort` omitted
    B   `reasoning_effort` set (default "low")

Model, messages and temperature are identical; no tools and no structured output. The two
request bodies are compared and must differ only by that one key. For each call it records
HTTP attempts, the provider's own `usage` block, billed tokens, estimated cost and latency.

Two calls are one sample of each: an observation, not a measurement. Model output varies
between calls, and latency depends on the provider's load.

Bounds: each call is one request (B may add one fallback request), each retried at most 3
times on HTTP 429/5xx: never more than 12 HTTP requests. Request bodies and the response
`usage` are saved to tests/fixtures/llm/reasoning_effort_ab.json; headers and the API key
are never recorded or printed.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from probe_reasoning_effort import Recorder, scrub

from fra.config import load_settings
from fra.errors import FraError
from fra.llm.openai_compat import OpenAICompatClient
from fra.llm.types import Message

DEFAULT_OUT = Path(__file__).parents[1] / "tests" / "fixtures" / "llm" / "reasoning_effort_ab.json"
MESSAGES = [Message(role="user", content="Reply with the single word: ok")]
TEMPERATURE = 0.0


def call(settings, effort: str | None, inner: httpx.BaseTransport) -> dict[str, Any]:
    events: list[dict[str, Any]] = []
    recorder = Recorder(inner)
    client = OpenAICompatClient(     # a fresh client: no fallback state from the other call
        base_url=settings.llm_base_url, api_key=settings.llm_api_key, model=settings.llm_model,
        reasoning_effort=effort, timeout_seconds=settings.llm_timeout_seconds, transport=recorder,
        on_event=events.append,
    )
    response, error = None, None
    try:
        response = client.complete(MESSAGES, temperature=TEMPERATURE)
    except FraError as exc:
        error = f"{type(exc).__name__}: {exc}"
    finally:
        client.close()
    return {
        "reasoning_effort_sent": effort,
        "http_attempts": [w["status"] for w in recorder.wire],
        "requests": [w["request"] for w in recorder.wire],
        "error_bodies": [w["error_body"] for w in recorder.wire if w["error_body"]],
        "fallback": any(e.get("event") == "llm_fallback" for e in events),
        "events": events,
        "error": error,
        "text": None if response is None else response.text[:200],
        "finish_reason": None if response is None else response.finish_reason,
        "provider_usage": None if response is None else response.raw.get("usage"),   # exactly as reported
        "billed": None if response is None else response.usage.model_dump(),         # as our adapter counts it
        "cost_usd": None if response is None else response.cost_usd,
        "latency_ms": None if response is None else response.latency_ms,
    }


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--effort", default="low", help="the reasoning_effort value for call B (default: low)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="where to write the recorded exchange")
    args = parser.parse_args()

    settings = load_settings()
    print(f"A/B on {settings.llm_model} at {settings.llm_host}: reasoning_effort omitted vs {args.effort!r}\n")
    inner = httpx.HTTPTransport()
    results = {"A": call(settings, None, inner), "B": call(settings, args.effort, inner)}
    inner.close()
    results = json.loads(scrub(json.dumps(results, ensure_ascii=False), settings.llm_api_key))

    a, b = results["A"], results["B"]
    same_request = bool(a["requests"]) and bool(b["requests"]) and a["requests"][0] == {
        k: v for k, v in b["requests"][0].items() if k != "reasoning_effort"}
    checks = {
        "A was sent without reasoning_effort": bool(a["requests"]) and "reasoning_effort" not in a["requests"][0],
        "B was sent with reasoning_effort": bool(b["requests"]) and b["requests"][0].get("reasoning_effort") == args.effort,
        "the two requests differ only by reasoning_effort": same_request,
        "both calls were answered": a["billed"] is not None and b["billed"] is not None,
        "no fallback occurred": not a["fallback"] and not b["fallback"],
    }

    for name, r in results.items():
        print(f"{name}  reasoning_effort={r['reasoning_effort_sent']!r}")
        print(f"    HTTP attempts: {r['http_attempts']}   fallback: {r['fallback']}")
        if r["billed"]:
            u = r["billed"]
            print(f"    provider usage: {r['provider_usage']}")
            print(f"    billed: {u['input_tokens']} in / {u['output_tokens']} out (reasoning reported: {u['reasoning_tokens']})")
            cost = "unknown" if r["cost_usd"] is None else f"${r['cost_usd']:.6f}"
            print(f"    est. cost {cost} at paid prices   latency {r['latency_ms']} ms   text {r['text']!r}")
        if r["error"]:
            print(f"    error: {r['error'][:300]}")
    print("\nChecks")
    for name, ok in checks.items():
        print(f"  {'PASS' if ok else 'FAIL'}  {name}")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({
        "model": settings.llm_model, "host": settings.llm_host, "recorded": datetime.now().isoformat(timespec="seconds"),
        "note": "One sample of each. An observation, not a measurement.",
        "checks": checks, "results": results,
    }, indent=1, ensure_ascii=False), encoding="utf-8", newline="\n")
    print(f"\nRecorded to {args.out}")
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
