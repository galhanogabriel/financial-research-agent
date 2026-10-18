"""Evaluation campaigns (Phase 2, step 6), offline: outcomes, cost limits, stopping, re-runs, report.

A campaign is many eval runs in a row, written to one file as it goes. Nothing here calls a
model or the network: `build` returns a workflow or an agent over the fixture data and a
scripted model, exactly as `fra.cli.build_workflow` would wire real ones.

Three budgets are kept apart and tested apart:
- the application's runtime budget (MAX_COST_PER_RUN_USD, $0.10): unchanged, inside every run;
- the campaign's limits ($0.20 in total, $0.01 per run): eval only, enforced by `CostGuard`;
- the 3x acceptance criterion: computed afterwards from the saved file by `evals/report.py`.
"""

import json
import sys
from pathlib import Path

import pytest

from fra.agent.loop import AgentResearch
from fra.agent.workflow import ResearchWorkflow
from fra.campaign import CampaignLimits, CostGuard, EvalLimitExceeded, run_campaign
from fra.errors import InvalidRequest, QuotaExhausted, RequestTimeout, SourceUnavailable
from fra.llm.types import LLMResponse, Usage
from fra.trace import RunTrace
from tests.integration.test_agent_loop import NORMAL, ScriptedAgentLLM
from tests.integration.test_workflow import GOOD_REPORT, FakeProvider, ScriptedLLM, plan

sys.path.insert(0, str(Path(__file__).parents[2] / "evals"))
from report import campaign_report, gate, load_attempts  # noqa: E402

EXMP = "0001234567"
REPORT_CASE = {"id": "r1", "question": "How did Example Corp's revenue and margin evolve?", "lang": "en",
               "verified": True, "expect": {"companies": [EXMP], "required_formulas": ["net_margin"],
                                            "advice_notice": False, "max_llm_calls": 4,
                                            "agent": {"max_llm_calls": 5}}}
EXTRA_CASE = {**REPORT_CASE, "id": "extra", "gate": False}


class Script:
    """Per (case, mode), a queue of behaviours: a list of answers, or an exception to raise at call n."""

    def __init__(self, cost=0.001):
        self.cost = cost
        self.queue: dict[tuple[str, str], list] = {}

    def add(self, case_id, mode, *behaviours):
        self.queue.setdefault((case_id, mode), []).extend(behaviours)
        return self

    def build(self, runs_dir):
        def build(case, mode):
            behaviour = self.queue[(case["id"], mode)].pop(0)
            answers = behaviour if isinstance(behaviour, list) else default_answers(mode)
            llm = (ScriptedAgentLLM if mode == "agent" else ScriptedLLM)(answers, cost=self.cost)
            if isinstance(behaviour, tuple):            # (call index, exception): fail on that call
                llm = Failing(llm, *behaviour)
            cls = AgentResearch if mode == "agent" else ResearchWorkflow
            return cls(provider=FakeProvider(), llm=llm, trace=RunTrace(runs_dir, label=case["id"]))
        return build


def default_answers(mode):
    return [a for a in NORMAL] if mode == "agent" else [plan(), GOOD_REPORT]


class Failing:
    def __init__(self, inner, at, exc):
        self.inner, self.at, self.exc, self.n = inner, at, exc, 0
        self.model = inner.model

    def complete(self, messages, **kw):
        self.n += 1
        if self.n == self.at:
            raise self.exc
        return self.inner.complete(messages, **kw)


def campaign(tmp_path, script, cases=(REPORT_CASE,), modes=("workflow", "agent"), repeat=1, limits=None, **kw):
    out = tmp_path / "campaign.json"
    doc = run_campaign(list(cases), list(modes), repeat, script.build(tmp_path / "runs"), out,
                       limits=limits or CampaignLimits(), meta={"model": "gemini-3.1-flash-lite", "git_sha": "t"},
                       pause=0, sleep=lambda s: None, **kw)
    assert json.loads(out.read_text(encoding="utf-8")) == json.loads(json.dumps(doc))      # the file is the record
    return doc


# --- outcomes ---------------------------------------------------------------------------

