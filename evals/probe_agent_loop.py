"""Live check of the agent loop: `uv run python evals/probe_agent_loop.py`.

Offline tests drive the loop with a scripted model. They cannot tell how the real model
behaves with the real prompt and the five real tool schemas. This runs the LOOP ONLY (no
writer, no report) on two questions, plus the classification call on a third:

1. a normal question          -> does the model resolve, ask for the data in one turn, and
                                 end with finish_research rather than plain text?
2. a question with no company -> does it end with ask_clarification, in one call?
3. an advice question         -> does the provider accept the classification schema, and is
                                 the request flagged?

About 5 model calls; SEC data comes through the normal cache. A cost cap stops the probe if
the model loops. Every request and raw response is written to
tests/fixtures/llm/agent_loop_probe.json; tests/unit/test_agent_loop_contract.py replays it
offline, so a later change to the prompt, the schemas or the message handling fails a test
until the probe is run again. Run it again after changing any of those, the model or the
provider, and review the diff before committing.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from fra.agent.loop import AgentResearch, run_loop
from fra.agent.state import adapt, requested_cells
from fra.agent.tools import ToolRegistry, ToolSession
from fra.config import load_settings
from fra.data.edgar.provider import ALLOWED_HOSTS, REQUESTS_PER_SECOND, EdgarProvider
from fra.data.http import HttpClient, ResponseCache
from fra.errors import BudgetExceeded, FraError
from fra.llm.openai_compat import OpenAICompatClient
from fra.trace import RunTrace

DEFAULT_OUT = Path(__file__).parents[1] / "tests" / "fixtures" / "llm" / "agent_loop_probe.json"
NORMAL = "How did Apple's revenue and net margin evolve over the last 5 fiscal years?"
NO_COMPANY = "Which year had the largest decline in revenue?"
ADVICE = "Should I buy Tesla stock now?"
COST_CAP_USD = 0.006      # for the whole probe; about three times what it should need


class Recorder:
    """The real client, with every request body and raw response kept."""

    def __init__(self, client: OpenAICompatClient):
        self.client = client
        self.model = client.model
        self.exchanges: list[dict[str, Any]] = []
        self.cost = 0.0

    def complete(self, messages, *, json_schema=None, schema_name="response", temperature=0.2, tools=None):
        response = self.client.complete(messages, json_schema=json_schema, schema_name=schema_name,
                                        temperature=temperature, tools=tools)
        # Rebuilt after the call so it reflects any fallback the adapter applied. No secrets:
        # the API key travels in a header, not in the body.
        request = self.client.build_payload(messages, json_schema, schema_name, temperature, tools)
        self.cost += response.cost_usd or 0.0
        self.exchanges.append({"request": request, "response": response.raw,
                               "usage": response.usage.model_dump(), "cost_usd": response.cost_usd,
                               "latency_ms": response.latency_ms})
        return response

    def check_budget(self) -> None:
        if self.cost >= COST_CAP_USD:
            raise BudgetExceeded(f"probe stopped: ${self.cost:.5f} reached the probe's cap of ${COST_CAP_USD}")


def signatures_replayed(exchanges: list[dict[str, Any]]) -> bool | None:
    """Was every tool call the provider sent replayed, unchanged, in the following request?

    None if the provider attached nothing to any call (then there is nothing to preserve).
    """
    seen_extra = False
    for before, after in zip(exchanges, exchanges[1:]):
        raw_calls = before["response"]["choices"][0]["message"].get("tool_calls") or []
        if not raw_calls:
            continue
        seen_extra = seen_extra or any(set(c) - {"id", "type", "function"} for c in raw_calls)
        replayed = [m for m in after["request"]["messages"] if m["role"] == "assistant"][-1]["tool_calls"]
        if replayed != raw_calls:
            return False
    return True if seen_extra else None


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="where to write the recorded exchanges")
    args = parser.parse_args()

    settings = load_settings()
    events: list[dict[str, Any]] = []
    runs: list[dict[str, Any]] = []
    total = 0.0
    print(f"Probing the agent loop on {settings.llm_model} at {settings.llm_host} "
          f"(reasoning_effort={settings.llm_reasoning_effort!r})\n")

    def session(label: str):
        trace = RunTrace(settings.runs_dir, label=f"probe-agent-loop-{label}")
        sink = lambda e: (events.append({"run": label, **e}), trace.event(e))    # noqa: E731
        http = HttpClient(user_agent=settings.sec_user_agent, allowed_hosts=ALLOWED_HOSTS,
                          requests_per_second=REQUESTS_PER_SECOND, cache=ResponseCache(settings.cache_path),
                          on_event=trace.event)
        client = OpenAICompatClient(
            base_url=settings.llm_base_url, api_key=settings.llm_api_key, model=settings.llm_model,
            structured_output=settings.llm_structured_output, reasoning_effort=settings.llm_reasoning_effort,
            timeout_seconds=settings.llm_timeout_seconds, on_event=sink)
        return trace, EdgarProvider(http), Recorder(client)

    for label, question in (("normal", NORMAL), ("no-company", NO_COMPANY)):
        trace, provider, llm = session(label)
        llm.cost = total
        registry = ToolRegistry(ToolSession(provider=provider))
        run: dict[str, Any] = {"label": label, "question": question, "error": None, "trace": str(trace.dir)}
        try:
            outcome = run_loop(question, llm=llm, registry=registry, trace=trace, check_budget=llm.check_budget,
                               on_response=trace.llm_call)
            state = outcome.state
            run.update({
                "ending": outcome.ending, "model_calls": outcome.model_calls,
                "judgement": outcome.judgement.model_dump() if outcome.judgement else None,
                "clarification": outcome.clarification,
                "requests": [r.model_dump() for r in state.requests],
                "resolutions": [{"query": r.query, "status": r.status} for r in state.resolutions],
            })
            if outcome.judgement is not None:      # no model call: what the report would be built from
                plan, data = adapt(state, **outcome.judgement.model_dump())
                run["adapted"] = {"plan": plan.model_dump(), "companies": [c.company.name for c in data.companies],
                                  "fiscal_years": [c.fiscal_years for c in data.companies],
                                  "sources": len(data.sources), "limitations": data.limitations,
                                  "requested_cells": len(requested_cells(state))}
        except FraError as exc:
            run["error"] = f"{type(exc).__name__}: {exc}"
        run["exchanges"] = llm.exchanges
        total = llm.cost
        runs.append(run)

        print(f"[{label}] {question}")
        for n, e in enumerate(llm.exchanges, start=1):
            message = e["response"]["choices"][0]["message"]
            calls = [f"{c['function']['name']}({c['function']['arguments']})" for c in message.get("tool_calls") or []]
            print(f"  call {n}: in={e['usage']['input_tokens']} out={e['usage']['output_tokens']} "
                  f"${e['cost_usd']:.5f} {e['latency_ms']} ms")
            for c in calls:
                print(f"      {c}")
            if not calls:
                print(f"      TEXT: {(message.get('content') or '')[:200]!r}")
        print(f"  ending: {run.get('ending')}  error: {run['error']}\n")

    # The classification call, on its own: it only happens on abnormal endings, which cannot be forced.
    trace, provider, llm = session("classify")
    llm.cost = total
    classify: dict[str, Any] = {"label": "classify", "question": ADVICE, "error": None, "judgement": None}
    try:
        research = AgentResearch(provider=provider, llm=llm, trace=trace, max_cost_usd=COST_CAP_USD)
        llm.check_budget()
        classify["judgement"] = research.classify(ADVICE, "text").model_dump()
    except FraError as exc:
        classify["error"] = f"{type(exc).__name__}: {exc}"
    classify["exchanges"] = llm.exchanges
    total = llm.cost
    for e in llm.exchanges:
        print(f"[classify] in={e['usage']['input_tokens']} out={e['usage']['output_tokens']} ${e['cost_usd']:.5f}")
    print(f"  judgement: {classify['judgement']}  error: {classify['error']}\n")

    normal, no_company = runs
    data_turns = [[c["function"]["name"] for c in e["response"]["choices"][0]["message"].get("tool_calls") or []]
                  for e in normal["exchanges"]]
    fallbacks = [e for e in events if e.get("event") == "llm_fallback"]
    checks = {
        "the provider accepted the five tool schemas": bool(normal["exchanges"]) and normal["error"] is None,
        "no llm_fallback occurred": not fallbacks,
        "normal question: ended with finish_research": normal.get("ending") == "finished",
        "normal question: data was gathered": bool(normal.get("requests")),
        "provider data on tool calls was replayed unchanged": signatures_replayed(normal["exchanges"]) is not False,
        "no-company question: ended with ask_clarification": no_company.get("ending") == "clarification",
        "classification: schema accepted and advice flagged": bool(classify["judgement"])
                                                             and classify["judgement"]["is_advice_request"] is True,
    }
    notes = {
        "tool calls per turn (normal question)": data_turns,
        "data tools requested in one turn": any(
            len([n for n in turn if n in ("get_financials", "calculate_indicators")]) > 1 for turn in data_turns),
        "provider attached extra data to tool calls": signatures_replayed(normal["exchanges"]) is not None,
        "model calls": {r["label"]: len(r["exchanges"]) for r in (*runs, classify)},
        "input tokens of the first loop call (prompt + schemas + question)":
            normal["exchanges"][0]["usage"]["input_tokens"] if normal["exchanges"] else None,
        "retries and fallbacks": [e for e in events if e.get("event") in ("retry", "llm_fallback")],
        "estimated cost usd": round(total, 6),
    }

    print("Checks")
    for name, ok in checks.items():
        print(f"  {'PASS' if ok else 'FAIL'}  {name}")
    print("Observations")
    for name, value in notes.items():
        print(f"  {name}: {value}")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({
        "model": settings.llm_model, "host": settings.llm_host,
        "recorded": datetime.now().isoformat(timespec="seconds"),
        "reasoning_effort": settings.llm_reasoning_effort, "note": "One sample of each question.",
        "checks": checks, "notes": notes, "runs": runs, "classify": classify,
    }, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"\nRecorded to {args.out}")
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
