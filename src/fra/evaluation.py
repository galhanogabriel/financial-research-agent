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

from fra.agent.workflow import RunResult

# Version of the scoring rules: the checks below plus the grounding validator they reuse
# (fra.agent.validate). Written into every eval result file so a result set says which
# rules scored it. Increase it whenever a change can alter whether a saved run passes.
#   1  Phase 1 baseline v1. Not recorded in those files (the field did not exist yet).
#      Date digits were checked as financial numbers.
#   2  Dates are recognised and checked against the source data's dates, separately from
#      financial numbers (ADR-0007, commit b2981cc).
EVALUATOR_VERSION = 2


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


def load_cases(directory: str | Path) -> list[dict[str, Any]]:
    cases = []
    for path in sorted(Path(directory).glob("*.toml")):
        with path.open("rb") as f:
            case = tomllib.load(f)
        case.setdefault("id", path.stem)
        cases.append(case)
    return cases


def check_case(case: dict[str, Any], result: RunResult) -> CaseResult:
    expect = case.get("expect", {})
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

    t = result.trace
    return CaseResult(
        case_id=case["id"], passed=not failures, checks=checks, failures=failures,
        verified=bool(case.get("verified", False)), llm_calls=t.llm_calls, input_tokens=t.input_tokens,
        output_tokens=t.output_tokens, cost_usd=t.cost_usd if t.cost_known else None, run_dir=str(result.run_dir),
    )
