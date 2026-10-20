"""Phase 2.5, Step 4a: the chat evaluation runner, offline (scripted model, fake SEC provider).

The runner drives the production chat code (`ChatSession`, `run_turn`) exactly as the live
evaluation will, so these tests also show what a live result file and report will contain.
"""

import json
from pathlib import Path

import pytest

from fra.campaign import CampaignLimits
from fra.chat_eval import load_conversations, recompute, render_report, run_chat_evaluation
from fra.errors import NotFound, SourceUnavailable
from tests.integration.test_agent_loop import NORMAL, ScriptedAgentLLM, agent, ask, financials, finish, resolve
from tests.integration.test_chat_turns import ACME_DATA, BOTH_DATA, interrupting
from tests.integration.test_workflow import BAD_REPORT
from tests.unit.test_assembly import TwoCompanyProvider

EXMP, ACU, ACMX = "0001234567", "0000000111", "0000000222"
LLM_URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
SEC_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK0001234567.json"

FIRST = f"""
  [[conversation.turn]]
  input = "How did Example Corp do?"
    [[conversation.turn.expect]]
    ending = ["finished"]
    transition = ["none"]
    companies = ["{EXMP}"]
    metrics_include = ["revenue"]
    context_used = []
    context_new = ["{EXMP}"]
    state = "IDLE"
    context_after = ["{EXMP}"]
    report = "written"
    report_question_turn = 1
"""

CASES = f"""
[[conversation]]
id = "P-pronoun"
kind = "core"
repeat = 1
{FIRST}
  [[conversation.turn]]
  input = "And its net margin?"
    [[conversation.turn.expect]]
    ending = ["finished"]
    transition = ["none"]
    companies = ["{EXMP}"]
    formulas_include = ["net_margin"]
    context_used = ["{EXMP}"]
    context_new = []
    precedence_review = false
    state = "IDLE"
    context_after = ["{EXMP}"]
    report = "written"
    report_question_turn = 2

[[conversation]]
id = "X-switch"
kind = "core"
repeat = 1
{FIRST}
  [[conversation.turn]]
  input = "What about Acme United?"
    [[conversation.turn.expect]]
    ending = ["finished"]
    companies = ["{ACU}"]
    companies_absent = ["{EXMP}"]
    context_used = []
    context_new = ["{ACU}"]
    state = "IDLE"
    context_after = ["{ACU}"]

[[conversation]]
id = "C-clarify"
kind = "core"
repeat = 1

  [[conversation.turn]]
  input = "How did Acme do?"
    [[conversation.turn.expect]]
    ending = ["clarification"]
    transition = ["none"]
    companies = []
    candidates_include = ["{ACU}", "{ACMX}"]
    state = "AWAITING"
    pending_original_turn = 1
    context_after = []
    report = "clarification"
    report_question_turn = 1

  [[conversation.turn]]
  input = "ACU"
    [[conversation.turn.expect]]
    ending = ["finished"]
    transition = ["T3"]
    companies = ["{ACU}"]
    state = "IDLE"
    context_after = ["{ACU}"]
    report = "written"
    report_question_turn = 1

[[conversation]]
id = "F-focused"
kind = "focused"
repeat = 1
{FIRST}
"""

ACME_ASK = [[resolve("Acme")], [ask("Which Acme do you mean?")]]
GOOD = {("P-pronoun", 1): NORMAL, ("P-pronoun", 2): NORMAL,
        ("X-switch", 1): NORMAL, ("X-switch", 2): BOTH_DATA,         # the model keeps Example Corp: a failure
        ("C-clarify", 1): ACME_ASK, ("C-clarify", 2): ACME_DATA,
        ("F-focused", 1): NORMAL}


