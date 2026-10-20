"""Phase 2.5, Step 2: one chat turn through the real agent with a scripted model (ADR-0009).

What these tests establish is what code sends and records: the composed text reaches the
loop and nothing else, earlier turns' messages are never replayed, the session's context
changes only after a validated report, and cost is counted once whatever happens. What the
model does with the context is measured live, not here.
"""

import json

import pytest

from fra.agent.chat import (
    MAX_CLARIFICATION_ATTEMPTS,
    ChatSession,
    PendingClarification,
    TurnRefused,
    compose,
    run_turn,
    turn_context,
)
from fra.data.provider import Company, CompanyResolution
from fra.errors import BudgetExceeded, LLMOutputError, SourceUnavailable
from fra.trace import format_trace
from tests.integration.test_agent_loop import (
    JUDGEMENT,
    NORMAL,
    PLAIN_REPORT,
    agent,
    ask,
    events,
    financials,
    finish,
    indicators,
    resolve,
)
from tests.integration.test_workflow import BAD_REPORT, GOOD_REPORT
from tests.unit.test_assembly import ACME, TwoCompanyProvider

CONTEXT_HEADER = "[Conversation context"
ACME_DATA = [[resolve("ACU")], [financials(company_id=ACME), indicators(company_id=ACME)], [finish()], PLAIN_REPORT]
BOTH_DATA = [[resolve(), resolve("ACU")],
             [financials(), indicators(), financials(company_id=ACME), indicators(company_id=ACME)],
             [finish()], PLAIN_REPORT]


def turn(tmp_path, session, script, text, **kw):
    research, llm = agent(tmp_path, script, provider=TwoCompanyProvider(), **kw)
    return run_turn(session, research, text), llm, research


def after_first_turn(tmp_path) -> ChatSession:
    session = ChatSession()
    turn(tmp_path / "t1", session, NORMAL, "How did Example Corp's revenue and margin evolve?")
    return session


def first_loop_messages(llm):
    return [c for c in llm.calls if c.tools][0].messages


def writer_messages(llm):
    return [c for c in llm.calls if c.schema_name == "written_report"][-1].messages


def trace_cost(run_dir):
    lines = (run_dir / "trace.jsonl").read_text(encoding="utf-8").splitlines()
    return sum(e["cost_usd"] for e in map(json.loads, lines) if e["event"] == "llm_call")


# --- the first turn behaves like `fra ask --mode agent` ------------------------------------

def test_a_first_turn_sends_the_input_unchanged_and_sets_the_context(tmp_path):
    session = ChatSession()
    text = "How did Example Corp's revenue and margin evolve?"
    out, llm, _ = turn(tmp_path, session, NORMAL, text)

    assert first_loop_messages(llm)[1].content == text
    assert out.composed == text and out.context_update == "replaced"
    assert [c.name for c in session.context.companies] == ["Example Corp"]
    assert session.turns == 1 and session.spent_usd == pytest.approx(0.004)


def test_run_start_has_the_fields_of_an_ordinary_run_plus_chat(tmp_path):
    out, _, _ = turn(tmp_path / "chat", ChatSession(), NORMAL, "How did Example Corp do?")
    research, _ = agent(tmp_path / "plain", NORMAL, provider=TwoCompanyProvider())
    plain = research.run("How did Example Corp do?")

    chat_start = events(out.result, "run_start")[0]
    plain_start = events(plain, "run_start")[0]
    assert set(chat_start) == set(plain_start) | {"chat"}
    assert {k: chat_start[k] for k in plain_start if k != "t_ms"} == {k: plain_start[k] for k in plain_start
                                                                      if k != "t_ms"}
    assert chat_start["chat"] == {"turn": 1, "composed": "How did Example Corp do?", "context_offered": False}


def test_a_chat_turn_saves_the_same_artifacts_as_an_agent_run(tmp_path):
    out, _, _ = turn(tmp_path / "chat", ChatSession(), NORMAL, "How did Example Corp do?")
    research, _ = agent(tmp_path / "plain", NORMAL, provider=TwoCompanyProvider())
    plain = research.run("How did Example Corp do?")

    chat_files = {p.name for p in out.result.run_dir.iterdir()}
    assert chat_files == {p.name for p in plain.run_dir.iterdir()} | {"context.json"}
    assert (out.result.run_dir / "report.md").read_text(encoding="utf-8").split("- Generated")[0] \
        == (plain.run_dir / "report.md").read_text(encoding="utf-8").split("- Generated")[0]


# --- a follow-up: composed for the loop, original for the writer and the page ----------------