def test_completed_runs_record_everything_needed_to_reproduce_the_aggregates(tmp_path):
    doc = campaign(tmp_path, Script().add("r1", "workflow", None).add("r1", "agent", None))
    assert doc["evaluator_version"] == 3 and doc["stopped_reason"] is None
    wf, ag = doc["attempts"]
    assert (wf["mode"], wf["outcome"], wf["passed"], wf["attempt"], wf["supplemental"]) == ("workflow", "completed", True, 1, False)
    assert (ag["mode"], ag["outcome"], ag["passed"], ag["ending"], ag["loop_calls"]) == ("agent", "completed", True, "finished", 3)
    assert wf["ending"] is None and wf["loop_calls"] is None
    for a in (wf, ag):
        assert a["gate"] is True and a["error"] is None and a["llm_fallbacks"] == []
        assert a["cost_usd"] == pytest.approx(a["llm_calls"] * 0.001) and a["latency_ms"] >= 0
        assert a["input_tokens"] == 1000 * a["llm_calls"] and a["retries"] == 0
        assert a["cells"] and all(len(c) == 5 for c in a["cells"])
    assert ag["steps"] == ["loop_1", "loop_2", "loop_3", "write"] and ag["data_tools_same_turn"] is True
    assert doc["estimated_cost_usd"] == pytest.approx(0.002 + 0.004)


def test_an_outage_is_recorded_as_an_outage_with_its_context(tmp_path):
    exc = SourceUnavailable("HTTP 503 from https://llm.example/chat", url="https://llm.example/chat", status=503,
                            body='{"error": {"message": "overloaded"}}')
    doc = campaign(tmp_path, Script().add("r1", "agent", (2, exc)), modes=("agent",))
    a = doc["attempts"][0]
    assert a["outcome"] == "outage" and a["passed"] is False
    assert a["error"]["class"] == "SourceUnavailable" and a["error"]["status"] == 503
    assert "overloaded" in a["error"]["body"] and a["error"]["url"] == "https://llm.example/chat"
    assert a["cost_usd"] == pytest.approx(0.001)                 # the call that completed before it is counted


def test_genuine_failures_keep_their_error_context(tmp_path):
    signature = InvalidRequest("HTTP 400", status=400, url="https://llm.example/chat",
                               body='{"error": {"message": "Function call is missing a thought_signature"}}')
    doc = campaign(tmp_path, Script().add("r1", "agent", (2, signature)), modes=("agent",))
    a = doc["attempts"][0]
    assert a["outcome"] == "failure" and a["error"]["class"] == "InvalidRequest"
    assert "thought_signature" in a["error"]["body"]


def test_failed_classification_is_a_failure(tmp_path):
    script = Script().add("r1", "agent", [[("resolve_company", {"query": "EXMP"})], "text", "x", "y"])
    a = campaign(tmp_path, script, modes=("agent",))["attempts"][0]
    assert a["outcome"] == "failure" and a["error"]["class"] == "LLMOutputError"


# --- the evaluation's own cost limits ---------------------------------------------------

def test_cost_guard_stops_before_the_call_that_would_start_past_the_run_limit():
    inner = ScriptedLLM(["a"] * 10, cost=0.004)
    guard = CostGuard(inner, campaign_spent=0.0, limits=CampaignLimits(run_cost_stop_usd=0.01))
    for _ in range(3):
        guard.complete([])                                        # 0.004, 0.008, 0.012
    with pytest.raises(EvalLimitExceeded) as exc:
        guard.complete([])
    assert exc.value.kind == "run_cost" and len(inner.calls) == 3
    assert guard.run_spent == pytest.approx(0.012)               # it can end above the limit by one call, not more


def test_cost_guard_stops_at_the_campaign_budget():
    guard = CostGuard(ScriptedLLM(["a"] * 5, cost=0.001), campaign_spent=0.199,
                      limits=CampaignLimits(campaign_budget_usd=0.20))
    guard.complete([])
    with pytest.raises(EvalLimitExceeded) as exc:
        guard.complete([])
    assert exc.value.kind == "campaign_budget"


