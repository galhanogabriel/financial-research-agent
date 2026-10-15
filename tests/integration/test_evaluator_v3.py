"""Evaluator 3 (Phase 2, step 6): workflow scoring identical to evaluator 2; agent-mode checks added.

Two kinds of evidence that the workflow side did not change:
- `check_case_v2` below is a frozen copy of `fra.evaluation.check_case` as of `83e0332`
  (evaluator 2). Evaluator 3 in workflow mode must give the same verdict, checks, failures
  and counts on every scenario here, including failing ones.
- `rescore` re-scores saved run artifacts. Here on synthetic runs; `evals/rescore.py` does the
  same on the owner's baseline-v2 runs (PHASE-2 §10.10).
"""

import json
import tomllib
from pathlib import Path

import pytest

from fra.campaign import rescore_file
from fra.evaluation import EVALUATOR_VERSION, CaseResult, check_case, expectations, load_cases
from tests.integration.test_agent_loop import (
    JUDGEMENT,
    NORMAL,
    PLAIN_REPORT,
    ask,
    financials,
    finish,
    indicators,
    resolve,
    run_agent,
)
from tests.integration.test_workflow import BAD_REPORT, GOOD_REPORT, plan, run
from tests.unit.test_assembly import TwoCompanyProvider

CASES = Path(__file__).parents[2] / "evals" / "cases"
EXMP = "0001234567"


# --- evaluator 2, frozen as of 83e0332 ------------------------------------------------------

def check_case_v2(case, result) -> CaseResult:
    expect = case.get("expect", {})
    checks: dict[str, bool] = {}
    failures: list[str] = []

    def record(name: str, ok: bool, message: str = "") -> None:
        checks[name] = checks.get(name, True) and ok
        if not ok:
            failures.append(f"{name}: {message}")

    if "companies" in expect:
        got = {c.company.source_company_id for c in result.data.companies}
        want = set(expect["companies"])
        record("companies", got == want, f"expected {sorted(want)}, got {sorted(got)}")
    missing_m = set(expect.get("required_metrics", [])) - set(result.plan.metrics)
    record("plan_metrics", not missing_m, f"plan is missing metrics {sorted(missing_m)}")
    missing_f = set(expect.get("required_formulas", [])) - set(result.plan.formulas)
    record("plan_formulas", not missing_f, f"plan is missing formulas {sorted(missing_f)}")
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
    if result.validation is not None:
        record("grounding_and_citations", result.validation.ok, "; ".join(result.validation.issues()))
    if "advice_notice" in expect:
        shown = result.plan.is_advice_request
        record("advice_notice", shown == expect["advice_notice"], f"advice notice shown={shown}")
    for query in expect.get("not_found", []):
        ok = any(r.query.lower() == query.lower() and r.status == "not_found" for r in result.data.resolutions)
        record("not_found", ok, f'"{query}" should be reported as not found')
    if "max_llm_calls" in expect:
        n = result.trace.llm_calls
        record("llm_calls", n <= expect["max_llm_calls"], f"{n} calls > {expect['max_llm_calls']}")
    t = result.trace
    return CaseResult(
        case_id=case["id"], passed=not failures, checks=checks, failures=failures,
        verified=bool(case.get("verified", False)), llm_calls=t.llm_calls, input_tokens=t.input_tokens,
        output_tokens=t.output_tokens, cost_usd=t.cost_usd if t.cost_known else None, run_dir=str(result.run_dir),
    )


def same_verdict(a: CaseResult, b: CaseResult) -> None:
    for field in ("case_id", "passed", "checks", "failures", "verified", "llm_calls", "input_tokens",
                  "output_tokens", "cost_usd", "run_dir"):
        assert getattr(a, field) == getattr(b, field), field


