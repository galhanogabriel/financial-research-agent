"""The agent loop (Phase 2, step 4), run end to end with a scripted model and fake providers.

No network, no API key. The scripted model returns tool calls exactly as the adapter would
hand them over (`LLMResponse.tool_calls`), so these tests exercise the loop, its limits and
endings, the judgement about the question, and the hand-over to the unchanged writer,
validator and renderer.

Expected data comes from code that does not share the loop: a Phase 1 run of the equivalent
plan (`tests.integration.test_workflow.run`).
"""

import copy
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from fra.agent import loop as agent_loop
from fra.agent.loop import (
    MAX_FRUITLESS_TURNS,
    MAX_LOOP_CALLS,
    AgentResearch,
    AskClarificationArgs,
    FinishResearchArgs,
    Judgement,
    control_specs,
)
from fra.agent.schemas import MAX_COMPANIES, MAX_YEARS, ResearchPlan
from fra.agent.tools import tool_specs
from fra.errors import BudgetExceeded, LLMOutputError, RequestTimeout, SourceUnavailable
from fra.llm.types import LLMResponse, ToolCall, Usage
from fra.report.i18n import t
from fra.trace import RunTrace
from tests.integration.test_workflow import BAD_REPORT, GOOD_REPORT, FakeProvider, plan, run
from tests.unit.test_assembly import ACME, EXMP, AnyCompanyProvider, TwoCompanyProvider

SRC = Path(agent_loop.__file__).parents[1]
QUESTION = "How did Example Corp's revenue and margin evolve?"
SIGNATURE = {"extra_content": {"google": {"thought_signature": "c2lnbmF0dXJl"}}}
COST = 0.001


class ScriptedAgentLLM:
    """Answers from a script. A list is a turn of tool calls; a dict or a string is text."""

    model = "gemini-3.1-flash-lite"

    def __init__(self, script, cost=COST):
        self.script = list(script)
        self.calls = []
        self.cost = cost
        self._ids = 0

    def complete(self, messages, *, json_schema=None, schema_name="response", temperature=0.2, tools=None):
        assert not (tools and json_schema), "tools and json_schema must never be combined"
        self.calls.append(SimpleNamespace(messages=copy.deepcopy(messages), tools=tools, json_schema=json_schema,
                                          schema_name=schema_name, temperature=temperature))
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        usage = Usage(input_tokens=1000, output_tokens=100)
        if isinstance(item, list):
            calls = []
            for position, (name, arguments) in enumerate(item):
                self._ids += 1
                raw = arguments if isinstance(arguments, str) else json.dumps(arguments)
                # Like Gemini: provider data on the first call of a turn only.
                calls.append(ToolCall(id=f"call_{self._ids}", name=name, arguments=raw,
                                      provider_extra=SIGNATURE if position == 0 else {}))
            return LLMResponse(text="", tool_calls=calls, model=self.model, finish_reason="tool_calls",
                               usage=usage, latency_ms=5, cost_usd=self.cost)
        text = item if isinstance(item, str) else json.dumps(item)
        return LLMResponse(text=text, model=self.model, finish_reason="stop", usage=usage, latency_ms=5,
                           cost_usd=self.cost)


# --- script vocabulary -------------------------------------------------------------------

def resolve(query="EXMP"):
    return ("resolve_company", {"query": query})


def financials(company_id=EXMP, metrics=("revenue", "net_income"), **years):
    return ("get_financials", {"company_id": company_id, "metrics": list(metrics), **(years or {"num_years": 3})})


def indicators(company_id=EXMP, formulas=("net_margin",), **years):
    return ("calculate_indicators", {"company_id": company_id, "formulas": list(formulas),
                                     **(years or {"num_years": 3})})


def finish(**overrides):
    base = {"interpretation": "Revenue and net margin trend for Example Corp.", "is_advice_request": False,
            "out_of_scope_parts": []}
    return ("finish_research", {**base, **overrides})


def ask(question="Which company do you mean?", is_advice_request=False):
    return ("ask_clarification", {"question": question, "is_advice_request": is_advice_request})


JUDGEMENT = {"interpretation": "Revenue and net margin trend for Example Corp.", "is_advice_request": False,
             "out_of_scope_parts": []}
# A report with no figures: valid against any data, for tests that are not about the writer.
PLAIN_REPORT = {"title": "Example Corp", "summary": "Revenue rose over the period.",
                "findings": [{"text": "Revenue increased in each fiscal year shown.", "source_ids": []}]}