def test_cost_guard_needs_known_prices():
    class Unknown(ScriptedLLM):
        def complete(self, messages, **kw):
            return LLMResponse(text="a", model="x", finish_reason="stop", usage=Usage(), latency_ms=1, cost_usd=None)

    guard = CostGuard(Unknown(["a"]), campaign_spent=0.0, limits=CampaignLimits())
    with pytest.raises(EvalLimitExceeded, match="price"):
        guard.complete([])


def test_a_runaway_run_is_a_failure_and_stops_the_campaign(tmp_path):
    script = Script(cost=0.004).add("r1", "agent", None).add("extra", "agent", None)
    doc = campaign(tmp_path, script, cases=(REPORT_CASE, EXTRA_CASE), modes=("agent",),
                   limits=CampaignLimits(run_cost_stop_usd=0.01))
    assert len(doc["attempts"]) == 1
    a = doc["attempts"][0]
    assert a["outcome"] == "failure" and a["error"]["class"] == "EvalLimitExceeded"
    assert a["llm_calls"] == 3 and a["cost_usd"] == pytest.approx(0.012)     # stopped before the writer
    assert "per-run" in doc["stopped_reason"]


def test_the_runtime_budget_is_untouched(tmp_path):
    built = []
    script = Script()

    def build(case, mode):
        research = script.build(tmp_path / "runs")(case, mode)
        built.append(research)
        return research

    script.add("r1", "agent", None)
    run_campaign([REPORT_CASE], ["agent"], 1, build, tmp_path / "c.json", limits=CampaignLimits(run_cost_stop_usd=0.002),
                 meta={}, pause=0, sleep=lambda s: None)
    assert built[0].max_cost_usd == 0.10


def test_campaign_budget_stops_before_the_next_run_and_mid_run(tmp_path):
    script = Script().add("r1", "workflow", None, None, None)
    doc = campaign(tmp_path, script, modes=("workflow",), repeat=3, limits=CampaignLimits(campaign_budget_usd=0.003))
    # run 1 costs 0.002; run 2 is stopped by the guard before its second call; nothing after it
    assert [a["outcome"] for a in doc["attempts"]] == ["completed", "stopped"]
    assert doc["attempts"][1]["cost_usd"] == pytest.approx(0.001)
    assert doc["estimated_cost_usd"] == pytest.approx(0.003)
    assert "campaign budget" in doc["stopped_reason"]


# --- stopping conditions ----------------------------------------------------------------

def test_three_outages_in_a_row_stop_the_campaign(tmp_path):
    outage = (1, RequestTimeout("timed out"))
    doc = campaign(tmp_path, Script().add("r1", "workflow", outage, outage, outage, None), modes=("workflow",),
                   repeat=4)
    assert [a["outcome"] for a in doc["attempts"]] == ["outage"] * 3
    assert "3 provider outages in a row" in doc["stopped_reason"]


def test_quota_exhausted_stops_at_once(tmp_path):
    doc = campaign(tmp_path, Script().add("r1", "workflow", (1, QuotaExhausted("daily quota")), None),
                   modes=("workflow",), repeat=2)
    assert len(doc["attempts"]) == 1 and "quota" in doc["stopped_reason"]


def test_the_same_invalid_request_twice_stops_the_campaign(tmp_path):
    bad = (1, InvalidRequest("HTTP 400: bad field", status=400))
    doc = campaign(tmp_path, Script().add("r1", "agent", bad, bad, None), modes=("agent",), repeat=3)
    assert len(doc["attempts"]) == 2 and "same InvalidRequest" in doc["stopped_reason"]


