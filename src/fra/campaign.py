"""Evaluation campaigns (Phase 2, step 6): many eval runs, one record, the evaluation's own limits.

A campaign runs each case in one or both modes, scores each run with `fra.evaluation`, and
writes every attempt to one JSON file as it goes. The file is the record: the report
(`evals/report.py`) and the acceptance criteria are computed from it alone, so the aggregates
can be reproduced without the run folders.

Three budgets, kept apart on purpose:
- **The application's runtime budget** (`MAX_COST_PER_RUN_USD`, $0.10) is part of the system
  under test. It is checked inside every run, before every model call, and this module never
  changes it.
- **The campaign's limits** (`CampaignLimits`: $0.20 for the whole campaign, $0.01 per run)
  protect the person paying for the evaluation. `CostGuard` wraps the model client and checks
  them before every model call, so a run is stopped before the call that would START past a
  limit. A run can therefore end above a limit by the cost of its last call, never by more.
- **The 3x acceptance criterion** is not a limit at all. It is a comparison of means, computed
  after the campaign from the saved file.

Every attempt is classified once, by what ended it:
    completed  the run finished; its checks decide whether it passed
    outage     the provider or the data source failed after its retries (excluded from quality)
    failure    any other error: an agent or system failure, counted against the run
    stopped    the evaluation stopped it (campaign budget, or the user); not counted either way
"""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from fra.agent.schemas import ResearchData, ResearchPlan, WrittenReport
from fra.agent.validate import validate
from fra.errors import (
    AuthError,
    ConfigError,
    FraError,
    HttpError,
    InvalidRequest,
    QuotaExhausted,
    RateLimited,
    RequestTimeout,
    SourceUnavailable,
)
from fra.evaluation import EVALUATOR_VERSION, check_case

OUTAGES = (SourceUnavailable, RequestTimeout, RateLimited, QuotaExhausted)
ERROR_TEXT = 2000       # enough of a message or a provider's error body to investigate it

# What a credential can look like in an error message, a URL or a provider's error body.
# The API key normally travels in a header that no error message contains; these are the
# second line of defence, for a key placed in a URL or echoed back by a provider.
_CREDENTIALS = [
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+"), "Bearer [REDACTED]"),
    (re.compile(r"(?i)\b(authorization|proxy-authorization|x-goog-api-key|x-api-key|api[-_]?key|access[-_]?token"
                r"|client[-_]?secret|password|secret|token)(\"?\s*[:=]\s*\"?)[^\s\"',&}]+"), r"\1\2[REDACTED]"),
    (re.compile(r"(?i)([?&](?:key|api_key|apikey|access_token|token|sig|signature)=)[^&\s\"'#]+"), r"\1[REDACTED]"),
    (re.compile(r"AIza[0-9A-Za-z_\-]{30,}"), "[REDACTED]"),            # Google API keys
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"), "[REDACTED]"),           # OpenAI-style keys
]


def redact(text: str | None, secrets: tuple[str, ...] = ()) -> str | None:
    """`text` with credentials replaced by [REDACTED]. Known secrets are removed verbatim first."""
    if text is None:
        return None
    for secret in secrets:
        if secret and len(secret) >= 8:
            text = text.replace(secret, "[REDACTED]")
    for pattern, replacement in _CREDENTIALS:
        text = pattern.sub(replacement, text)
    return text


class EvalLimitExceeded(FraError):
    """The evaluation's own spending limit stopped a run. Never raised outside a campaign."""

    def __init__(self, kind: str, detail: str):
        super().__init__(detail)
        self.kind = kind     # "run_cost" | "campaign_budget"


@dataclass(frozen=True)
class CampaignLimits:
    campaign_budget_usd: float = 0.20
    run_cost_stop_usd: float = 0.01
    max_consecutive_outages: int = 3
    max_same_invalid_request: int = 2


class CostGuard:
    """The model client, with the campaign's limits checked before every call.

    Transparent until a limit is reached: same responses, same model name. It sees the same
    `cost_usd` the trace records, so its total equals the run's estimated cost.
    """

    def __init__(self, inner, *, campaign_spent: float, limits: CampaignLimits):
        self.inner = inner
        self.model = inner.model
        self.campaign_spent = campaign_spent
        self.limits = limits
        self.run_spent = 0.0

    def complete(self, messages, **kwargs):
        if self.run_spent >= self.limits.run_cost_stop_usd:
            raise EvalLimitExceeded("run_cost", f"run stopped by the evaluation's per-run limit: ${self.run_spent:.4f} "
                                                f"spent, limit ${self.limits.run_cost_stop_usd}")
        if self.campaign_spent + self.run_spent >= self.limits.campaign_budget_usd:
            raise EvalLimitExceeded("campaign_budget", "run stopped by the evaluation's campaign budget: "
                                    f"${self.campaign_spent + self.run_spent:.4f} spent, budget "
                                    f"${self.limits.campaign_budget_usd}")
        response = self.inner.complete(messages, **kwargs)
        if response.cost_usd is None:
            raise EvalLimitExceeded("run_cost", f"model {response.model!r} has no price in fra/llm/pricing.py, "
                                                "so the evaluation's limits cannot be enforced")
        self.run_spent += response.cost_usd
        return response