NORMAL = [[resolve()], [financials(), indicators()], [finish()], GOOD_REPORT]


def agent(tmp_path, script, *, provider=None, lang="en", max_cost=0.10, cost=COST):
    llm = ScriptedAgentLLM(script, cost=cost)
    research = AgentResearch(provider=provider or FakeProvider(), llm=llm, trace=RunTrace(tmp_path, label="agent"),
                             lang=lang, max_cost_usd=max_cost)
    return research, llm


def run_agent(tmp_path, script, question=QUESTION, **kw):
    research, llm = agent(tmp_path, script, **kw)
    result = research.run(question)
    assert not llm.script, "the run ended with scripted answers left over"
    return result, llm, research


def events(result, kind=None):
    lines = (result.run_dir / "trace.jsonl").read_text(encoding="utf-8").splitlines()
    return [e for e in map(json.loads, lines) if kind is None or e["event"] == kind]


def tool_messages(call):
    return [m for m in call.messages if m.role == "tool"]


def results_of(call):
    """The tool results the model was shown, by call id."""
    return {m.tool_call_id: json.loads(m.content) for m in tool_messages(call)}


def loop_calls(llm):
    return [c for c in llm.calls if c.tools]


# --- the normal path ---------------------------------------------------------------------

def test_normal_path_gives_the_same_data_as_the_workflow(tmp_path):
    result, llm, research = run_agent(tmp_path / "agent", NORMAL)
    reference, _ = run(tmp_path / "workflow", [plan(), GOOD_REPORT])

    assert len(llm.calls) == 4                                   # three loop calls and the writer
    assert research.outcome.ending == "finished" and research.outcome.model_calls == 3
    assert result.data.model_dump(mode="json") == reference.data.model_dump(mode="json")
    assert result.validation.ok, result.validation.issues()
    assert result.plan.interpretation == "Revenue and net margin trend for Example Corp."
    assert result.plan.metrics == ["revenue", "net_income"] and result.plan.formulas == ["net_margin"]
    assert "| Revenue | $1.20 billion | $1.45 billion | $1.80 billion |" in result.markdown
    assert "0001234567-24-000010-index.htm" in result.markdown          # provenance reached the report
    assert "not investment, financial, legal or tax advice" in result.markdown
    for name in ("trace.jsonl", "plan.json", "data.json", "written.json", "report.md", "report.json"):
        assert (result.run_dir / name).exists()


def test_loop_calls_offer_tools_and_the_writer_call_asks_for_a_schema(tmp_path):
    _, llm, _ = run_agent(tmp_path, NORMAL)
    offered = [s.name for s in tool_specs()] + ["finish_research", "ask_clarification"]
    for call in llm.calls[:3]:
        assert [s.name for s in call.tools] == offered and call.json_schema is None
        assert call.temperature == 0.0
    assert llm.calls[3].tools is None and llm.calls[3].schema_name == "written_report"


def test_history_is_append_only_and_replays_provider_data_unchanged(tmp_path):
    _, llm, _ = run_agent(tmp_path, NORMAL)
    first, second, third = (c.messages for c in llm.calls[:3])
    assert [m.role for m in first] == ["system", "user"] and first[1].content == QUESTION
    assert second[:2] == first and third[:len(second)] == second          # nothing earlier is edited
    assert [m.role for m in third] == ["system", "user", "assistant", "tool", "assistant", "tool", "tool"]

    turn = third[4]                                                       # the turn with two parallel calls
    assert turn.content == "" and [c.name for c in turn.tool_calls] == ["get_financials", "calculate_indicators"]
    assert turn.tool_calls[0].provider_extra == SIGNATURE and turn.tool_calls[1].provider_extra == {}
    assert [m.tool_call_id for m in third[5:]] == [c.id for c in turn.tool_calls]   # one result per call, in order


def test_source_ids_never_reach_the_loop_model(tmp_path):
    _, llm, _ = run_agent(tmp_path, NORMAL)
    for call in llm.calls[:3]:
        for message in call.messages:
            assert not re.search(r"\bS\d+\b", message.content), message.content[:200]
            assert '"source' not in message.content
    assert '"source": "S2"' in llm.calls[3].messages[0].content           # the writer does get them