def test_an_interrupted_campaign_keeps_its_attempts(tmp_path):
    script = Script().add("r1", "workflow", None, (1, KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        campaign(tmp_path, script, modes=("workflow",), repeat=2)
    doc = json.loads((tmp_path / "campaign.json").read_text(encoding="utf-8"))
    assert [a["outcome"] for a in doc["attempts"]] == ["completed", "stopped"]
    assert doc["stopped_reason"] == "interrupted by the user"


def test_modes_are_interleaved_and_take_turns_going_first(tmp_path):
    """Neither mode always runs first: whichever goes first meets a cold cache and the provider's state first."""
    script = Script().add("r1", "workflow", None, None, None).add("r1", "agent", None, None, None)
    doc = campaign(tmp_path, script, repeat=3)
    assert [(a["mode"], a["attempt"]) for a in doc["attempts"]] == [
        ("workflow", 1), ("agent", 1), ("agent", 2), ("workflow", 2), ("workflow", 3), ("agent", 3)]


def test_gate_cases_run_before_cases_outside_the_gate():
    from fra.campaign import order_cases

    cases = [{"id": "ambiguous-johnson", "gate": False}, {"id": "live-apple"}, {"id": "q5", "gate": True},
             {"id": "zz-extra", "gate": False}, {"id": "q1"}]
    assert [c["id"] for c in order_cases(cases)] == ["live-apple", "q5", "q1", "ambiguous-johnson", "zz-extra"]


def test_the_real_cases_run_gate_first():
    from fra.campaign import order_cases
    from fra.evaluation import load_cases

    ordered = order_cases(load_cases(Path(__file__).parents[2] / "evals" / "cases"))
    assert [c.get("gate", True) for c in ordered] == [True] * 8 + [False]
    assert ordered[-1]["id"] == "ambiguous-johnson"


def test_supplemental_runs_are_marked_and_point_to_their_parent(tmp_path):
    doc = campaign(tmp_path, Script().add("r1", "agent", None), modes=("agent",),
                   supplement={"parent": "evals/results/x.json", "reason": "fewer than 2 completed agent runs"})
    a = doc["attempts"][0]
    assert a["supplemental"] is True and doc["campaign"]["supplement"]["parent"] == "evals/results/x.json"


# --- the report and the acceptance criteria ---------------------------------------------

BASELINE = Path(__file__).parents[2] / "evals" / "results" / "20261006-1117-d08766d-gemini-3.1-flash-lite.json"


def attempt(case_id, mode, *, passed=True, outcome="completed", cost=0.003, grounding=True, gate=True, **extra):
    checks = {"companies": True, "grounding_and_citations": grounding}
    return {"case_id": case_id, "mode": mode, "gate": gate, "attempt": 1, "supplemental": False, "outcome": outcome,
            "passed": passed and outcome == "completed", "checks": checks if outcome == "completed" else {},
            "failures": [] if passed else ["x: y"], "info": {}, "llm_calls": 4, "input_tokens": 8000,
            "output_tokens": 600, "cost_usd": cost, "latency_ms": 20000, "retries": 0, "llm_fallbacks": [],
            "steps": [], "ending": "finished" if mode == "agent" else None, "loop_calls": 3 if mode == "agent" else None,
            "data_tools_same_turn": True if mode == "agent" else None, "cells": [], "run_dir": "runs\\x",
            "error": None if outcome == "completed" else {"class": "SourceUnavailable", "message": "503"}, **extra}


def write_campaign(tmp_path, attempts, name="c.json"):
    f = tmp_path / name
    f.write_text(json.dumps({"model": "m", "git_sha": "s", "evaluator_version": 3, "timestamp": "t",
                             "campaign": {"modes": ["workflow", "agent"]}, "attempts": attempts,
                             "stopped_reason": None, "estimated_cost_usd": 0}), encoding="utf-8")
    return f


def test_baseline_v2_reads_as_the_official_reference():
    attempts = load_attempts([BASELINE])
    assert len(attempts) == 24 and {a["mode"] for a in attempts} == {"workflow"}
    assert [a["outcome"] for a in attempts].count("outage") == 1
    ref = gate(attempts, attempts, gate_cases=None)["reference"]
    assert ref["completed"] == 23 and ref["passed"] == 23
    assert ref["mean_cost_usd"] == pytest.approx(0.029872 / 23) and ref["cost_limit_usd"] == pytest.approx(3 * 0.029872 / 23)


def test_gate_passes_within_all_three_criteria(tmp_path):
    agent = load_attempts([write_campaign(tmp_path, [attempt("q1", "agent", cost=0.0035) for _ in range(3)])])
    reference = load_attempts([write_campaign(tmp_path, [attempt("q1", "workflow", cost=0.0013)] * 3, "b.json")])
    g = gate(reference, agent, gate_cases={"q1"})
    assert g["accuracy"]["pass"] and g["grounding"]["pass"] and g["cost"]["pass"] and g["verdict"] == "PASS"


@pytest.mark.parametrize("change, failing", [
    ({"passed": False}, "accuracy"),
    ({"grounding": False, "passed": False}, "grounding"),
    ({"cost": 0.02}, "cost"),
])
def test_gate_fails_on_each_criterion(tmp_path, change, failing):
    runs = [attempt("q1", "agent", cost=0.003), attempt("q1", "agent", cost=0.003), attempt("q1", "agent", **change)]
    agent = load_attempts([write_campaign(tmp_path, runs)])
    reference = load_attempts([write_campaign(tmp_path, [attempt("q1", "workflow", cost=0.0013)] * 3, "b.json")])
    g = gate(reference, agent, gate_cases={"q1"})
    assert g[failing]["pass"] is False and g["verdict"] == "FAIL"


def test_outages_and_extra_cases_are_outside_the_gate(tmp_path):
    runs = [attempt("q1", "agent"), attempt("q1", "agent"), attempt("q1", "agent", outcome="outage", cost=0.5),
            attempt("extra", "agent", passed=False, gate=False, cost=0.5)]
    agent = load_attempts([write_campaign(tmp_path, runs)])
    reference = load_attempts([write_campaign(tmp_path, [attempt("q1", "workflow", cost=0.0013)] * 3, "b.json")])
    g = gate(reference, agent, gate_cases={"q1"})
    assert g["verdict"] == "PASS" and g["agent"]["completed"] == 2 and g["agent"]["outages"] == 1
    assert g["cost"]["mean_usd"] == pytest.approx(0.003)


def test_criteria_without_evidence_read_not_evaluated_in_the_report(tmp_path):
    """Presentation only: the verdict logic is unchanged; a criterion with no evidence is not shown as FAIL."""
    only_outages = write_campaign(tmp_path, [attempt("q1-apple-5y-trend", "agent", outcome="outage")] * 3)
    text = campaign_report([only_outages], baseline=BASELINE)
    rows = [line for line in text.splitlines() if line.startswith(("| Accuracy", "| Grounding", "| Cost"))]
    assert len(rows) == 3 and all(row.endswith("| NOT EVALUATED |") for row in rows)
    assert "**Verdict: NOT EVALUATED**" in text


def test_criteria_with_evidence_still_show_fail(tmp_path):
    runs = [attempt("q1-apple-5y-trend", "agent", passed=False, grounding=False, cost=0.02)] * 2
    text = campaign_report([write_campaign(tmp_path, runs)], baseline=BASELINE)
    rows = [line for line in text.splitlines() if line.startswith(("| Accuracy", "| Grounding", "| Cost"))]
    assert all(row.endswith("| FAIL |") for row in rows) and "**Verdict: FAIL**" in text


def test_cost_alone_is_not_evaluated_when_every_counted_run_failed(tmp_path):
    runs = [attempt("q1-apple-5y-trend", "agent", outcome="failure", cost=0.002)] * 2
    text = campaign_report([write_campaign(tmp_path, runs)], baseline=BASELINE)
    rows = {line.split("|")[1].strip().split(":")[0]: line for line in text.splitlines()
            if line.startswith(("| Accuracy", "| Grounding", "| Cost"))}
    assert rows["Accuracy"].endswith("| FAIL |") and rows["Cost"].endswith("| NOT EVALUATED |")
    assert "**Verdict: FAIL**" in text                     # unchanged: accuracy failed on real evidence


def test_no_agent_run_on_a_gate_case_is_not_evaluated_rather_than_failed(tmp_path):
    reference = load_attempts([write_campaign(tmp_path, [attempt("q1", "workflow", cost=0.0013)] * 3, "b.json")])
    only_extra = load_attempts([write_campaign(tmp_path, [attempt("extra", "agent", gate=False)])])
    assert gate(reference, only_extra, gate_cases={"q1"})["verdict"] == "NOT EVALUATED"
    outages = load_attempts([write_campaign(tmp_path, [attempt("q1", "agent", outcome="outage")] * 3, "o.json")])
    assert gate(reference, outages, gate_cases={"q1"})["verdict"] == "NOT EVALUATED"


def test_a_gate_case_with_one_counted_run_makes_the_verdict_provisional(tmp_path):
    reference = load_attempts([write_campaign(tmp_path, [attempt("q1", "workflow", cost=0.0013)] * 3, "b.json")])
    agent = load_attempts([write_campaign(tmp_path, [attempt("q1", "agent"), attempt("q1", "agent", outcome="outage")])])
    g = gate(reference, agent, gate_cases={"q1"})
    assert g["verdict"] == "PASS" and g["insufficient_cases"] == ["q1"]


def test_report_shows_modes_samples_outages_reruns_and_provenance(tmp_path):
    cell = ["0000320193", "revenue", 2024, 391035000000.0, "0000320193-24-000123"]
    other = ["0000320193", "revenue", 2024, 391035000001.0, "0000320193-24-000123"]
    runs = [attempt("q1", "workflow", cells=[cell]), attempt("q1", "agent", cells=[other]),
            attempt("q1", "agent", outcome="outage", cost=0.0),
            attempt("q1", "agent", plan_note=True, info={"requested_metrics_missing": ["net_income"],
                                                         "shown_metrics_missing": []}, passed=False,
                    llm_fallbacks=["provider rejected json_schema; using json_object"]),
            attempt("q2", "agent", supplemental=True)]
    first = write_campaign(tmp_path, runs[:4])
    text = campaign_report([first, write_campaign(tmp_path, runs[4:], "supp.json")], baseline=BASELINE)
    assert "## Workflow" in text and "## Agent" in text and "## Acceptance criteria (PHASE-2 §7, §10.2)" in text
    assert "| q1 | 3 | 2 | 1 | 0 | 0 |" in text                     # agent: attempts, completed, outages, failures, stopped
    assert "reduced sample (2 completed)" in text
    assert "insufficient (1 completed)" in text and "supplemental" in text
    assert "Provenance differences: 1" in text and "revenue FY2024" in text
    assert "asked differently, shown in the data: net_income" in text
    assert "llm_fallback" in text
    assert "baseline v2" in text and "$0.0039" in text


def test_the_old_report_still_reads_old_result_files(tmp_path):
    from report import summarize

    text = summarize([BASELINE], tmp_path / "no-runs")
    assert "| q5-unknown-ticker | 3 | 2/3 | 1 |" in text


# --- final review (step 6): costs kept apart, the guard, credentials ---------------------

from report import cost_breakdown  # noqa: E402

from fra.campaign import redact  # noqa: E402
from fra.errors import BudgetExceeded  # noqa: E402


Q1 = "q1-apple-5y-trend"


def test_gate_cost_failed_attempt_cost_and_campaign_cost_are_three_different_numbers(tmp_path):
    """A worked example of the three figures, by hand.

    Agent on gate case q1-apple-5y-trend (a baseline case, so the report puts it in the gate): completed runs cost 0.003, 0.003 and 0.004 (one of them fails its
    checks); one attempt fails with an error after spending 0.002; one hits an outage after
    0.001; one is stopped by the campaign budget after 0.0005. Outside the gate: 0.004.
    The same-session workflow: three runs of 0.0013.
    """
    agent = [attempt(Q1, "agent", cost=0.003), attempt(Q1, "agent", cost=0.003),
             attempt(Q1, "agent", cost=0.004, passed=False),
             attempt(Q1, "agent", outcome="failure", cost=0.002),
             attempt(Q1, "agent", outcome="outage", cost=0.001),
             attempt(Q1, "agent", outcome="stopped", cost=0.0005),
             attempt("extra", "agent", gate=False, cost=0.004)]
    workflow = [attempt(Q1, "workflow", cost=0.0013)] * 3
    f = write_campaign(tmp_path, agent + workflow)
    attempts = load_attempts([f])
    reference = load_attempts([write_campaign(tmp_path, workflow, "b.json")])
    g = gate(reference, attempts, gate_cases={Q1})

    # Official gate cost: completed gate-case agent runs only, whatever their checks said.
    assert g["agent"]["cost_runs"] == 3 and g["cost"]["mean_usd"] == pytest.approx((0.003 + 0.003 + 0.004) / 3)
    # Accuracy counts the failed attempt as not passed: 2 of 4. Outage and stop are excluded.
    assert (g["agent"]["passed"], g["agent"]["completed"]) == (2, 4) and g["accuracy"]["pass"] is False
    # The failed attempt's cost is reported apart, never averaged in.
    assert g["agent"]["failed_attempts_cost_usd"] == pytest.approx(0.002)
    # Campaign cost: every attempt, every mode, every case.
    spend = cost_breakdown(attempts)
    assert spend["total_usd"] == pytest.approx(0.003 + 0.003 + 0.004 + 0.002 + 0.001 + 0.0005 + 0.004 + 3 * 0.0013)
    assert spend["failure_usd"] == pytest.approx(0.002) and spend["outage_usd"] == pytest.approx(0.001)
    assert spend["stopped_usd"] == pytest.approx(0.0005)

    text = campaign_report([f], baseline=BASELINE)
    assert "Gate cost: agent mean per completed gate-case run: $0.0033 over 3 runs." in text
    assert "Failed attempts (gate cases, agent): 1 attempts, $0.0020 in total" in text
    assert "Campaign cost, every attempt of every mode and case: $0.0214" in text


def test_baseline_reference_cost_is_the_same_under_either_reading():
    """Baseline v2 has no failed attempts, so 'completed' and 'not an outage' select the same 23 runs."""
    ref = gate(load_attempts([BASELINE]), [], gate_cases=None)["reference"]
    assert ref["cost_runs"] == ref["completed"] == 23 and ref["failures"] == 0


class Recording:
    """A model that records how much the guard had seen spent when each call began."""

    model = "gemini-3.1-flash-lite"

    def __init__(self, guard_ref, cost):
        self.guard_ref, self.cost, self.started_at = guard_ref, cost, []

    def complete(self, messages, **kw):
        g = self.guard_ref[0]
        self.started_at.append((g.campaign_spent, g.run_spent))
        return LLMResponse(text="x", model=self.model, finish_reason="stop", usage=Usage(), latency_ms=1,
                           cost_usd=self.cost)


@pytest.mark.parametrize("campaign_spent, run_limit, budget", [(0.0, 0.01, 0.20), (0.195, 0.01, 0.20),
                                                               (0.0, 0.0105, 0.20)])
def test_no_model_call_begins_once_a_limit_is_reached(campaign_spent, run_limit, budget):
    ref = [None]
    inner = Recording(ref, cost=0.003)
    guard = CostGuard(inner, campaign_spent=campaign_spent,
                      limits=CampaignLimits(campaign_budget_usd=budget, run_cost_stop_usd=run_limit))
    ref[0] = guard
    with pytest.raises(EvalLimitExceeded):
        for _ in range(100):
            guard.complete([])
    for camp, run in inner.started_at:                                   # every call began below both limits
        assert run < run_limit and camp + run < budget
    overshoot = max(guard.run_spent - run_limit, campaign_spent + guard.run_spent - budget)
    assert 0 <= overshoot < inner.cost                                     # at most one call past the limit


def test_campaign_total_can_exceed_the_budget_by_less_than_one_call(tmp_path):
    script = Script().add("r1", "workflow", None, None, None)
    doc = campaign(tmp_path, script, modes=("workflow",), repeat=3, limits=CampaignLimits(campaign_budget_usd=0.0025))
    # run 1: 0.002; run 2 starts (0.002 < 0.0025), its first call ends at 0.003, its second is refused
    assert [a["outcome"] for a in doc["attempts"]] == ["completed", "stopped"]
    assert doc["estimated_cost_usd"] == pytest.approx(0.003)
    assert doc["estimated_cost_usd"] - 0.0025 < 0.001


def test_an_interrupted_attempt_keeps_its_partial_cost(tmp_path):
    script = Script().add("r1", "agent", (3, KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        campaign(tmp_path, script, modes=("agent",))
    doc = json.loads((tmp_path / "campaign.json").read_text(encoding="utf-8"))
    a = doc["attempts"][0]
    assert a["outcome"] == "stopped" and a["cost_usd"] == pytest.approx(0.002) and a["llm_calls"] == 2
    assert doc["estimated_cost_usd"] == pytest.approx(0.002)


def test_the_application_budget_still_acts_on_its_own_and_is_classified_as_such(tmp_path):
    """The run's own $0.10-style budget (here lowered on the run object only) is not the evaluation's limit."""
    script = Script()
    script.add("r1", "agent", None)

    def build(case, mode):
        research = script.build(tmp_path / "runs")(case, mode)
        research.max_cost_usd = 0.0015            # the application's budget, as a user could configure it
        return research

    doc = run_campaign([REPORT_CASE], ["agent"], 1, build, tmp_path / "c.json", limits=CampaignLimits(), meta={},
                       pause=0, sleep=lambda s: None)
    a = doc["attempts"][0]
    assert a["outcome"] == "failure" and a["error"]["class"] == "BudgetExceeded" and a["llm_calls"] == 2
    assert doc["stopped_reason"] is None                      # not an evaluation stop: the campaign goes on
    assert issubclass(BudgetExceeded, Exception) and not issubclass(BudgetExceeded, EvalLimitExceeded)


# --- credentials never reach the saved file ---------------------------------------------

KEY = "AIzaSyD-THIS-IS-NOT-A-REAL-KEY-0123456789"


@pytest.mark.parametrize("text", [
    f"HTTP 400 from https://llm.example/v1/chat?key={KEY}&alt=json",
    f'{{"error": {{"message": "API key {KEY} not valid"}}}}',
    "Authorization: Bearer abc.def-ghi_jkl",
    'headers: {"x-goog-api-key": "secret-value-123"}',
    "token=abcdef0123456789 in a redirect",
    "sk-proj-abcdefghijklmnop0123 echoed back",
])
def test_redaction_removes_credentials(text):
    cleaned = redact(text)
    for secret in (KEY, "abc.def-ghi_jkl", "secret-value-123", "abcdef0123456789", "sk-proj-abcdefghijklmnop0123"):
        assert secret not in cleaned
    assert "[REDACTED]" in cleaned


def test_redaction_keeps_what_is_needed_to_diagnose():
    body = '{"error": {"code": 400, "message": "Function call is missing a thought_signature", "status": "INVALID_ARGUMENT"}}'
    assert redact(body) == body
    message = "HTTP 503 from https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
    assert redact(message) == message
    assert redact("API key not valid. Please pass a valid API key.") == "API key not valid. Please pass a valid API key."


def test_known_secrets_are_removed_verbatim_even_without_a_pattern():
    assert redact("contact Jane Doe jane@example.com failed", ("Jane Doe jane@example.com",)) == \
        "contact [REDACTED] failed"


def test_saved_error_fields_are_redacted_end_to_end(tmp_path):
    leaky = InvalidRequest(f"HTTP 400 from https://llm.example/chat?key={KEY}: bad request", status=400,
                           url=f"https://llm.example/chat?key={KEY}",
                           body=("x" * 1990) + f'{{"echo": "Bearer {KEY}"}}')         # straddles the 2,000 cut
    out = tmp_path / "campaign.json"
    run_campaign([REPORT_CASE], ["agent"], 1, Script().add("r1", "agent", (2, leaky)).build(tmp_path / "runs"), out,
                 limits=CampaignLimits(), meta={}, pause=0, sleep=lambda s: None, secrets=("my-literal-api-key",))
    saved = out.read_text(encoding="utf-8")
    assert KEY not in saved and KEY[:20] not in saved
    error = json.loads(saved)["attempts"][0]["error"]
    assert error["class"] == "InvalidRequest" and error["status"] == 400 and "bad request" in error["message"]
    assert error["url"] == "https://llm.example/chat?key=[REDACTED]"