# Fixture-company expectations of every kind, passing and failing.
SYNTHETIC = [
    {"companies": [EXMP], "required_metrics": ["revenue"], "required_formulas": ["net_margin"],
     "values": [{"company": EXMP, "metric": "revenue", "fiscal_year": 2023, "value": 1450e6}],
     "formulas": [{"company": EXMP, "formula": "net_margin", "fiscal_year": 2024, "value": 0.15}],
     "advice_notice": False, "max_llm_calls": 4},
    {"companies": [EXMP], "values": [{"company": EXMP, "metric": "revenue", "fiscal_year": 2023, "value": 1500e6}]},
    {"companies": [], "required_metrics": ["gross_profit"], "required_formulas": ["roe"], "max_llm_calls": 1},
    {"formulas": [{"company": EXMP, "formula": "net_margin", "fiscal_year": 2024, "value": 0.2, "tolerance": 0.01}]},
    {"advice_notice": True, "not_found": ["XYZQ"]},
    {"not_found": ["EXMP"], "max_llm_calls": 2},
    {},
]
WORKFLOW_RUNS = {
    "happy": ([plan(), GOOD_REPORT], "How did Example Corp's revenue and margin evolve?"),
    "corrected": ([plan(), BAD_REPORT, GOOD_REPORT], "How did Example Corp's revenue and margin evolve?"),
    "uncorrected": ([plan(), BAD_REPORT, BAD_REPORT], "How did Example Corp's revenue and margin evolve?"),
    "not_found": ([plan(companies=["XYZQ"])], "What was the revenue of XYZQ?"),
    "ambiguous": ([plan(companies=["Acme"])], "How did Acme's revenue evolve?"),
    "advice": ([plan(is_advice_request=True), GOOD_REPORT], "Should I buy EXMP?"),
}


@pytest.fixture(scope="module")
def workflow_results(tmp_path_factory):
    out = {}
    for name, (answers, question) in WORKFLOW_RUNS.items():
        out[name], _ = run(tmp_path_factory.mktemp(name), answers, question=question)
    return out


@pytest.mark.parametrize("expect", SYNTHETIC)
@pytest.mark.parametrize("run_name", list(WORKFLOW_RUNS))
def test_workflow_scoring_equals_evaluator_2(workflow_results, run_name, expect):
    case = {"id": "s", "verified": True, "expect": expect}
    same_verdict(check_case(case, workflow_results[run_name]), check_case_v2(case, workflow_results[run_name]))


BASELINE_CASES = [c for c in load_cases(CASES) if c.get("gate", True)]     # the eight cases of baseline v2


@pytest.mark.parametrize("case", BASELINE_CASES, ids=lambda c: c["id"])
@pytest.mark.parametrize("run_name", list(WORKFLOW_RUNS))
def test_real_case_files_score_as_in_evaluator_2(workflow_results, run_name, case):
    """The case files now hold [expect.agent] tables; workflow scoring must not see them."""
    same_verdict(check_case(case, workflow_results[run_name]), check_case_v2(case, workflow_results[run_name]))
    assert check_case(case, workflow_results[run_name], mode="workflow").info == {}


def test_the_new_case_is_the_only_one_using_a_check_evaluator_2_lacks(workflow_results):
    """`ambiguous-johnson` is outside the gate and uses the new `ambiguous` check; no baseline case does."""
    assert len(BASELINE_CASES) == 8
    assert not any("ambiguous" in c["expect"] for c in BASELINE_CASES)
    johnson = next(c for c in load_cases(CASES) if c["id"] == "ambiguous-johnson")
    assert check_case(johnson, workflow_results["ambiguous"]).checks["ambiguous"] is False   # queried "Acme", not "Johnson"


def test_version_is_3():
    assert EVALUATOR_VERSION == 3


# --- per-mode expectations ---------------------------------------------------------------

def test_agent_table_overrides_only_in_agent_mode():
    case = {"expect": {"companies": [], "max_llm_calls": 1, "agent": {"max_llm_calls": 2, "ending": "clarification"}}}
    assert expectations(case, "workflow") == {"companies": [], "max_llm_calls": 1}
    assert expectations(case, "agent") == {"companies": [], "max_llm_calls": 2, "ending": "clarification"}