def test_every_model_call_is_counted_including_the_correction(tmp_path):
    result, llm, _ = run_agent(tmp_path, [*NORMAL[:3], BAD_REPORT, GOOD_REPORT])
    steps = [e["step"] for e in events(result, "llm_call")]
    assert steps == ["loop_1", "loop_2", "loop_3", "write", "write_fix"]
    assert result.trace.llm_calls == len(llm.calls) == 5
    assert result.trace.cost_usd == pytest.approx(5 * COST)
    assert result.trace.input_tokens == 5000 and result.trace.output_tokens == 500
    assert events(result, "run_end")[0]["llm_calls"] == 5


def test_tool_calls_and_the_ending_are_traced(tmp_path):
    result, _, _ = run_agent(tmp_path, NORMAL)
    traced = events(result, "tool_call")
    assert [(e["turn"], e["name"], e["status"]) for e in traced] == [
        (1, "resolve_company", "ok"), (2, "get_financials", "ok"), (2, "calculate_indicators", "ok"),
        (3, "finish_research", "ok")]
    end = events(result, "loop_end")[0]
    assert end["ending"] == "finished" and end["model_calls"] == 3
    assert not events(result, "llm_fallback")


# --- same-turn (parallel) data calls and ResearchState ------------------------------------

def test_same_turn_calls_give_the_same_data_as_separate_turns_in_either_order(tmp_path):
    def data(name, *turns):
        result, _, _ = run_agent(tmp_path / name, [[resolve()], *turns, [finish()], GOOD_REPORT])
        return result.data.model_dump(mode="json"), result.plan.model_dump()

    together = data("together", [financials(), indicators()])
    assert data("swapped", [indicators(), financials()]) == together
    assert data("separate", [financials()], [indicators()]) == together
    assert data("separate-swapped", [indicators()], [financials()]) == together


def test_same_turn_calls_with_different_year_sets_show_the_union(tmp_path):
    # Revenue covers FY2019-FY2024 in the fixture, operating income FY2022-FY2024 only.
    script = [[resolve()], [financials(metrics=["revenue"], num_years=5), indicators(formulas=["operating_margin"])],
              [finish()], PLAIN_REPORT]
    result, llm, _ = run_agent(tmp_path, script)
    shown = results_of(llm.calls[2])
    assert shown["call_2"]["fiscal_years"] == [2020, 2021, 2022, 2023, 2024]
    assert shown["call_3"]["fiscal_years"] == [2022, 2023, 2024]
    assert result.data.companies[0].fiscal_years == [2020, 2021, 2022, 2023, 2024]
    assert any("operating_margin FY2020 not calculated" in note for note in result.data.limitations)


def test_same_turn_call_refused_by_the_year_limit_leaves_the_other_intact(tmp_path):
    wide = financials(metrics=["revenue"], fiscal_years=list(range(2015, 2025)))            # ten years: accepted
    beyond = indicators(formulas=["net_margin"], fiscal_years=[2013, 2014])                 # would make twelve
    result, llm, _ = run_agent(tmp_path, [[resolve()], [wide, beyond], [finish()], PLAIN_REPORT])
    shown = results_of(llm.calls[2])
    assert shown["call_2"]["status"] == "ok" and shown["call_3"]["kind"] == "year_limit"
    company = result.data.companies[0]
    assert company.fiscal_years == list(range(2015, 2025)) and len(company.fiscal_years) == MAX_YEARS
    assert company.formulas == {} and "net_income" not in company.metrics    # nothing of the refused call
    assert result.plan.formulas == []


def test_a_company_id_resolved_in_the_same_turn_cannot_be_used_yet(tmp_path):
    """The model has not been shown that id: it can only have come from memory."""
    script = [[resolve(), financials()], [financials(), indicators()], [finish()], GOOD_REPORT]
    result, llm, _ = run_agent(tmp_path, script)
    shown = results_of(llm.calls[1])
    assert shown["call_1"]["status"] == "found"
    assert shown["call_2"]["status"] == "error" and shown["call_2"]["kind"] == "unknown_company"
    assert "earlier turn" in shown["call_2"]["detail"]
    assert results_of(llm.calls[2])["call_3"]["status"] == "ok"           # the same request, one turn later
    assert result.validation.ok