def test_a_follow_up_sends_the_composed_text_to_the_loop_only(tmp_path):
    session = after_first_turn(tmp_path)
    offered = session.context
    out, llm, _ = turn(tmp_path / "t2", session, NORMAL, "And its net margin?")

    assert first_loop_messages(llm)[1].content == compose("And its net margin?", context=offered)
    assert all(CONTEXT_HEADER not in m.content for m in writer_messages(llm))
    assert any("And its net margin?" in m.content for m in writer_messages(llm))
    saved = json.loads((out.result.run_dir / "report.json").read_text(encoding="utf-8"))
    assert saved["question"] == "And its net margin?"
    assert out.result.markdown.count(CONTEXT_HEADER) == 0
    assert "And its net margin?" in out.result.markdown


def test_the_offered_context_is_saved_with_the_turn(tmp_path):
    session = after_first_turn(tmp_path)
    offered = session.context
    out, _, _ = turn(tmp_path / "t2", session, NORMAL, "And its net margin?")

    saved = json.loads((out.result.run_dir / "context.json").read_text(encoding="utf-8"))
    assert saved == {"turn": 2, "original": "And its net margin?",
                     "composed": compose("And its net margin?", context=offered),
                     "context_offered": offered.model_dump()}
    assert events(out.result, "run_start")[0]["chat"]["context_offered"] is True


def test_no_earlier_assistant_or_tool_message_is_ever_sent_again(tmp_path):
    session = ChatSession()
    calls = []
    for i, text in enumerate(["How did Example Corp do?", "And its net margin?", "And for 2023?"]):
        _, llm, _ = turn(tmp_path / f"t{i}", session, NORMAL, text)
        calls.append(llm.calls)
    for turn_calls in calls[1:]:
        first = [c for c in turn_calls if c.tools][0]
        assert [m.role for m in first.messages] == ["system", "user"]
        writer = [c for c in turn_calls if c.schema_name == "written_report"][0]
        assert all(m.role in ("system", "user") for m in writer.messages)


# --- what may update the context (owner safeguard 2) ---------------------------------------

def test_a_validated_report_replaces_the_context(tmp_path):
    session = after_first_turn(tmp_path)
    out, _, _ = turn(tmp_path / "t2", session, ACME_DATA, "And Acme United?")
    assert out.context_update == "replaced" and out.result.validation.ok
    assert [c.name for c in session.context.companies] == ["Acme United Corp"]


def test_a_report_with_validation_warnings_leaves_the_context_unchanged(tmp_path):
    session = after_first_turn(tmp_path)
    before = session.context
    script = [[resolve()], [financials(), indicators()], [finish()], BAD_REPORT, BAD_REPORT]
    out, _, _ = turn(tmp_path / "t2", session, script, "And its revenue change?")
    assert not out.result.validation.ok
    assert out.context_update == "unchanged" and session.context == before


def test_an_early_ending_with_data_leaves_the_context_unchanged(tmp_path):
    session = after_first_turn(tmp_path)
    before = session.context
    script = [[resolve("ACU")], [financials(company_id=ACME)], "Here is what I found.", JUDGEMENT, PLAIN_REPORT]
    out, _, research = turn(tmp_path / "t2", session, script, "And Acme United?")
    assert research.outcome.ending == "text" and out.result.validation.ok
    assert out.context_update == "unchanged" and session.context == before


def test_a_clarification_leaves_the_context_unchanged(tmp_path):
    session = after_first_turn(tmp_path)
    before = session.context
    out, _, _ = turn(tmp_path / "t2", session, [[resolve("Acme")], [ask("Which Acme do you mean?")]],
                     "And Acme's revenue?")
    assert out.ending == "clarification"
    assert out.context_update == "unchanged" and session.context == before


def test_a_finished_turn_without_data_clears_the_context(tmp_path):
    session = after_first_turn(tmp_path)
    out, _, _ = turn(tmp_path / "t2", session, [[resolve("XYZQ")], [finish()]], "What about XYZQ?")
    assert out.result.data.companies == []
    assert out.context_update == "cleared" and session.context is None


# --- failures: cost counted once, state unchanged, partial trace kept ----------------------

def interrupting(llm):
    """KeyboardInterrupt is not an Exception, so the scripted model cannot raise it from its script."""
    complete = llm.complete

    def wrapped(*args, **kwargs):
        if llm.script and llm.script[0] == "INTERRUPT":
            llm.script.pop(0)
            raise KeyboardInterrupt
        return complete(*args, **kwargs)

    llm.complete = wrapped
    return llm


@pytest.mark.parametrize(("failure", "raised"), [(SourceUnavailable("HTTP 503"), SourceUnavailable),
                                                 ("INTERRUPT", KeyboardInterrupt)])
