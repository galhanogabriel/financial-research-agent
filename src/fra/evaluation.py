"""Eval cases and checks.

An eval case is a realistic question plus what a correct run must contain. Unlike unit
tests, evals run the real LLM, so they measure the whole system — including prompt
quality and the model's behaviour — and are how we decide whether a change (a prompt
edit, a new model) made things better or worse.

Each check is deterministic: numbers are compared exactly (reported figures) or within
a tolerance (ratios); tool/plan choices are compared with required lists; the
grounding validator's result is reused as the hallucination check.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fra.agent.schemas import WrittenReport
from fra.agent.validate import validate
from fra.agent.workflow import RunResult

# Version of the scoring rules: the checks below plus the grounding validator they reuse
# (fra.agent.validate). Written into every eval result file so a result set says which
# rules scored it. Increase it whenever a change can alter whether a saved run passes.
#   1  Phase 1 baseline v1. Not recorded in those files (the field did not exist yet).
#      Date digits were checked as financial numbers.
#   2  Dates are recognised and checked against the source data's dates, separately from
#      financial numbers (ADR-0007, commit b2981cc).
#   3  Agent mode (Phase 2, step 6). Workflow scoring is identical to 2: same checks, same
#      expectations, same verdicts (tests/integration/test_evaluator_v3.py, and baseline v2
#      re-scored from its saved runs by evals/rescore.py). Added, for agent mode only: the
#      `[expect.agent]` overrides, the `ending` check, the clarification figure check, and
#      informational coverage that never changes a verdict. Added for any mode, used only by
#      new cases outside the acceptance gate: the `ambiguous` check.
EVALUATOR_VERSION = 3


@dataclass
class CaseResult:
    case_id: str
    passed: bool
    checks: dict[str, bool] = field(default_factory=dict)
    failures: list[str] = field(default_factory=list)
    verified: bool = False
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = None
    run_dir: str = ""
    error: str | None = None
    mode: str = "workflow"
    ending: str | None = None                  # agent mode: how the research step ended
    loop_calls: int | None = None              # agent mode: model calls inside the loop
    info: dict[str, Any] = field(default_factory=dict)   # informational: never changes `passed`


def load_cases(directory: str | Path) -> list[dict[str, Any]]:
    cases = []
    for path in sorted(Path(directory).glob("*.toml")):
        with path.open("rb") as f:
            case = tomllib.load(f)
        case.setdefault("id", path.stem)
        cases.append(case)
    return cases


def expectations(case: dict[str, Any], mode: str) -> dict[str, Any]:
    """The case's expectations for one mode: `[expect]`, with `[expect.agent]` on top in agent mode.

    Workflow mode reads `[expect]` exactly as evaluator 2 did; the agent table is invisible to it.
    """
    expect = {k: v for k, v in case.get("expect", {}).items() if k != "agent"}
    if mode == "agent":
        expect.update(case.get("expect", {}).get("agent", {}))
    return expect


def check_case(case: dict[str, Any], result: RunResult, mode: str = "workflow") -> CaseResult:
    expect = expectations(case, mode)
    checks: dict[str, bool] = {}
    failures: list[str] = []

    def record(name: str, ok: bool, message: str = "") -> None:
        checks[name] = checks.get(name, True) and ok
        if not ok:
            failures.append(f"{name}: {message}")

    # 1. The right companies were identified (company resolution / entity accuracy)
    if "companies" in expect:
        got = {c.company.source_company_id for c in result.data.companies}
        want = set(expect["companies"])
        record("companies", got == want, f"expected {sorted(want)}, got {sorted(got)}")

    # 2. The plan asked for what the question needs (a proxy for "tool selection" in Phase 1)
    missing_m = set(expect.get("required_metrics", [])) - set(result.plan.metrics)
    record("plan_metrics", not missing_m, f"plan is missing metrics {sorted(missing_m)}")
    missing_f = set(expect.get("required_formulas", [])) - set(result.plan.formulas)
    record("plan_formulas", not missing_f, f"plan is missing formulas {sorted(missing_f)}")

    # 3. Numerical accuracy of reported figures (exact) and indicators (tolerance)
    by_company = {c.company.source_company_id: c for c in result.data.companies}
    for ev in expect.get("values", []):
        c = by_company.get(ev["company"])
        series = c.metrics.get(ev["metric"]) if c else None
        actual = next((v.value for v in series.values if v.fiscal_year == ev["fiscal_year"]), None) if series else None
        ok = actual is not None and abs(actual - ev["value"]) <= abs(ev["value"]) * 1e-9
        record("numbers", ok, f"{ev['company']} {ev['metric']} FY{ev['fiscal_year']}: expected {ev['value']}, got {actual}")
    for ef in expect.get("formulas", []):
        c = by_company.get(ef["company"])
        fs = c.formulas.get(ef["formula"]) if c else None
        actual = next((v.value for v in fs.values if v.fiscal_year == ef["fiscal_year"]), None) if fs else None
        ok = actual is not None and abs(actual - ef["value"]) <= ef.get("tolerance", 0.0005)
        record("indicators", ok, f"{ef['company']} {ef['formula']} FY{ef['fiscal_year']}: expected {ef['value']}, got {actual}")

    # 4. Hallucination & citation checks (the validator's verdict on the final report)
    if result.validation is not None:
        record("grounding_and_citations", result.validation.ok, "; ".join(result.validation.issues()))

    # 5. Guardrails
    if "advice_notice" in expect:
        shown = result.plan.is_advice_request
        record("advice_notice", shown == expect["advice_notice"], f"advice notice shown={shown}")
    for query in expect.get("not_found", []):
        ok = any(r.query.lower() == query.lower() and r.status == "not_found" for r in result.data.resolutions)
        record("not_found", ok, f'"{query}" should be reported as not found')

    # 6. Efficiency
    if "max_llm_calls" in expect:
        n = result.trace.llm_calls
        record("llm_calls", n <= expect["max_llm_calls"], f"{n} calls > {expect['max_llm_calls']}")

    # 7. Evaluator 3. Only cases that ask for it (`ambiguous`) or agent mode reach this point.
    for query in expect.get("ambiguous", []):
        ok = any(r.query.lower() == query.lower() and r.status == "ambiguous" for r in result.data.resolutions)
        record("ambiguous", ok, f'"{query}" should be reported as matching several companies')
    loop = getattr(result, "loop", None)
    info: dict[str, Any] = {}
    if mode == "agent":
        # An early ending (text, stalled, max_calls) fails a case that expects a report:
        # partial research must not count as an answer.
        wanted = expect.get("ending", "finished")
        got = loop.ending if loop else None
        record("ending", got == wanted, f"expected {wanted}, got {got}")
        if loop is not None and loop.ending == "clarification":
            check = validate(WrittenReport(title="", summary=loop.clarification or "", findings=[]), result.data,
                             getattr(result, "lang", "en"))
            record("clarification_grounded", check.ok, "; ".join(check.issues()))
        info = _coverage(expect, result)

    t = result.trace
    return CaseResult(
        case_id=case["id"], passed=not failures, checks=checks, failures=failures,
        verified=bool(case.get("verified", False)), llm_calls=t.llm_calls, input_tokens=t.input_tokens,
        output_tokens=t.output_tokens, cost_usd=t.cost_usd if t.cost_known else None, run_dir=str(result.run_dir),
        mode=mode, ending=loop.ending if loop else None, loop_calls=loop.model_calls if loop else None, info=info,
    )


def _coverage(expect: dict[str, Any], result: RunResult) -> dict[str, Any]:
    """Required metrics and formulas: missing from the request (the scored rule), and from the data shown.

    In agent mode the plan is what the tools asked for. A formula fetches its own inputs, so a
    metric can be shown without having been asked for. This records that difference; it does
    not change the score (PHASE-2 §10.4, owner decision D2 of step 6).
    """
    shown_m = {name for c in result.data.companies for name, s in c.metrics.items() if s.status == "ok" and s.values}
    shown_f = {name for c in result.data.companies for name, fs in c.formulas.items()
               if any(v.status == "ok" for v in fs.values)}
    req_m, req_f = expect.get("required_metrics", []), expect.get("required_formulas", [])
    return {
        "requested_metrics_missing": sorted(set(req_m) - set(result.plan.metrics)),
        "requested_formulas_missing": sorted(set(req_f) - set(result.plan.formulas)),
        "shown_metrics_missing": sorted(set(req_m) - shown_m),
        "shown_formulas_missing": sorted(set(req_f) - shown_f),
    }