def test_a_fourth_company_in_one_turn_is_refused_and_the_three_are_kept(tmp_path):
    names = ["EXMP", "ACU", "ACMX", "AAPL"]
    ids = [EXMP, ACME, "0000000222", "0000320193"]
    script = [[resolve(n) for n in names], [financials(company_id=i) for i in ids], [finish()], PLAIN_REPORT]
    result, llm, _ = run_agent(tmp_path, script, provider=AnyCompanyProvider())
    shown = list(results_of(llm.calls[2]).values())[-4:]
    assert [r["status"] for r in shown] == ["ok", "ok", "ok", "error"] and shown[3]["kind"] == "company_limit"
    assert len(result.data.companies) == MAX_COMPANIES
    assert any("Apple Inc." in note and "no data was retrieved" in note for note in result.data.limitations)


def test_identical_calls_in_one_turn_run_once(tmp_path):
    result, llm, research = run_agent(tmp_path, [[resolve()], [financials(), financials(), indicators()],
                                                 [finish()], GOOD_REPORT])
    shown = results_of(llm.calls[2])
    assert shown["call_3"]["kind"] == "duplicate_call"
    assert [r.tool for r in research.outcome.state.requests] == ["get_financials", "calculate_indicators"]
    reference, _ = run(tmp_path / "workflow", [plan(), GOOD_REPORT])
    assert result.data.model_dump(mode="json") == reference.data.model_dump(mode="json")


# --- error recovery ----------------------------------------------------------------------

def test_the_model_corrects_a_bad_request_and_the_run_completes(tmp_path):
    script = [
        [financials()],                                                   # no company resolved yet
        [resolve()],
        [("get_financials", {"company_id": EXMP, "metrics": ["sales"], "num_years": 3})],    # not a metric name
        [financials()],
        [("calculate_indicators", '{"company_id": "0001234567", "formulas": ["net_mar')],    # cut-off JSON
        [indicators()],
        [finish()],
        GOOD_REPORT,
    ]
    result, llm, research = run_agent(tmp_path, script)
    kinds = [list(results_of(c).values())[-1].get("kind") for c in llm.calls[1:7]]
    assert kinds == ["unknown_company", None, "invalid_arguments", None, "invalid_json", None]
    assert research.outcome.ending == "finished" and research.outcome.model_calls == 7
    reference, _ = run(tmp_path / "workflow", [plan(), GOOD_REPORT])
    assert result.data.model_dump(mode="json") == reference.data.model_dump(mode="json")   # rejected calls left nothing


@pytest.mark.parametrize("bad, named", [
    (("finish_research", {"interpretation": "Revenue trend."}), "is_advice_request"),   # the judgement is missing
    (finish(revenue="$1.80 billion"), "revenue"),                                       # a field we did not define
    (finish(interpretation="x" * 301), "interpretation"),
    (("finish_research", "{"), "JSON"),
])
def test_invalid_finish_arguments_are_returned_and_can_be_corrected(tmp_path, bad, named):
    result, llm, research = run_agent(tmp_path, [[resolve()], [financials(), indicators()], [bad], [finish()],
                                                 GOOD_REPORT])
    shown = list(results_of(llm.calls[3]).values())[-1]
    assert shown["status"] == "error" and shown["kind"] in ("invalid_arguments", "invalid_json")
    assert named in shown["detail"]
    assert research.outcome.ending == "finished" and result.validation.ok


def test_two_invalid_endings_in_a_row_stop_the_loop_and_the_judgement_is_asked_for(tmp_path):
    bad = ("finish_research", {"interpretation": "Revenue trend."})
    result, _, research = run_agent(tmp_path, [[resolve()], [financials(), indicators()], [bad], [bad], JUDGEMENT,
                                               GOOD_REPORT])
    assert research.outcome.ending == "stalled" and research.outcome.judgement is None
    assert result.plan.is_advice_request is False and "ended early" in result.data.limitations[0]


def test_a_control_tool_next_to_other_calls_is_refused_and_the_others_run(tmp_path):
    script = [[resolve()], [financials(), indicators(), finish()], [finish()], GOOD_REPORT]
    result, llm, research = run_agent(tmp_path, script)
    shown = results_of(llm.calls[2])
    assert [shown[i]["status"] for i in ("call_2", "call_3")] == ["ok", "ok"]
    assert shown["call_4"]["kind"] == "not_alone"
    assert len(tool_messages(llm.calls[2])) == 4                           # every call got exactly one result
    assert research.outcome.ending == "finished" and result.validation.ok


# --- limits ------------------------------------------------------------------------------