def test_a_failed_or_interrupted_turn_counts_its_cost_and_changes_nothing_else(tmp_path, failure, raised):
    session = after_first_turn(tmp_path)
    before, spent = session.context, session.spent_usd
    research, llm = agent(tmp_path / "t2", [[resolve()], failure], provider=TwoCompanyProvider())
    interrupting(llm)
    with pytest.raises(raised):
        run_turn(session, research, "And its net margin?")

    assert session.context == before
    assert session.turns == 2
    assert session.spent_usd == pytest.approx(spent + 0.001)          # the one response that came back
    assert (research.trace.dir / "trace.jsonl").exists() and (research.trace.dir / "context.json").exists()


def test_a_refused_session_starts_nothing(tmp_path):
    session = ChatSession(turns=20, spent_usd=0.03)
    research, llm = agent(tmp_path, NORMAL, provider=TwoCompanyProvider())
    with pytest.raises(TurnRefused):
        run_turn(session, research, "How did Example Corp do?")
    assert llm.calls == [] and (session.turns, session.spent_usd) == (20, 0.03)
    assert not (research.trace.dir / "trace.jsonl").exists()


def test_the_turn_limit_passed_to_the_run_stops_it_before_the_next_call(tmp_path):
    session = ChatSession(spent_usd=0.09)
    research, llm = agent(tmp_path, NORMAL, provider=TwoCompanyProvider(), max_cost=0.0015)
    with pytest.raises(BudgetExceeded):
        run_turn(session, research, "How did Example Corp do?")
    assert len(llm.calls) == 2                       # 0.001 + 0.001 >= 0.0015: the third call never starts
    assert session.spent_usd == pytest.approx(0.092)  # above the run's limit by at most the last call
    assert session.turns == 1


def test_cost_is_counted_exactly_once_per_response_over_several_turns(tmp_path):
    session = ChatSession()
    dirs = []
    for i, (script, text) in enumerate([(NORMAL, "How did Example Corp do?"), (ACME_DATA, "And Acme United?")]):
        out, _, _ = turn(tmp_path / f"t{i}", session, script, text)
        dirs.append(out.result.run_dir)
    assert session.spent_usd == pytest.approx(sum(trace_cost(d) for d in dirs))
    assert session.turns == 2


# --- precedence: observed, not enforced (owner safeguard 3) --------------------------------

@pytest.mark.parametrize(("text", "script", "used", "new", "review"), [
    ("And its net margin?", NORMAL, ["Example Corp"], [], False),
    ("What about Acme United?", ACME_DATA, [], ["Acme United Corp"], False),
    ("Compare it with Acme United", BOTH_DATA, ["Example Corp"], ["Acme United Corp"], False),
    ("And Acme United?", BOTH_DATA, ["Example Corp"], ["Acme United Corp"], True),
])
def test_context_use_is_reported_and_a_possible_precedence_failure_flagged(tmp_path, text, script, used, new, review):
    session = after_first_turn(tmp_path)
    out, _, _ = turn(tmp_path / "t2", session, script, text)
    assert [c.name for c in out.usage.used] == used
    assert [c.name for c in out.usage.new] == new
    assert out.precedence_review is review
    recorded = events(out.result, "chat_turn")[0]
    assert recorded["used"] == used and recorded["new"] == new and recorded["precedence_review"] is review


def test_the_context_left_by_a_turn_is_built_from_its_plan_and_data(tmp_path):
    session = ChatSession()
    out, _, _ = turn(tmp_path, session, NORMAL, "How did Example Corp do?")
    assert session.context == turn_context(out.result.plan, out.result.data)


# =========================================================================================
# Step 3: the clarification state machine (ADR-0009, Decision 4)
# =========================================================================================

ACME_Q = "How did Acme's revenue evolve?"
ACME_ASK = [[resolve("Acme")], [ask("Which Acme do you mean?")]]
EXMP_RESEARCH = [[resolve("EXMP")], [financials(), indicators()], [finish()]]
JNJ = Company(source="sec_edgar", source_company_id="0000200406", name="JOHNSON & JOHNSON", tickers=["JNJ"])
JCI = Company(source="sec_edgar", source_company_id="0000833444", name="Johnson Controls International plc",
              tickers=["JCI"])


class JohnsonProvider(TwoCompanyProvider):
    """The fixture's companies, plus an ambiguous "Johnson" with candidates disjoint from Acme's."""

    def resolve_company(self, query):
        if query.lower() == "johnson":
            return CompanyResolution(query=query, status="ambiguous", candidates=[JNJ, JCI])
        return super().resolve_company(query)