class Harness:
    """Builds each turn's research object from a script, the way `fra chat` would build it."""

    def __init__(self, tmp_path, scripts, *, provider=None, cost=0.001):
        self.root = tmp_path / "runs"
        self.scripts = dict(scripts)
        self.provider = provider or TwoCompanyProvider
        self.cost = cost
        self.built = []

    def build(self, conv, text, turn_limit):
        number = [t["input"] for t in conv["turn"]].index(text) + 1
        script = self.scripts[(conv["id"], number)]
        research, llm = agent(self.root, list(script), provider=self.provider(), max_cost=turn_limit, cost=self.cost)
        interrupting(llm)
        self.built.append({"conversation": conv["id"], "turn": number, "turn_limit": turn_limit, "research": research})
        return research


def evaluate(tmp_path, scripts=GOOD, *, cases=CASES, limits=CampaignLimits(campaign_budget_usd=0.15,
             run_cost_stop_usd=0.01), health=True, provider=None, **kw):
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path / "cases.toml"
    path.write_text(cases, encoding="utf-8")
    conversations, digest = load_conversations(path)
    harness = Harness(tmp_path, scripts, provider=provider)
    out = tmp_path / "result.json"
    doc = run_chat_evaluation(conversations, harness.build, out, limits=limits, pause=0, sleep=lambda s: None,
                              meta={"model": "gemini-3.1-flash-lite", "git_sha": "test", "cases_sha256": digest},
                              health=(lambda: ScriptedAgentLLM(["ok"], cost=0.001)) if health else None, **kw)
    return doc, conversations, harness, out


def turns_of(doc, conv_id):
    return [t for t in doc["turns"] if t["conversation_id"] == conv_id]


def verdict(doc, conv_id):
    return [s["verdict"] for s in doc["conversations"] if s["conversation_id"] == conv_id]


# --- a passing and a failing conversation ---------------------------------------------------

def test_a_passing_and_a_failing_conversation(tmp_path):
    doc, conversations, harness, out = evaluate(tmp_path)

    assert verdict(doc, "P-pronoun") == ["pass"] and verdict(doc, "C-clarify") == ["pass"]
    assert verdict(doc, "X-switch") == ["fail"]
    first, second = turns_of(doc, "X-switch")
    assert first["category"] == "pass"
    assert second["category"] == "interpretation_failure"
    assert second["plumbing_ok"] and second["grounding_ok"]            # the code did its job; the model did not
    assert any("companies_absent" in r for r in second["behaviour_failures"])
    assert doc["stopped_reason"] is None and doc["focused_skipped"] is None
    assert verdict(doc, "F-focused") == ["pass"]
    assert json.loads(out.read_text(encoding="utf-8"))["turns"] == doc["turns"]


def test_the_precedence_flag_is_plumbing_and_the_wrong_companies_are_still_a_failure(tmp_path):
    doc, _, harness, _ = evaluate(tmp_path)
    second = turns_of(doc, "X-switch")[1]
    trace = (Path(second["run_dir"]) / "trace.jsonl").read_text(encoding="utf-8").splitlines()
    chat_turn = json.loads(trace[-1])
    assert chat_turn["precedence_review"] is True                     # observability worked ...
    assert second["behaviour_ok"] is False                           # ... and the behaviour still failed


def test_a_clarification_turn_is_judged_on_its_own(tmp_path):
    doc, *_ = evaluate(tmp_path)
    ask_turn, answer = turns_of(doc, "C-clarify")
    assert ask_turn["category"] == "pass" and ask_turn["state_after"]["state"] == "AWAITING"
    assert ask_turn["state_after"]["pending"]["candidate_ids"] == [ACU, ACMX]
    assert answer["transition"] == "T3" and answer["state_after"]["context_ids"] == [ACU]


# --- cost: two ledgers, the health check, the guards ------------------------------------------