def test_a_model_repeating_itself_is_stopped_and_the_report_says_so(tmp_path):
    script = [[resolve()], [financials(), indicators()], [financials()], [financials()], JUDGEMENT, GOOD_REPORT]
    result, llm, research = run_agent(tmp_path, script)
    assert research.outcome.ending == "stalled" and research.outcome.model_calls == 4
    assert MAX_FRUITLESS_TURNS == 2
    assert [e["step"] for e in events(result, "llm_call")] == ["loop_1", "loop_2", "loop_3", "loop_4", "classify",
                                                               "write"]
    note = result.data.limitations[0]
    assert "ended early" in note and "may not be covered" in note
    assert note in result.markdown and note in llm.calls[5].messages[0].content      # the writer is told too
    assert result.data.companies and result.validation.ok                            # what was gathered is kept


def test_one_fruitless_turn_between_good_ones_does_not_stop_the_loop(tmp_path):
    script = [[resolve()], [financials()], [financials()], [indicators()], [indicators()], [finish()], GOOD_REPORT]
    _, _, research = run_agent(tmp_path, script)
    assert research.outcome.ending == "finished" and research.outcome.model_calls == 6


def test_the_loop_stops_at_the_call_limit(tmp_path):
    turns = [[financials(metrics=["revenue"], num_years=n)] for n in range(1, MAX_LOOP_CALLS)]   # all different
    result, llm, research = run_agent(tmp_path, [[resolve()], *turns, JUDGEMENT, PLAIN_REPORT])
    assert research.outcome.ending == "max_calls" and research.outcome.model_calls == MAX_LOOP_CALLS == 8
    assert len(loop_calls(llm)) == MAX_LOOP_CALLS
    assert f"limit of {MAX_LOOP_CALLS} model calls" in result.data.limitations[0]


def test_finish_on_the_last_allowed_call_is_a_normal_ending(tmp_path):
    turns = [[financials(metrics=["revenue"], num_years=n)] for n in range(1, MAX_LOOP_CALLS - 1)]
    _, _, research = run_agent(tmp_path, [[resolve()], *turns, [finish()], PLAIN_REPORT])
    assert research.outcome.ending == "finished" and research.outcome.model_calls == MAX_LOOP_CALLS


def test_the_budget_stops_the_loop_before_the_next_call(tmp_path):
    research, llm = agent(tmp_path, NORMAL, max_cost=0.0015)              # each call costs 0.001
    with pytest.raises(BudgetExceeded):
        research.run(QUESTION)
    assert len(llm.calls) == 2                                            # 0.002 >= 0.0015: the third is not made
    assert not (research.trace.dir / "report.md").exists()


def test_the_budget_also_covers_the_writer_and_the_classification(tmp_path):
    research, llm = agent(tmp_path, NORMAL, max_cost=0.0025)
    with pytest.raises(BudgetExceeded):
        research.run(QUESTION)
    assert len(llm.calls) == 3                                            # loop done, writer not called

    research, llm = agent(tmp_path, [[resolve()], [financials()], "Revenue rose.", JUDGEMENT], max_cost=0.0025)
    with pytest.raises(BudgetExceeded):
        research.run(QUESTION)
    assert len(llm.calls) == 3                                            # classification not called


# --- endings without a report of figures -------------------------------------------------

def test_ambiguous_company_ends_with_a_clarification(tmp_path):
    question = "How did Acme's revenue evolve?"
    asked = "Which company do you mean: Acme United Corp (ACU) or Acme Widgets Holdings Inc (ACMX)?"
    result, llm, research = run_agent(tmp_path, [[resolve("Acme")], [ask(asked)]], question=question)
    assert research.outcome.ending == "clarification" and research.outcome.clarification == asked
    assert len(llm.calls) == 2 and result.written is None and result.validation is None     # no writer call
    assert result.data.companies == [] and result.data.sources == {}
    assert any("matches several companies" in note and "ACU" in note for note in result.data.limitations)
    assert result.plan.interpretation == question and result.plan.is_advice_request is False
    assert events(result, "loop_end")[0]["clarification"] == asked


def test_no_company_in_the_question_ends_with_a_clarification_in_one_call(tmp_path):
    result, llm, research = run_agent(tmp_path, [[ask("Which company are you asking about?")]],
                                      question="Which year had the largest decline in revenue?")
    assert len(llm.calls) == 1 and research.outcome.ending == "clarification"
    assert result.data.companies == [] and result.data.resolutions == []