def awaiting(tmp_path, *, context_first=False) -> ChatSession:
    """A session waiting for the answer to "Which Acme do you mean?"."""
    session = after_first_turn(tmp_path) if context_first else ChatSession()
    turn(tmp_path / "ask", session, ACME_ASK, ACME_Q)
    return session


def answer(tmp_path, session, script, reply, provider=None):
    research, llm = agent(tmp_path, script, provider=provider or TwoCompanyProvider())
    return run_turn(session, research, reply), llm, research


def report_question(out):
    return json.loads((out.result.run_dir / "report.json").read_text(encoding="utf-8"))["question"]


def test_a_clarification_in_idle_creates_the_pending_question(tmp_path):
    session = after_first_turn(tmp_path)
    context = session.context
    out, _, _ = turn(tmp_path / "ask", session, ACME_ASK, ACME_Q)

    assert out.transition is None and out.ending == "clarification"
    pending = session.pending
    assert pending.original_question == ACME_Q and pending.asked == "Which Acme do you mean?"
    assert [c.ticker for c in pending.candidates] == ["ACU", "ACMX"]
    assert pending.context == context and pending.attempts == 0
    assert session.context == context                                  # unchanged, as in Step 2


def test_the_reply_is_composed_with_the_pending_question_and_its_context(tmp_path):
    session = awaiting(tmp_path, context_first=True)
    pending = session.pending
    out, llm, _ = answer(tmp_path / "a", session, ACME_DATA, "ACU")
    first = first_loop_messages(llm)
    assert [m.role for m in first] == ["system", "user"]
    assert first[1].content == compose("ACU", pending=pending)
    start = events(out.result, "run_start")[0]
    assert start["question"] == ACME_Q and start["chat"]["reply"] == "ACU"


def test_t3_a_completed_validated_report_resolves_the_question(tmp_path):
    session = awaiting(tmp_path)
    out, _, _ = answer(tmp_path / "a", session, ACME_DATA, "ACU")
    assert out.transition == "T3" and out.result.validation.ok
    assert session.pending is None
    assert [c.name for c in session.context.companies] == ["Acme United Corp"]
    assert report_question(out) == ACME_Q                               # the original research question
    assert f"**Question:** {ACME_Q}" in out.result.markdown


@pytest.mark.parametrize(("script", "why"), [
    ([[resolve("ACU")], [financials(company_id=ACME)], "Done.", JUDGEMENT, PLAIN_REPORT], "early ending"),
    ([[resolve("ACU")], [financials(company_id=ACME), indicators(company_id=ACME)], [finish()],
      BAD_REPORT, BAD_REPORT], "validation warnings"),
])
def test_t3i_a_candidate_identified_without_a_completed_report_keeps_the_question(tmp_path, script, why):
    session = awaiting(tmp_path)
    before = session.context
    out, _, _ = answer(tmp_path / "a", session, script, "ACU")
    assert out.transition == "T3i", why
    assert out.result is not None                                       # the partial page is still shown
    assert session.pending.original_question == ACME_Q and session.pending.attempts == 1
    assert session.context == before


def test_t5_no_writer_no_page_and_an_explicit_terminal_event(tmp_path):
    session = awaiting(tmp_path)
    out, llm, research = answer(tmp_path / "a", session, EXMP_RESEARCH, "the one that isn't ACU")
    assert out.transition == "T5" and out.result is None
    assert len(llm.calls) == 3 and not any(c.schema_name == "written_report" for c in llm.calls)
    assert not (research.trace.dir / "report.md").exists()
    assert session.pending.attempts == 1 and session.pending.original_question == ACME_Q

    lines = [json.loads(x) for x in (research.trace.dir / "trace.jsonl").read_text(encoding="utf-8").splitlines()]
    end = [e for e in lines if e["event"] == "run_end"]
    assert len(end) == 1 and end[0]["ended"] == "clarification_needed" and end[0]["validation_ok"] is None
    assert lines[-1]["event"] == "chat_turn" and lines[-1]["transition"] == "T5"
    assert "clarification_needed" in format_trace(research.trace.dir)


def test_t5_after_a_short_reply_with_no_data(tmp_path):
    session = awaiting(tmp_path)
    out, _, _ = answer(tmp_path / "a", session, [[resolve("XYZQ")], [finish()]], "XYZQ")
    assert out.transition == "T5" and session.pending.attempts == 1


def test_t4_asked_again_updates_the_question_but_keeps_the_original(tmp_path):
    session = awaiting(tmp_path)
    out, _, _ = answer(tmp_path / "a", session, [[resolve("Acme")], [ask("ACU or ACMX?")]], "the big one")
    assert out.transition == "T4"
    assert session.pending.asked == "ACU or ACMX?" and session.pending.original_question == ACME_Q
    assert session.pending.attempts == 1
    assert "> ACU or ACMX?" in out.result.markdown
    assert report_question(out) == ACME_Q