def test_every_response_is_counted_once_in_each_ledger(tmp_path):
    doc, *_ = evaluate(tmp_path)
    for t in doc["turns"]:
        events = [json.loads(x) for x in (Path(t["run_dir"]) / "trace.jsonl").read_text(encoding="utf-8").splitlines()]
        trace_cost = sum(e["cost_usd"] for e in events if e["event"] == "llm_call")
        assert t["guard_cost"] == pytest.approx(trace_cost) == pytest.approx(t["session_delta"])
    assert doc["health_check"]["ok"] and doc["health_check"]["cost_usd"] == pytest.approx(0.001)
    assert doc["estimated_cost_usd"] == pytest.approx(0.001 + sum(t["guard_cost"] for t in doc["turns"]))


def test_a_failed_health_check_stops_before_any_conversation(tmp_path, monkeypatch):
    path = tmp_path / "cases.toml"
    path.write_text(CASES, encoding="utf-8")
    conversations, _ = load_conversations(path)
    harness = Harness(tmp_path, GOOD)
    doc = run_chat_evaluation(conversations, harness.build, tmp_path / "r.json", meta={}, pause=0,
                              sleep=lambda s: None,
                              health=lambda: ScriptedAgentLLM([SourceUnavailable("HTTP 503", url=LLM_URL)]))
    assert doc["stopped_reason"] == "health check failed" and doc["turns"] == [] and harness.built == []
    assert doc["health_check"]["error"]["class"] == "SourceUnavailable"


def test_the_evaluation_budget_stops_new_calls_at_most_one_call_over(tmp_path):
    doc, _, harness, out = evaluate(tmp_path, limits=CampaignLimits(campaign_budget_usd=0.006, run_cost_stop_usd=0.01))
    # health 0.001 + first turn 4 x 0.001 = 0.005; the second turn makes one call (0.006), then the guard refuses.
    assert doc["estimated_cost_usd"] == pytest.approx(0.006)
    assert doc["estimated_cost_usd"] < 0.006 + 0.001 + 1e-9
    last = doc["turns"][-1]
    assert last["category"] == "eval_stopped" and last["error"]["kind"] == "campaign_budget"
    assert "evaluation budget" in doc["stopped_reason"]
    assert verdict(doc, "P-pronoun") == ["excluded"] and len(doc["turns"]) == 2
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert saved["stopped_reason"] == doc["stopped_reason"] and saved["finished"]


def test_the_per_turn_guard_stops_a_runaway_turn(tmp_path):
    doc, *_ = evaluate(tmp_path, limits=CampaignLimits(campaign_budget_usd=0.15, run_cost_stop_usd=0.0025))
    first = doc["turns"][0]
    assert first["category"] == "runaway" and first["guard_cost"] == pytest.approx(0.003)   # one call over 0.0025
    assert "per-turn limit" in doc["stopped_reason"]


def test_the_session_limit_and_the_evaluation_guard_work_together(tmp_path):
    # The application's own per-run limit (the session's turn limit) stops the turn first.
    doc, _, harness, _ = evaluate(tmp_path, per_run_limit=0.0025)
    assert harness.built[0]["turn_limit"] == pytest.approx(0.0025)        # min(per-run, session remainder)
    first = doc["turns"][0]
    assert first["category"] == "system_failure" and first["error"]["class"] == "BudgetExceeded"
    assert first["guard_cost"] == pytest.approx(0.003) == pytest.approx(first["session_delta"])
    assert doc["stopped_reason"] is None                                 # a failed turn does not stop the evaluation


def test_the_session_remainder_reaches_each_turn(tmp_path):
    _, _, harness, _ = evaluate(tmp_path)
    p = [b for b in harness.built if b["conversation"] == "P-pronoun"]
    assert p[0]["turn_limit"] == pytest.approx(0.10) and p[1]["turn_limit"] == pytest.approx(0.10 - 0.004)


# --- environment versus interpretation ------------------------------------------------------