# ----------------------------------------------------------------------------------------
# One attempt
# ----------------------------------------------------------------------------------------

def run_attempt(case: dict[str, Any], mode: str, research, *, campaign_spent: float, limits: CampaignLimits,
                attempt: int, supplemental: bool, secrets: tuple[str, ...] = ()) -> dict[str, Any]:
    """Run one case once and return its record. Errors are recorded, not raised (KeyboardInterrupt excepted)."""
    guard = CostGuard(research.llm, campaign_spent=campaign_spent, limits=limits)
    research.llm = guard
    record: dict[str, Any] = {"case_id": case["id"], "mode": mode, "gate": bool(case.get("gate", True)),
                              "attempt": attempt, "supplemental": supplemental, "verified": bool(case.get("verified"))}
    try:
        result = research.run(case["question"])
    except KeyboardInterrupt:
        record.update(_failed(research, guard, "stopped", None, secrets))
        raise _Interrupted(record)
    except EvalLimitExceeded as exc:
        # A runaway run is the system's failure; a campaign out of money is the evaluation's stop.
        outcome = "failure" if exc.kind == "run_cost" else "stopped"
        record.update(_failed(research, guard, outcome, exc, secrets))
        return record
    except OUTAGES as exc:
        record.update(_failed(research, guard, "outage", exc, secrets))
        return record
    except FraError as exc:
        record.update(_failed(research, guard, "failure", exc, secrets))
        return record

    scored = check_case(case, result, mode=mode)
    record.update({
        "outcome": "completed", "passed": scored.passed, "checks": scored.checks, "failures": scored.failures,
        "info": scored.info, "ending": scored.ending, "loop_calls": scored.loop_calls,
        "cells": _cells(result.data), "error": None, **_trace_facts(research.trace, guard),
    })
    return record


class _Interrupted(Exception):
    def __init__(self, record: dict[str, Any]):
        self.record = record


def _failed(research, guard: CostGuard, outcome: str, exc: BaseException | None,
            secrets: tuple[str, ...] = ()) -> dict[str, Any]:
    loop = getattr(research, "outcome", None)
    return {"outcome": outcome, "passed": False, "checks": {}, "failures": [], "info": {},
            "ending": getattr(loop, "ending", None), "loop_calls": getattr(loop, "model_calls", None),
            "cells": [], "error": _error(exc, secrets), **_trace_facts(research.trace, guard)}


def _error(exc: BaseException | None, secrets: tuple[str, ...] = ()) -> dict[str, Any] | None:
    """What is needed to investigate a failure, with credentials removed before anything is saved.

    Redaction runs on the full text, before it is cut to ERROR_TEXT, so a key cannot survive
    by being split at the cut.
    """
    if exc is None:
        return {"class": "KeyboardInterrupt", "message": "interrupted by the user"}
    error = {"class": type(exc).__name__, "message": redact(str(exc), secrets)[:ERROR_TEXT]}
    if isinstance(exc, HttpError):
        error.update(status=exc.status, url=redact(exc.url, secrets),
                     body=(redact(exc.body, secrets) or "")[:ERROR_TEXT] or None)
    if isinstance(exc, EvalLimitExceeded):
        error["kind"] = exc.kind
    return error


def _trace_facts(trace, guard: CostGuard) -> dict[str, Any]:
    events = []
    if trace.path.exists():
        events = [json.loads(line) for line in trace.path.read_text(encoding="utf-8").splitlines() if line.strip()]
    calls = [e for e in events if e["event"] == "llm_call"]
    turns: dict[int, int] = {}
    for e in events:
        if e["event"] == "tool_call" and e["name"] in ("get_financials", "calculate_indicators"):
            turns[e["turn"]] = turns.get(e["turn"], 0) + 1
    is_agent = any(e["event"] == "run_start" and e.get("mode") == "agent" for e in events)
    return {
        "llm_calls": len(calls), "steps": [e["step"] for e in calls],
        "input_tokens": sum(e["input_tokens"] for e in calls), "output_tokens": sum(e["output_tokens"] for e in calls),
        "cost_usd": guard.run_spent, "latency_ms": events[-1]["t_ms"] if events else None,
        "retries": sum(e["event"] == "retry" for e in events),
        "llm_fallbacks": [e.get("reason", "") for e in events if e["event"] == "llm_fallback"],
        "data_tools_same_turn": any(n > 1 for n in turns.values()) if is_agent else None,
        "run_dir": str(trace.dir),
    }