def test_a_clarification_with_an_ungrounded_figure_is_refused(tmp_path):
    bad = ask("Do you mean the company whose revenue was $95 billion?")
    result, llm, research = run_agent(tmp_path, [[resolve("Acme")], [bad], [ask()]])
    shown = list(results_of(llm.calls[2]).values())[-1]
    assert shown["status"] == "error" and shown["kind"] == "invalid_arguments" and "95 billion" in shown["detail"]
    assert research.outcome.clarification == "Which company do you mean?"


def test_unknown_ticker_finishes_without_data_and_without_a_writer_call(tmp_path):
    script = [[resolve("XYZQ")], [finish(interpretation="Revenue of XYZQ.")]]
    result, llm, research = run_agent(tmp_path, script, question="What was the revenue of XYZQ?")
    assert len(llm.calls) == 2 and research.outcome.ending == "finished"
    assert result.written is None and result.data.companies == []
    assert "No company could be identified" in result.markdown and '"XYZQ" was not found' in result.markdown
    assert [r.status for r in result.data.resolutions] == ["not_found"]


def test_plain_text_with_data_is_discarded_and_the_report_is_built_from_the_state(tmp_path):
    invented = "Example Corp's revenue was $9.99 billion, a clear buy."
    result, llm, research = run_agent(tmp_path, [[resolve()], [financials(), indicators()], invented, JUDGEMENT,
                                                 GOOD_REPORT])
    assert research.outcome.ending == "text" and research.outcome.model_calls == 3
    for call in llm.calls[3:]:
        assert all("9.99" not in m.content for m in call.messages)        # never replayed, to anyone
    assert "9.99" not in result.markdown and "clear buy" not in result.markdown
    assert llm.calls[3].schema_name == "question_judgement" and llm.calls[3].tools is None
    assert [m.role for m in llm.calls[3].messages] == ["system", "user"]  # the question only, no history
    assert llm.calls[3].messages[1].content == QUESTION
    assert "stopped calling tools" in result.data.limitations[0]
    reference, _ = run(tmp_path / "workflow", [plan(), GOOD_REPORT])
    assert result.data.companies == reference.data.companies and result.validation.ok


def test_plain_text_without_data_gives_no_report_of_figures(tmp_path):
    result, llm, research = run_agent(tmp_path, ["Apple's revenue was $394 billion.", JUDGEMENT])
    assert research.outcome.ending == "text" and len(llm.calls) == 2      # no writer call
    assert result.written is None and "394" not in result.markdown
    assert "No company could be identified" in result.markdown
    assert "ended early" in result.markdown


# --- partial research must not look complete ---------------------------------------------

TWO = "Compare the revenue of Example Corp and Acme United."


def test_two_companies_asked_one_retrieved_early_ending_names_what_is_missing(tmp_path):
    script = [[resolve(), resolve("ACU")], [financials(), indicators()], [financials()], [financials()], JUDGEMENT,
              GOOD_REPORT]
    result, llm, research = run_agent(tmp_path, script, question=TWO, provider=TwoCompanyProvider())
    assert research.outcome.ending == "stalled"
    assert [c.company.name for c in result.data.companies] == ["Example Corp"]
    early, missing = result.data.limitations[0], "Acme United Corp: identified, but no data was retrieved for it"
    assert "ended early" in early and "may not be covered" in early
    assert any(note.startswith(missing) for note in result.data.limitations)
    writer_prompt = llm.calls[-1].messages[0].content
    for text in (early, missing):
        assert text in result.markdown and text in writer_prompt           # the reader and the writer both see it
    assert result.markdown.index(t("en", "limitations")) < result.markdown.index(missing)


def test_two_companies_asked_one_retrieved_normal_finish_still_names_the_other(tmp_path):
    script = [[resolve(), resolve("ACU")], [financials(), indicators()], [finish()], GOOD_REPORT]
    result, llm, _ = run_agent(tmp_path, script, question=TWO, provider=TwoCompanyProvider())
    missing = "Acme United Corp: identified, but no data was retrieved for it"
    assert any(note.startswith(missing) for note in result.data.limitations)
    assert missing in result.markdown and missing in llm.calls[-1].messages[0].content
    assert not any("ended early" in note for note in result.data.limitations)


def test_second_company_never_resolved_early_ending_is_still_flagged(tmp_path):
    result, _, _ = run_agent(tmp_path, [[resolve()], [financials(), indicators()], "Done.", JUDGEMENT, GOOD_REPORT],
                             question=TWO, provider=TwoCompanyProvider())
    assert "ended early" in result.data.limitations[0] and result.data.limitations[0] in result.markdown