def test_a_provider_outage_excludes_the_conversation_and_does_not_count_against_the_model(tmp_path):
    scripts = {**GOOD, ("P-pronoun", 1): [[resolve()], SourceUnavailable("HTTP 503", url=LLM_URL)]}
    doc, *_ = evaluate(tmp_path, scripts)
    assert turns_of(doc, "P-pronoun")[0]["category"] == "provider_outage"
    assert verdict(doc, "P-pronoun") == ["excluded"] and len(turns_of(doc, "P-pronoun")) == 1
    assert verdict(doc, "C-clarify") == ["pass"]


def test_three_outages_in_a_row_stop_the_evaluation(tmp_path):
    down = [[resolve()], SourceUnavailable("HTTP 503", url=LLM_URL)]
    scripts = {**GOOD, ("P-pronoun", 1): down, ("X-switch", 1): down, ("C-clarify", 1): down}
    doc, *_ = evaluate(tmp_path, scripts)
    assert "3 outages in a row" in doc["stopped_reason"]


class SecDown(TwoCompanyProvider):
    def get_annual_metrics(self, company, metrics):
        raise SourceUnavailable("HTTP 503", url=SEC_URL)


def test_an_sec_outage_is_a_data_source_outage(tmp_path):
    doc, *_ = evaluate(tmp_path, provider=SecDown)
    assert turns_of(doc, "P-pronoun")[0]["category"] == "data_source_outage"


class NoAcmeData(TwoCompanyProvider):
    def get_annual_metrics(self, company, metrics):
        if company.source_company_id == ACU:
            raise NotFound("no data")
        return super().get_annual_metrics(company, metrics)


def test_missing_source_data_is_not_an_interpretation_failure(tmp_path):
    scripts = {**GOOD, ("C-clarify", 2): [[resolve("ACU")], [financials(company_id=ACU)], [finish()]]}
    doc, *_ = evaluate(tmp_path, scripts, provider=NoAcmeData)
    answer = turns_of(doc, "C-clarify")[1]
    assert answer["category"] == "data_unavailable" and answer["plumbing_ok"]


# --- stop conditions that protect the evaluation's meaning ---------------------------------

def test_a_grounding_failure_stops_the_evaluation(tmp_path):
    scripts = {**GOOD, ("P-pronoun", 1): [*NORMAL[:3], BAD_REPORT, BAD_REPORT]}
    doc, *_ = evaluate(tmp_path, scripts)
    first = doc["turns"][0]
    assert first["category"] == "grounding_failure" and first["grounding_ok"] is False
    assert "grounding" in doc["stopped_reason"] and len(doc["turns"]) == 1


def test_a_plumbing_failure_stops_the_evaluation(tmp_path, monkeypatch):
    import fra.agent.chat as chat

    original = chat.compose
    monkeypatch.setattr(chat, "compose", lambda text, **kw: original(text, **kw) + " (tampered)")
    doc, *_ = evaluate(tmp_path)
    first = doc["turns"][0]
    assert first["category"] == "plumbing_failure"
    assert any("composed text" in f for f in first["plumbing_failures"])
    assert "plumbing failure" in doc["stopped_reason"]


def test_an_interrupted_evaluation_leaves_a_usable_file(tmp_path):
    scripts = {**GOOD, ("X-switch", 1): [[resolve()], "INTERRUPT"]}
    path = tmp_path / "cases.toml"
    path.write_text(CASES, encoding="utf-8")
    conversations, _ = load_conversations(path)
    harness = Harness(tmp_path, scripts)
    out = tmp_path / "r.json"
    with pytest.raises(KeyboardInterrupt):
        run_chat_evaluation(conversations, harness.build, out, meta={}, pause=0, sleep=lambda s: None)
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert saved["stopped_reason"] == "interrupted by the user" and saved["finished"]
    last = saved["turns"][-1]
    assert last["outcome"] == "stopped" and last["guard_cost"] == pytest.approx(0.001)
    assert [s["verdict"] for s in saved["conversations"]] == ["pass", "stopped"]
    assert render_report(saved, conversations)                           # still reportable