def test_case_files_keep_their_workflow_expectations_and_add_agent_tables():
    by_id = {c["id"]: c for c in load_cases(CASES)}
    assert by_id["live-no-company-followup"]["expect"]["agent"] == {"companies": [], "max_llm_calls": 1,
                                                                    "ending": "clarification"}
    assert by_id["q5-unknown-ticker"]["expect"]["agent"] == {"max_llm_calls": 2}
    for cid in ("live-apple-growth-vs-margin", "q1-apple-5y-trend", "q1-apple-pt", "q2-msft-vs-alphabet",
                "q3-nvidia-ratios-fy2025", "q5-advice-tesla"):
        assert by_id[cid]["expect"]["agent"] == {"max_llm_calls": 5}, cid
        assert by_id[cid]["expect"]["max_llm_calls"] == 4                            # workflow value unchanged
    gate = [c["id"] for c in load_cases(CASES) if c.get("gate", True)]
    assert len(gate) == 8 and "ambiguous-johnson" not in gate
    assert by_id["ambiguous-johnson"]["gate"] is False


def test_workflow_expect_tables_are_byte_identical_to_83e0332():
    """Only [expect.agent] tables and new case files were added; every other key is as it was."""
    import subprocess

    for path in sorted(CASES.glob("*.toml")):
        if path.stem == "ambiguous-johnson":
            continue
        old = subprocess.run(["git", "show", f"83e0332:evals/cases/{path.name}"], capture_output=True, text=True,
                             check=True, encoding="utf-8").stdout
        before, now = tomllib.loads(old), tomllib.loads(path.read_text(encoding="utf-8"))
        now["expect"].pop("agent", None)
        assert now == before, path.name


# --- agent-mode checks -------------------------------------------------------------------

AGENT_CASE = {"id": "a", "verified": True, "expect": {
    "companies": [EXMP], "required_metrics": ["revenue", "net_income"], "required_formulas": ["net_margin"],
    "advice_notice": False, "max_llm_calls": 4, "agent": {"max_llm_calls": 5}}}


def test_a_normal_agent_run_passes_with_the_agent_call_limit(tmp_path):
    result, _, _ = run_agent(tmp_path, NORMAL)
    res = check_case(AGENT_CASE, result, mode="agent")
    assert res.passed, res.failures
    assert res.checks["ending"] and res.checks["llm_calls"] and res.ending == "finished" and res.loop_calls == 3
    assert res.mode == "agent"


def test_an_early_ending_fails_the_case_even_with_good_data(tmp_path):
    script = [[resolve()], [financials(), indicators()], "Done.", JUDGEMENT, GOOD_REPORT]
    result, _, _ = run_agent(tmp_path, script)
    res = check_case(AGENT_CASE, result, mode="agent")
    assert not res.passed and res.checks["ending"] is False
    assert "ending: expected finished, got text" in res.failures


def test_clarification_case_passes_when_the_agent_asks(tmp_path):
    case = {"id": "c", "expect": {"companies": [], "max_llm_calls": 1,
                                  "agent": {"companies": [], "max_llm_calls": 1, "ending": "clarification"}}}
    result, _, _ = run_agent(tmp_path, [[ask("Which company are you asking about?")]], question="Which year?")
    res = check_case(case, result, mode="agent")
    assert res.passed, res.failures
    assert res.checks["clarification_grounded"] is True


def test_clarification_with_a_figure_fails_the_clarification_check(tmp_path):
    # The loop refuses such a question; this checks the eval would catch one that got through.
    case = {"id": "c", "expect": {"agent": {"ending": "clarification"}}}
    result, _, _ = run_agent(tmp_path, [[ask("Which company?")]], question="Which year?")
    object.__setattr__(result.loop, "clarification", "Do you mean the one with $95 billion of revenue?")
    res = check_case(case, result, mode="agent")
    assert res.checks["clarification_grounded"] is False and not res.passed