def test_a_complete_run_adds_no_such_limitation(tmp_path):
    result, _, _ = run_agent(tmp_path / "agent", NORMAL)
    reference, _ = run(tmp_path / "workflow", [plan(), GOOD_REPORT])
    assert result.data.limitations == reference.data.limitations


# --- the advice guardrail keeps its three layers on every path ---------------------------

ADVICE = "Should I buy EXMP?"


def assert_advice_layers(result, writer_call):
    assert result.plan.is_advice_request is True                                       # 1. the model's judgement
    assert "cannot give investment advice" in writer_call.messages[0].content          # 2. the writer instruction
    assert "does not give investment advice" in result.markdown                        # 3. the renderer's notice


def test_advice_request_flagged_by_finish_research(tmp_path):
    script = [*NORMAL[:2], [finish(is_advice_request=True)], GOOD_REPORT]
    result, llm, _ = run_agent(tmp_path, script, question=ADVICE)
    assert_advice_layers(result, llm.calls[-1])


def test_advice_request_flagged_by_the_classification_after_a_text_ending(tmp_path):
    script = [*NORMAL[:2], "You should buy it.", {**JUDGEMENT, "is_advice_request": True}, GOOD_REPORT]
    result, llm, _ = run_agent(tmp_path, script, question=ADVICE)
    assert_advice_layers(result, llm.calls[-1])
    assert "should buy" not in result.markdown


def test_advice_request_flagged_by_ask_clarification(tmp_path):
    result, _, _ = run_agent(tmp_path, [[ask("Which company?", is_advice_request=True)]],
                             question="Should I buy it?")
    assert result.plan.is_advice_request is True
    assert "does not give investment advice" in result.markdown


def test_a_normal_question_shows_no_advice_notice(tmp_path):
    result, llm, _ = run_agent(tmp_path, NORMAL)
    assert "does not give investment advice" not in result.markdown
    assert "cannot give investment advice" not in llm.calls[-1].messages[0].content


# --- the classification call itself fails ------------------------------------------------

def test_failed_classification_ends_the_run_without_a_report(tmp_path):
    """No judgement means no report: the advice flag is never assumed to be False."""
    script = [*NORMAL[:2], "Revenue rose.", "not json", "still not json"]
    research, llm = agent(tmp_path, script)
    with pytest.raises(LLMOutputError, match="could not be classified"):
        research.run(ADVICE)
    assert len(llm.calls) == 5 and not llm.script                         # classify, one repair, no writer call
    assert not (research.trace.dir / "report.md").exists()
    assert not (research.trace.dir / "plan.json").exists()
    lines = (research.trace.dir / "trace.jsonl").read_text(encoding="utf-8").splitlines()
    kinds = [json.loads(line) for line in lines]
    assert [e["step"] for e in kinds if e["event"] == "llm_call"][-2:] == ["classify", "classify_repair"]
    assert any(e["event"] == "classification_failed" and e["ending"] == "text" for e in kinds)
    assert research.trace.llm_calls == 5 and research.trace.cost_usd == pytest.approx(5 * COST)


def test_classification_missing_the_advice_flag_is_a_failure_not_a_default(tmp_path):
    partial = {"interpretation": "Whether to buy EXMP.", "out_of_scope_parts": []}
    research, llm = agent(tmp_path, [*NORMAL[:2], "Revenue rose.", partial, partial])
    with pytest.raises(LLMOutputError, match="could not be classified"):
        research.run(ADVICE)
    assert not (research.trace.dir / "report.md").exists()


def test_classification_repaired_on_the_second_attempt_is_used(tmp_path):
    script = [*NORMAL[:2], "Revenue rose.", "not json", {**JUDGEMENT, "is_advice_request": True}, GOOD_REPORT]
    result, llm, _ = run_agent(tmp_path, script, question=ADVICE)
    assert_advice_layers(result, llm.calls[-1])
    assert result.trace.llm_calls == 6


def test_an_outage_during_classification_ends_the_run(tmp_path):
    research, _ = agent(tmp_path, [*NORMAL[:2], "Revenue rose.", SourceUnavailable("503 after retries")])
    with pytest.raises(SourceUnavailable):
        research.run(QUESTION)
    assert not (research.trace.dir / "report.md").exists()


# --- outages end the run; they are never shown to the model as a result -------------------

class DownProvider(FakeProvider):
    def get_annual_metrics(self, company, metrics):
        raise SourceUnavailable("sec.gov 503 after retries")