# --- focused cases, supplements, offline recomputation and the report -----------------------

def test_focused_cases_are_skipped_above_the_threshold_or_on_request(tmp_path):
    doc, *_ = evaluate(tmp_path, focused_threshold=0.0)
    assert "threshold" in doc["focused_skipped"] and not turns_of(doc, "F-focused")
    doc, *_ = evaluate(tmp_path / "b", focused=False)
    assert doc["focused_skipped"] == "not requested"


def test_a_supplemental_run_is_a_new_flagged_file(tmp_path):
    parent = tmp_path / "parent.json"
    parent.write_text("{}", encoding="utf-8")
    doc, _, _, out = evaluate(tmp_path, supplement={"parent": str(parent), "reason": "re-run an outage"})
    assert out != parent and parent.read_text(encoding="utf-8") == "{}"
    assert doc["supplement"]["reason"] == "re-run an outage"
    assert all(s["supplemental"] for s in doc["conversations"])


def test_verdicts_are_recomputed_offline_from_the_artifacts(tmp_path):
    doc, conversations, harness, out = evaluate(tmp_path)
    saved = json.loads(out.read_text(encoding="utf-8"))
    recheck = recompute(saved, conversations, harness.root)
    assert recheck["recomputed"] == len(doc["turns"]) and recheck["differences"] == []

    # Tampering with a saved artifact is detected.
    run_dir = Path(turns_of(doc, "P-pronoun")[1]["run_dir"])
    data = json.loads((run_dir / "data.json").read_text(encoding="utf-8"))
    data["companies"] = []
    (run_dir / "data.json").write_text(json.dumps(data), encoding="utf-8")
    assert len(recompute(saved, conversations, harness.root)["differences"]) == 1


def test_the_report_is_per_conversation_and_states_the_cost_honestly(tmp_path):
    doc, conversations, harness, _ = evaluate(tmp_path)
    report = render_report(doc, conversations, recompute(doc, conversations, harness.root))
    assert "| P-pronoun | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |" in report
    assert "| X-switch | 1 | 0 | 1 | 0 | 0 | 0 | 1 | 0 | 0 |" in report
    assert "not a bill" in report and "in flight" in report
    assert "**X-switch · run 1 · turn 2** (interpretation_failure)" in report
    assert "- every completed turn passed plumbing: yes" in report
    assert "- every core conversation that ran passed (outages excluded): NO" in report
    assert "Recomputed offline: 7 turns, 0 differences" in report


# --- the two scripts ------------------------------------------------------------------------

def _scripts():
    import sys

    sys.path.insert(0, str(Path(__file__).parents[2] / "evals"))
    import chat_report
    import run_chat_eval

    return run_chat_eval, chat_report


def test_the_dry_run_reads_no_settings_and_makes_no_call(monkeypatch, capsys):
    run_chat_eval, _ = _scripts()
    import fra.cli
    import fra.config

    def forbidden(*a, **k):
        raise AssertionError("the dry run must not build anything")

    monkeypatch.setattr(fra.config, "load_settings", forbidden)
    monkeypatch.setattr(fra.cli, "build_workflow", forbidden)
    assert run_chat_eval.main(["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "core      20 conversations   40 turns  est. $0.1026" in out
    assert "focused    3 conversations    6 turns  est. $0.0132" in out
    assert "budget $0.15 (health check included)" in out


def test_the_report_script_recomputes_offline(tmp_path, capsys):
    _, chat_report = _scripts()
    doc, conversations, harness, out = evaluate(tmp_path)
    assert chat_report.main([str(out), "--runs", str(harness.root), "--cases", str(tmp_path / "cases.toml")]) == 0
    report = out.with_suffix(".report.md").read_text(encoding="utf-8")
    assert "Recomputed offline: 7 turns, 0 differences" in report
    assert "| X-switch | 1 | 0 | 1 |" in report