def _cells(data: ResearchData) -> list[list[Any]]:
    """Every value in the final data: [company, metric or formula, fiscal year, value, filing].

    Kept in the record so that the two modes' values can be compared later without the run folders.
    """
    cells: list[list[Any]] = []
    for c in data.companies:
        cid = c.company.source_company_id
        cells += [[cid, name, v.fiscal_year, v.value, v.source.accession]
                  for name, s in c.metrics.items() for v in s.values]
        cells += [[cid, name, v.fiscal_year, v.value, None]
                  for name, fs in c.formulas.items() for v in fs.values if v.value is not None]
    return cells


# ----------------------------------------------------------------------------------------
# The campaign
# ----------------------------------------------------------------------------------------

def order_cases(cases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Acceptance-gate cases first, then the others, each group in its given (alphabetical) order.

    A campaign can stop early (outages, budget). Running the gate first spends the run budget
    and the outage tolerance where the decision is made. Both modes run every case, so the
    order of cases favours neither mode.
    """
    return sorted(cases, key=lambda c: not c.get("gate", True))   # stable: keeps the order within each group


def run_campaign(cases: list[dict[str, Any]], modes: list[str], repeat: int,
                 build: Callable[[dict[str, Any], str], Any], out: Path, *, limits: CampaignLimits,
                 meta: dict[str, Any], pause: float, sleep: Callable[[float], None] = time.sleep,
                 supplement: dict[str, str] | None = None, secrets: tuple[str, ...] = (),
                 on_attempt: Callable[[dict[str, Any]], None] = lambda a: None) -> dict[str, Any]:
    """Run every case `repeat` times per mode, modes interleaved; write the file after every attempt.

    The modes take turns going first (workflow-agent, agent-workflow, ...), so neither always
    meets a cold data cache or a provider's momentary state first.

    `supplement` marks a targeted re-run: its attempts are flagged and the file names its parent.
    Nothing is ever removed from a file, and a supplement is always a new file.
    `secrets` (the API key, the SEC contact) are removed verbatim from any saved error text.
    """
    doc: dict[str, Any] = {
        **meta, "evaluator_version": EVALUATOR_VERSION, "timestamp": datetime.now().isoformat(),
        "campaign": {"modes": modes, "repeat": repeat, "cases": [c["id"] for c in cases], "limits": asdict(limits),
                     "pause_s": pause, "supplement": supplement},
        "attempts": [], "stopped_reason": None, "estimated_cost_usd": 0.0,
    }
    _write(out, doc)
    outages_in_a_row = 0
    invalid: dict[str, int] = {}
    first = True
    try:
        for case in cases:
            for attempt in range(1, repeat + 1):
                for mode in (modes if attempt % 2 else list(reversed(modes))):
                    if doc["estimated_cost_usd"] >= limits.campaign_budget_usd:
                        return _stop(out, doc, f"campaign budget of ${limits.campaign_budget_usd} reached")
                    if not first:
                        sleep(pause)
                    first = False
                    research = build(case, mode)
                    try:
                        record = run_attempt(case, mode, research, campaign_spent=doc["estimated_cost_usd"],
                                             limits=limits, attempt=attempt, supplemental=supplement is not None,
                                             secrets=secrets)
                    except _Interrupted as stop:
                        _add(out, doc, stop.record)
                        doc["stopped_reason"] = "interrupted by the user"
                        _write(out, doc)
                        raise KeyboardInterrupt from None
                    _add(out, doc, record)
                    on_attempt(record)

                    reason = _stop_reason(record, limits, invalid)
                    outages_in_a_row = outages_in_a_row + 1 if record["outcome"] == "outage" else 0
                    if outages_in_a_row >= limits.max_consecutive_outages:
                        reason = reason or (f"{outages_in_a_row} provider outages in a row: the provider looks "
                                            "unhealthy; resume later")
                    if reason:
                        return _stop(out, doc, reason)
    finally:
        doc["finished"] = datetime.now().isoformat()
        _write(out, doc)
    return doc


def _stop_reason(record: dict[str, Any], limits: CampaignLimits, invalid: dict[str, int]) -> str | None:
    error = record["error"] or {}
    cls = error.get("class")
    if cls == "EvalLimitExceeded":
        if error.get("kind") == "campaign_budget":
            return f"campaign budget of ${limits.campaign_budget_usd} reached during a run"
        return f"a run reached the evaluation's per-run limit of ${limits.run_cost_stop_usd} (runaway run)"
    if cls == "QuotaExhausted":
        return "provider quota exhausted"
    if cls in ("AuthError", "ConfigError"):
        return f"{cls}: configuration problem"
    if cls == "InvalidRequest":
        key = f"{error.get('status')}|{error.get('message', '')[:200]}|{(error.get('body') or '')[:200]}"
        invalid[key] = invalid.get(key, 0) + 1
        if invalid[key] >= limits.max_same_invalid_request:
            return "the same InvalidRequest occurred twice: a systematic request problem"
    return None


def _add(out: Path, doc: dict[str, Any], record: dict[str, Any]) -> None:
    doc["attempts"].append(record)
    doc["estimated_cost_usd"] += record.get("cost_usd") or 0.0
    _write(out, doc)


def _stop(out: Path, doc: dict[str, Any], reason: str) -> dict[str, Any]:
    doc["stopped_reason"] = reason
    _write(out, doc)
    return doc


def _write(out: Path, doc: dict[str, Any]) -> None:
    """Write the whole record, atomically: an interrupted campaign leaves a complete file."""
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".tmp")
    tmp.write_text(json.dumps(doc, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    os.replace(tmp, out)


# ----------------------------------------------------------------------------------------
# Re-scoring a recorded result file from its saved run artifacts
# ----------------------------------------------------------------------------------------

def rescore_file(result_file: Path, cases: dict[str, dict[str, Any]], runs_root: Path) -> dict[str, Any]:
    """Score each recorded workflow run again, with today's evaluator, from its saved artifacts.

    For each run: rebuild plan, data and written report from the run folder, run today's
    validator on them, count the model calls from the trace, score with `check_case` in
    workflow mode, and compare verdict, checks, failures and counts with what was recorded.
    A run that failed before saving its artifacts (an outage) cannot be re-scored and is
    counted separately.
    """
    recorded = json.loads(result_file.read_text(encoding="utf-8"))
    out: dict[str, Any] = {"file": str(result_file), "evaluator_version": EVALUATOR_VERSION,
                           "recorded_evaluator_version": recorded.get("evaluator_version"),
                           "reproduced": 0, "not_rescorable": 0, "differences": [], "records": []}
    for rec in recorded["results"]:
        run_dir = runs_root / rec["run_dir"].replace("\\", "/").rstrip("/").split("/")[-1]
        item: dict[str, Any] = {"case_id": rec["case_id"], "run": run_dir.name, "rescored": False}
        if rec.get("error") or not (run_dir / "plan.json").exists():
            item["reason"] = f"no artifacts to re-score (recorded error: {rec.get('error')})"
            out["not_rescorable"] += 1
            out["records"].append(item)
            continue
        case = cases[rec["case_id"]]
        result, saved_validation = _rebuild(run_dir, case.get("lang", "en"))
        scored = check_case(case, result, mode="workflow")
        now = {"passed": scored.passed, "checks": scored.checks, "failures": scored.failures,
               "llm_calls": scored.llm_calls, "input_tokens": scored.input_tokens,
               "output_tokens": scored.output_tokens}
        then = {k: rec.get(k) for k in now}
        validation_now = None if result.validation is None else {
            "ok": result.validation.ok, "numbers_checked": result.validation.numbers_checked,
            "issues": result.validation.issues()}
        item.update(rescored=True, passed=scored.passed,
                    validation_matches_saved_report=validation_now == saved_validation)
        if now == then:
            out["reproduced"] += 1
        else:
            out["differences"].append({"case_id": rec["case_id"], "run": run_dir.name, "recorded": then, "now": now})
        out["records"].append(item)
    return out


def _rebuild(run_dir: Path, lang: str):
    plan = ResearchPlan.model_validate_json((run_dir / "plan.json").read_text(encoding="utf-8"))
    data = ResearchData.model_validate_json((run_dir / "data.json").read_text(encoding="utf-8"))
    written_path = run_dir / "written.json"
    written = WrittenReport.model_validate_json(written_path.read_text(encoding="utf-8")) if written_path.exists() else None
    validation = validate(written, data, lang) if written is not None else None
    events = [json.loads(line) for line in (run_dir / "trace.jsonl").read_text(encoding="utf-8").splitlines()
              if line.strip()]
    calls = [e for e in events if e["event"] == "llm_call"]
    costs = [e["cost_usd"] for e in calls]
    trace = SimpleNamespace(llm_calls=len(calls), input_tokens=sum(e["input_tokens"] for e in calls),
                            output_tokens=sum(e["output_tokens"] for e in calls),
                            cost_usd=sum(c for c in costs if c is not None), cost_known=None not in costs)
    saved = json.loads((run_dir / "report.json").read_text(encoding="utf-8")).get("validation")
    result = SimpleNamespace(plan=plan, data=data, written=written, validation=validation, trace=trace,
                             run_dir=run_dir, loop=None, lang=lang)
    return result, saved