def test_t8_three_unresolved_answers_park_the_question(tmp_path):
    session = awaiting(tmp_path)
    scripts = [(EXMP_RESEARCH, "the other"), ([[resolve("Acme")], [ask("ACU or ACMX?")]], "hmm"),
               ([[resolve("XYZQ")], [finish()]], "XYZQ")]
    outcomes = [answer(tmp_path / f"a{i}", session, s, r)[0] for i, (s, r) in enumerate(scripts)]
    assert [o.transition for o in outcomes] == ["T5", "T4", "T8"]
    assert session.pending is None and session.parked.original_question == ACME_Q
    assert MAX_CLARIFICATION_ATTEMPTS == 3


def test_t6_a_named_company_with_a_financial_term_is_a_new_question(tmp_path):
    session = awaiting(tmp_path)
    out, _, _ = answer(tmp_path / "a", session, [*EXMP_RESEARCH, GOOD_REPORT], "EXMP revenue?")
    assert out.transition == "T6"
    assert session.pending is None and session.parked.original_question == ACME_Q
    assert [c.name for c in session.context.companies] == ["Example Corp"]
    assert report_question(out) == "EXMP revenue?"


def test_the_same_data_without_the_company_named_is_not_a_new_question(tmp_path):
    session = awaiting(tmp_path)
    out, _, _ = answer(tmp_path / "a", session, EXMP_RESEARCH, "revenue of the other one")
    assert out.transition == "T5" and session.pending.original_question == ACME_Q


def test_t6b_a_new_ambiguity_parks_the_old_question(tmp_path):
    session = ChatSession()
    turn(tmp_path / "ask", session, ACME_ASK, ACME_Q)
    out, _, _ = answer(tmp_path / "a", session, [[resolve("Johnson")], [ask("Which Johnson?")]], "and Johnson?",
                       provider=JohnsonProvider())
    assert out.transition == "T6b"
    assert session.parked.original_question == ACME_Q
    assert session.pending.original_question == "and Johnson?"
    assert [c.ticker for c in session.pending.candidates] == ["JNJ", "JCI"]
    assert report_question(out) == "and Johnson?"


INVALID_WRITER_OUTPUT = [[resolve("ACU")], [financials(company_id=ACME), indicators(company_id=ACME)], [finish()],
                         "not json", "still not json"]        # the writer and its one repair both fail


@pytest.mark.parametrize(("script", "raised", "responses"), [
    ([[resolve("ACU")], SourceUnavailable("HTTP 503")], SourceUnavailable, 1),
    ([[resolve("ACU")], "INTERRUPT"], KeyboardInterrupt, 1),
    (INVALID_WRITER_OUTPUT, LLMOutputError, 5),
])
def test_t7_a_failed_answer_turn_changes_no_state(tmp_path, script, raised, responses):
    session = awaiting(tmp_path)
    session.park(PendingClarification(original_question="Earlier question?", asked="Which one?"))
    pending, parked = session.pending.model_copy(deep=True), session.parked.model_copy(deep=True)
    context, spent = session.context, session.spent_usd
    research, llm = agent(tmp_path / "a", script, provider=TwoCompanyProvider())
    interrupting(llm)
    with pytest.raises(raised):
        run_turn(session, research, "ACU")
    assert session.pending == pending and session.pending.attempts == 0
    assert session.parked == parked and session.context == context
    assert session.spent_usd == pytest.approx(spent + responses * 0.001)     # each response once
    assert (research.trace.dir / "trace.jsonl").exists()


def test_t7_a_budget_stop_during_an_answer_keeps_the_question(tmp_path):
    session = awaiting(tmp_path)
    pending = session.pending.model_copy(deep=True)
    research, _ = agent(tmp_path / "a", ACME_DATA, provider=TwoCompanyProvider(), max_cost=0.0015)
    with pytest.raises(BudgetExceeded):
        run_turn(session, research, "ACU")
    assert session.pending == pending


def test_precedence_in_an_answer_turn_is_judged_against_the_pending_questions_context(tmp_path):
    session = awaiting(tmp_path, context_first=True)                  # Example Corp was the context
    out, _, _ = answer(tmp_path / "a", session, BOTH_DATA, "ACU")
    assert [c.name for c in out.usage.used] == ["Example Corp"]
    assert [c.name for c in out.usage.new] == ["Acme United Corp"]
    assert out.precedence_review is True
