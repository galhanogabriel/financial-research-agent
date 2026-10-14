"""The run trace: one JSON line per event, plus the run's artifacts, in runs/<timestamp>/.

The trace is the main learning and debugging tool of the project. Reading it, you can
see exactly what happened in a run: every HTTP request (and whether the cache served
it), every LLM call with its tokens, latency and cost, every retry and fallback, and the
validation result.
"""

from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from fra.llm.types import LLMResponse


class RunTrace:
    def __init__(self, runs_dir: str | Path, *, label: str = "run"):
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        self.dir = Path(runs_dir) / f"{stamp}-{label}"
        suffix = 1
        while self.dir.exists():  # two runs in the same second
            suffix += 1
            self.dir = Path(runs_dir) / f"{stamp}-{label}-{suffix}"
        self.dir.mkdir(parents=True)
        self.path = self.dir / "trace.jsonl"
        self._start = time.monotonic()
        self.llm_calls = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.cost_usd = 0.0
        self.cost_known = True

    def event(self, data: dict[str, Any]) -> None:
        record = {"t_ms": round((time.monotonic() - self._start) * 1000), **data}
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")

    def llm_call(self, response: LLMResponse, step: str) -> None:
        self.llm_calls += 1
        self.input_tokens += response.usage.input_tokens
        self.output_tokens += response.usage.output_tokens
        if response.cost_usd is None:
            self.cost_known = False
        else:
            self.cost_usd += response.cost_usd
        self.event(
            {
                "event": "llm_call",
                "step": step,
                "model": response.model,
                "finish_reason": response.finish_reason,
                **response.usage.model_dump(),
                "latency_ms": response.latency_ms,
                "cost_usd": response.cost_usd,
            }
        )

    def save(self, name: str, content: str) -> Path:
        path = self.dir / name
        path.write_text(content, encoding="utf-8")
        return path


def _tool_call(e: dict[str, Any]) -> str:
    status = e["status"] + (f" {e['kind']}" if e.get("kind") else "")
    return f"turn {e['turn']}  {e['name']:<21} {status:<22} {e['arguments']}"


def _loop_end(e: dict[str, Any]) -> str:
    n = e["model_calls"]
    text = f"{e['ending']} after {n} model call{'' if n == 1 else 's'}"
    return text + (f': "{e["clarification"]}"' if e.get("clarification") else "")


def _adapted(e: dict[str, Any]) -> str:
    return (f"companies: {', '.join(e['companies']) or 'none'} · sources: {e['sources']} · "
            f"limitations: {len(e['limitations'])}")


AGENT_EVENTS = {
    "tool_call": _tool_call,
    "loop_end": _loop_end,
    "adapted": _adapted,
    "classification_failed": lambda e: f"ending {e['ending']}: {e['error']}",
}


def format_trace(run_dir: str | Path) -> str:
    """Human-readable timeline of a run (used by `fra trace`)."""
    lines = []
    for raw in (Path(run_dir) / "trace.jsonl").read_text(encoding="utf-8").splitlines():
        e = json.loads(raw)
        t = f"{e.pop('t_ms'):>7} ms"
        kind = e.pop("event")
        if kind == "llm_call":
            cost = "n/a" if e["cost_usd"] is None else f"${e['cost_usd']:.5f}"
            detail = (f"{e['step']:<14} {e['model']}  in={e['input_tokens']} out={e['output_tokens']} "
                      f"(thinking={e['reasoning_tokens']})  {e['latency_ms']} ms  {cost}")
        elif kind == "http_get":
            detail = f"{e['cache']:<5} {e['url']}" + (f"  {e.get('bytes', 0):,} bytes" if e["cache"] == "miss" else "")
        elif kind in AGENT_EVENTS:     # Phase 2 agent events; every older kind prints as before
            detail = AGENT_EVENTS[kind](e)
        else:
            detail = json.dumps(e, ensure_ascii=False)
        lines.append(f"{t}  {kind:<12} {detail}")
    return "\n".join(lines)