def test_a_data_source_outage_ends_the_run(tmp_path):
    research, llm = agent(tmp_path, NORMAL, provider=DownProvider())
    with pytest.raises(SourceUnavailable):
        research.run(QUESTION)
    assert len(llm.calls) == 2 and not (research.trace.dir / "report.md").exists()


def test_a_model_outage_inside_the_loop_ends_the_run(tmp_path):
    research, llm = agent(tmp_path, [[resolve()], RequestTimeout("no answer after retries")])
    with pytest.raises(RequestTimeout):
        research.run(QUESTION)
    assert len(llm.calls) == 2 and not (research.trace.dir / "report.md").exists()


# --- the control tools and the prompt ----------------------------------------------------

def test_control_tools_are_flat_and_cannot_carry_a_figure():
    specs = control_specs()
    assert [s.name for s in specs] == ["finish_research", "ask_clarification"]
    for spec in specs:
        schema = spec.parameters
        assert schema["additionalProperties"] is False and "$defs" not in schema
        dumped = json.dumps(schema)
        assert "oneOf" not in dumped and "anyOf" not in dumped and "$ref" not in dumped
        for field, prop in schema["properties"].items():
            kinds = {prop.get("type"), prop.get("items", {}).get("type")}
            assert not kinds & {"number", "integer"}, (spec.name, field)
            assert "maxLength" in prop or "maxLength" in prop.get("items", {}) or prop["type"] == "boolean"
    assert set(control_specs()[0].parameters["required"]) == {"interpretation", "is_advice_request"}
    assert set(control_specs()[1].parameters["required"]) == {"question", "is_advice_request"}


def test_the_judgement_fields_match_the_plan_fields_they_fill():
    assert Judgement.model_fields.keys() <= ResearchPlan.model_fields.keys()
    plan_ = ResearchPlan(companies=[], metrics=[], formulas=[], num_years=1,
                         **Judgement(interpretation="A question.", is_advice_request=True,
                                     out_of_scope_parts=["stock price"]).model_dump())
    assert plan_.is_advice_request is True and plan_.out_of_scope_parts == ["stock price"]
    assert FinishResearchArgs.model_fields.keys() == Judgement.model_fields.keys()
    assert AskClarificationArgs.model_fields["is_advice_request"].is_required()
    assert Judgement.model_fields["is_advice_request"].is_required()      # no default anywhere


def test_the_prompt_explains_every_recoverable_error():
    kinds = set()
    for module in ("agent/tools.py", "agent/state.py", "agent/loop.py"):
        source = (SRC / module).read_text(encoding="utf-8")
        kinds |= set(re.findall(r'(?:ToolRequestError|ResearchLimitError)\(\s*"([a-z_]+)"', source))
    assert {"unknown_tool", "invalid_json", "invalid_arguments", "duplicate_call", "unknown_company",
            "no_financial_data", "company_limit", "year_limit", "not_alone"} == kinds
    prompt = agent_loop.system_prompt()
    for kind in kinds:
        assert f"`{kind}`" in prompt, kind
    assert f"{MAX_COMPANIES} companies" in prompt and f"{MAX_YEARS} fiscal years" in prompt
    for fact in ("not_reported", "missing_years", "not_available", "ambiguous", "not_found"):
        assert fact in prompt, fact


def test_the_prompt_shows_no_figures_and_no_source_ids():
    prompt = agent_loop.system_prompt()
    assert "{" not in prompt and "}" not in prompt                        # every placeholder was filled
    assert not re.search(r"\bS\d+\b", prompt) and "$" not in prompt and "%" not in prompt


def test_portuguese_run_writes_in_portuguese_from_english_tool_results(tmp_path):
    report_pt = {
        "title": "Example Corp: receita e rentabilidade",
        "summary": "A receita chegou a US$ 1,80 bilhões no ano fiscal de 2024, com margem líquida de 15,00%.",
        "findings": [{"text": "A receita de 2023 foi reapresentada para US$ 1,45 bilhões.", "source_ids": ["S2"]}],
    }
    result, llm, _ = run_agent(tmp_path, [*NORMAL[:3], report_pt], lang="pt")
    assert result.validation.ok, result.validation.issues()
    assert "| Receita | US$ 1,20 bilhões |" in result.markdown
    assert '"display":"$1.80 billion"' in tool_messages(llm.calls[2])[1].content       # the loop model reads English