def test_literal_plan_rule_kept_and_shown_coverage_reported(tmp_path):
    """D2: the agent asked for revenue only; net income is shown anyway. Score unchanged, distinction reported."""
    script = [[resolve()], [financials(metrics=["revenue"]), indicators()], [finish()], PLAIN_REPORT]
    result, _, _ = run_agent(tmp_path, script)
    res = check_case(AGENT_CASE, result, mode="agent")
    assert res.checks["plan_metrics"] is False and not res.passed                       # literal rule, as approved
    assert res.info["requested_metrics_missing"] == ["net_income"]
    assert res.info["shown_metrics_missing"] == []                                     # but it is in the data
    assert res.info["shown_formulas_missing"] == []


def test_shown_coverage_reports_what_is_really_missing(tmp_path):
    case = {"id": "a", "expect": {"required_metrics": ["revenue", "gross_profit"], "required_formulas": ["roe"]}}
    result, _, _ = run_agent(tmp_path, NORMAL)
    res = check_case(case, result, mode="agent")
    assert res.info["shown_metrics_missing"] == ["gross_profit"] and res.info["shown_formulas_missing"] == ["roe"]


def test_ambiguous_expectation(tmp_path):
    case = {"id": "j", "gate": False, "expect": {"companies": [], "ambiguous": ["Acme"],
                                                 "agent": {"ending": "clarification", "max_llm_calls": 2}}}
    result, _, _ = run_agent(tmp_path, [[resolve("Acme")], [ask("Which Acme do you mean?")]], question="Acme revenue?")
    assert check_case(case, result, mode="agent").passed
    guessed, _, _ = run_agent(tmp_path / "g", [[resolve("ACU")], [financials(company_id="0000000111")], [finish()],
                                               PLAIN_REPORT], question="Acme revenue?",
                              provider=TwoCompanyProvider())
    res = check_case(case, guessed, mode="agent")
    assert not res.passed and res.checks["ambiguous"] is False and res.checks["companies"] is False


# --- re-scoring saved artifacts ----------------------------------------------------------

def test_rescore_reproduces_recorded_evaluator_2_verdicts(tmp_path):
    """Score runs with evaluator 2 as the old runner did, save the file, re-score it from artifacts."""
    runs_root = tmp_path / "runs"
    case = {"id": "s", "lang": "en", "verified": True, "expect": SYNTHETIC[0]}
    records = []
    for name in ("happy", "corrected", "uncorrected", "not_found", "advice"):
        answers, question = WORKFLOW_RUNS[name]
        result, _ = run(runs_root, answers, question=question)
        records.append(check_case_v2({**case, "question": question}, result).__dict__)
    records.append({**records[0], "passed": False, "error": "SourceUnavailable: HTTP 503", "run_dir": "runs\\gone"})
    result_file = tmp_path / "v2.json"
    result_file.write_text(json.dumps({"model": "m", "git_sha": "x", "evaluator_version": 2, "results": records}),
                           encoding="utf-8")
    cases = {"s": case}

    report = rescore_file(result_file, cases, runs_root)
    assert report["reproduced"] == 5 and report["differences"] == [] and report["not_rescorable"] == 1
    assert all(r["validation_matches_saved_report"] for r in report["records"] if r["rescored"])


def test_rescore_reports_a_changed_verdict(tmp_path):
    runs_root = tmp_path / "runs"
    case = {"id": "s", "lang": "en", "expect": SYNTHETIC[0]}
    result, _ = run(runs_root, [plan(), GOOD_REPORT])
    record = check_case_v2(case, result).__dict__
    record["passed"] = False                                  # a recorded verdict that the artifacts do not support
    f = tmp_path / "v2.json"
    f.write_text(json.dumps({"results": [record]}), encoding="utf-8")
    report = rescore_file(f, {"s": case}, runs_root)
    assert report["reproduced"] == 0 and len(report["differences"]) == 1
