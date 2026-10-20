"""Phase 2.5, Step 2: the `fra chat` command (ADR-0009).

Input is injected (`cli.read_line`); each turn's research object comes from a scripted model,
except in the full-stack test, which goes through the real adapter with mocked transports.
"""

import json
import sqlite3
from dataclasses import replace
from types import SimpleNamespace

import httpx
import pytest

from fra import cli
from fra.agent.chat import ChatSession
from fra.errors import SourceUnavailable
from tests.conftest import TICKERS_JSON, build_example_companyfacts
from tests.integration.test_agent_loop import NORMAL, agent, ask, financials, finish, indicators, resolve
from tests.integration.test_chat_turns import ACME_DATA, BOTH_DATA, interrupting
from tests.integration.test_modes_and_rendering import settings, text_response, tool_response
from tests.integration.test_workflow import GOOD_REPORT
from tests.unit.test_assembly import TwoCompanyProvider

Q1 = "How did Example Corp's revenue and margin evolve?"


def reader(lines):
    items = iter(lines)

    def read(prompt):
        try:
            item = next(items)
        except StopIteration:
            raise EOFError from None
        if isinstance(item, BaseException):
            raise item
        return item

    return read


def chat(tmp_path, monkeypatch, capsys, lines, scripts=(), *, session=None, model="gemini-3.1-flash-lite"):
    """Run `fra chat` on the given input. `scripts` holds one script (or (script, cost)) per turn."""
    queue = [s if isinstance(s, tuple) else (s, 0.001) for s in scripts]
    built = []

    def fake_build(s, *, lang, use_cache, question, mode="workflow", **kw):
        script, cost = queue.pop(0)
        research, llm = agent(tmp_path / f"t{len(built)}", script, provider=TwoCompanyProvider(),
                              max_cost=s.max_cost_per_run_usd, cost=cost)
        interrupting(llm)
        built.append(SimpleNamespace(settings=s, question=question, mode=mode, lang=lang, research=research, llm=llm))
        return research

    monkeypatch.setattr(cli, "load_settings", lambda: replace(settings(tmp_path), llm_model=model))
    monkeypatch.setattr(cli, "build_workflow", fake_build)
    monkeypatch.setattr(cli, "read_line", reader(lines))
    if session is not None:
        monkeypatch.setattr(cli, "ChatSession", lambda: session)
    code = cli.main(["chat"])
    out = capsys.readouterr()
    return code, out.out, out.err, built


# --- the normal path ---------------------------------------------------------------------

def test_two_turns_then_end_of_input(tmp_path, monkeypatch, capsys):
    code, out, err, built = chat(tmp_path, monkeypatch, capsys, [Q1, "And its net margin?"], [NORMAL, NORMAL])

    assert code == 0
    assert [b.mode for b in built] == ["agent", "agent"]
    assert [b.question for b in built] == [Q1, "And its net margin?"]       # names the run folder
    assert out.count("# Example Corp: revenue and profitability") == 2
    assert err.index("[context from the previous question: Example Corp (EXMP) · /reset clears it]") \
        > err.index("turn 1 of 20")
    assert "[session: turn 2 of 20 · estimated cost recorded $0.0080 of the $0.10 session budget]" in err
    assert "session ended: 2 turns" in err
    assert "charged" not in err.lower() and "billed" not in err.lower()


def test_each_turn_gets_the_smaller_of_the_run_limit_and_what_is_left(tmp_path, monkeypatch, capsys):
    _, _, _, built = chat(tmp_path, monkeypatch, capsys, [Q1], [NORMAL], session=ChatSession(spent_usd=0.07))
    assert built[0].settings.max_cost_per_run_usd == pytest.approx(0.03)


def test_a_refused_turn_builds_nothing_and_ends_the_session(tmp_path, monkeypatch, capsys):
    code, _, err, built = chat(tmp_path, monkeypatch, capsys, [Q1, "And its net margin?", "never read"], [NORMAL],
                               session=ChatSession(max_turns=1))
    assert code == 0 and len(built) == 1
    assert "Turn limit reached (1 of 1)" in err
    assert "session ended: 1 turn" in err


def test_a_session_without_enough_budget_starts_no_turn(tmp_path, monkeypatch, capsys):
    _, _, err, built = chat(tmp_path, monkeypatch, capsys, [Q1], [], session=ChatSession(spent_usd=0.0955))
    assert built == []
    assert "estimated cost recorded $0.0955" in err and "session budget" in err
    assert not (tmp_path / "runs").exists()


def test_a_model_without_a_price_cannot_start_a_chat(tmp_path, monkeypatch, capsys):
    code, _, err, built = chat(tmp_path, monkeypatch, capsys, [Q1], [], model="unpriced-model")
    assert code == 1 and built == []
    assert "no list price" in err


# --- commands -----------------------------------------------------------------------------

def test_commands_are_not_turns(tmp_path, monkeypatch, capsys):
    lines = ["/context", Q1, "/context", "/reset", "/context", "/nonsense", "", "/exit", "never read"]
    _, _, err, built = chat(tmp_path, monkeypatch, capsys, lines, [NORMAL])
    assert len(built) == 1
    assert err.count("No context.") == 2
    assert "Context: Example Corp (EXMP)" in err
    assert "Context cleared. Session limits are unchanged: turn 1 of 20, estimated cost recorded $0.0040" in err
    assert "Unknown command" in err
    assert "session ended: 1 turn" in err


def test_reset_does_not_restore_the_budget(tmp_path, monkeypatch, capsys):
    session = ChatSession(spent_usd=0.0955)
    _, _, err, built = chat(tmp_path, monkeypatch, capsys, ["/reset", Q1], [], session=session)
    assert built == [] and session.spent_usd == 0.0955


def test_ctrl_c_at_the_prompt_ends_the_session(tmp_path, monkeypatch, capsys):
    code, _, err, built = chat(tmp_path, monkeypatch, capsys, [KeyboardInterrupt(), Q1], [])
    assert code == 0 and built == [] and "session ended: 0 turns" in err


# --- endings and failures -------------------------------------------------------------------

def test_a_clarification_waits_for_the_next_message_as_its_answer(tmp_path, monkeypatch, capsys):
    # Step 2 printed "not supported yet" here; Step 3 replaces that temporary note.
    _, out, err, _ = chat(tmp_path, monkeypatch, capsys, ["How did Acme do?"],
                          [[[resolve("Acme")], [ask("Which Acme do you mean?")]]])
    assert "> Which Acme do you mean?" in out
    assert "Answer the question above in your next message, or /cancel to set it aside." in err
    assert "not supported yet" not in err


@pytest.mark.parametrize(("failure", "message"), [(SourceUnavailable("HTTP 503"), "Turn failed (SourceUnavailable)"),
                                                  ("INTERRUPT", "Turn interrupted")])
def test_a_failed_turn_returns_to_the_prompt(tmp_path, monkeypatch, capsys, failure, message):
    _, out, err, built = chat(tmp_path, monkeypatch, capsys, [Q1, Q1], [[[resolve()], failure], NORMAL])
    assert message in err and f"Partial trace: {built[0].research.trace.dir}" in err
    assert "[session: turn 2 of 20 · estimated cost recorded $0.0050" in err      # 0.001 + 0.004
    assert out.count("# Example Corp: revenue and profitability") == 1


def test_a_turn_stopped_by_the_session_remainder_says_so(tmp_path, monkeypatch, capsys):
    _, _, err, _ = chat(tmp_path, monkeypatch, capsys, [Q1], [(NORMAL, 0.004)], session=ChatSession(spent_usd=0.0935))
    assert "Turn stopped: its estimated cost reached the turn limit of $0.0065" in err
    assert "what remained of the $0.10 session budget" in err


def test_a_turn_stopped_by_the_run_limit_says_so(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "load_settings", lambda: settings(tmp_path, max_cost_per_run_usd=0.006))
    queue = [NORMAL]

    def fake_build(s, **kw):
        return agent(tmp_path, queue.pop(0), provider=TwoCompanyProvider(), max_cost=s.max_cost_per_run_usd,
                     cost=0.004)[0]

    monkeypatch.setattr(cli, "build_workflow", fake_build)
    monkeypatch.setattr(cli, "read_line", reader([Q1]))
    cli.main(["chat"])
    err = capsys.readouterr().err
    assert "the per-run limit (MAX_COST_PER_RUN_USD, $0.0060)" in err


def test_a_possible_precedence_failure_is_flagged(tmp_path, monkeypatch, capsys):
    _, _, err, _ = chat(tmp_path, monkeypatch, capsys, [Q1, "And Acme United?"], [NORMAL, BOTH_DATA])
    assert "[check: this answer used Example Corp (EXMP) from the earlier context together with Acme United Corp (ACU)" in err


def test_a_comparison_is_not_flagged(tmp_path, monkeypatch, capsys):
    _, _, err, _ = chat(tmp_path, monkeypatch, capsys, [Q1, "Compare it with Acme United"], [NORMAL, BOTH_DATA])
    assert "[check:" not in err


def test_a_new_company_alone_replaces_the_context(tmp_path, monkeypatch, capsys):
    _, _, err, _ = chat(tmp_path, monkeypatch, capsys, [Q1, "What about Acme United?", "/context"],
                        [NORMAL, ACME_DATA])
    assert "Context: Acme United Corp (ACU)" in err and "[check:" not in err


# --- input encoding (S2-b) ----------------------------------------------------------------

def test_utf8_input_is_set_when_the_stream_allows_it():
    seen = {}
    cli._utf8_input(SimpleNamespace(reconfigure=lambda **kw: seen.update(kw)))
    assert seen == {"encoding": "utf-8"}


@pytest.mark.parametrize("stream", [object(), SimpleNamespace(reconfigure=lambda **kw: (_ for _ in ()).throw(OSError)),
                                    SimpleNamespace(reconfigure=lambda **kw: (_ for _ in ()).throw(ValueError)), None])
def test_utf8_input_is_skipped_quietly_when_the_stream_does_not_allow_it(stream):
    cli._utf8_input(stream)


def test_only_chat_touches_the_input_encoding(tmp_path, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(cli, "_utf8_input", lambda stream: calls.append(stream))
    monkeypatch.setattr(cli, "load_settings", lambda: settings(tmp_path))
    monkeypatch.setattr(cli, "build_workflow", lambda *a, **k: (_ for _ in ()).throw(SystemExit(0)))
    with pytest.raises(SystemExit):
        cli.main(["ask", "q"])
    assert calls == []
    chat(tmp_path, monkeypatch, capsys, [], [])
    assert len(calls) == 1


def test_fra_chat_has_no_mode_option(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["chat", "--mode", "workflow"])
    assert exc.value.code == 2


# --- the whole stack: real adapter, mocked transports --------------------------------------

def test_full_stack_two_turns_send_no_earlier_messages_and_close_their_clients(tmp_path, monkeypatch, capsys):
    def sec(request):
        if request.url.path == "/files/company_tickers.json":
            return httpx.Response(200, json=TICKERS_JSON)
        if request.url.path == "/api/xbrl/companyfacts/CIK0001234567.json":
            return httpx.Response(200, json=build_example_companyfacts())
        return httpx.Response(404)

    one_turn = [tool_response(resolve()), tool_response(financials(), indicators()), tool_response(finish()),
                text_response(json.dumps(GOOD_REPORT))]
    answers = one_turn * 2
    bodies = []

    def llm(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json=answers.pop(0))

    real_build = cli.build_workflow
    built = []

    def build(*args, **kwargs):
        research = real_build(*args, **kwargs, http_transport=httpx.MockTransport(sec),
                              llm_transport=httpx.MockTransport(llm))
        built.append(research)
        return research

    monkeypatch.setattr(cli, "load_settings", lambda: settings(tmp_path))
    monkeypatch.setattr(cli, "build_workflow", build)
    monkeypatch.setattr(cli, "read_line", reader([Q1, "And its net margin?"]))
    assert cli.main(["chat"]) == 0 and not answers

    second_turn_first_call = bodies[4]
    assert [m["role"] for m in second_turn_first_call["messages"]] == ["system", "user"]
    assert second_turn_first_call["messages"][1]["content"].startswith("[Conversation context")
    assert "thought_signature" not in json.dumps(second_turn_first_call)
    writer_body = json.dumps(bodies[7], ensure_ascii=False)
    assert "Conversation context" not in writer_body and "And its net margin?" in writer_body

    for research in built:
        assert research.llm._client.is_closed and research.provider.http._client.is_closed
        with pytest.raises(sqlite3.ProgrammingError):
            research.provider.http.cache._conn.execute("SELECT 1")


# --- Step 3: clarifications in the chat -----------------------------------------------------

ACME_Q = "How did Acme do?"
ACME_ASK = [[resolve("Acme")], [ask("Which Acme do you mean?")]]
EXMP_RESEARCH = [[resolve("EXMP")], [financials(), indicators()], [finish()]]


def test_an_answer_resolves_the_pending_question(tmp_path, monkeypatch, capsys):
    _, out, err, built = chat(tmp_path, monkeypatch, capsys, [ACME_Q, "ACU", "/context"], [ACME_ASK, ACME_DATA])
    assert "[pending: Which Acme do you mean? · your next message answers it; /cancel sets it aside]" in err
    assert "[the pending question is answered]" in err
    assert f"**Question:** {ACME_Q}" in out                       # the page shows the original question
    assert "Context: Acme United Corp (ACU)" in err and "Pending:" not in err.split("/context")[-1]
    assert built[1].question == "ACU"                             # the run folder is named after the reply


def test_a_reply_that_identifies_no_candidate_is_asked_again_without_a_page(tmp_path, monkeypatch, capsys):
    _, out, err, built = chat(tmp_path, monkeypatch, capsys, [ACME_Q, "the one that isn't ACU"],
                              [ACME_ASK, EXMP_RESEARCH])
    assert out.count("**Question:**") == 1                        # only the clarification page was printed
    assert "Your reply did not identify one of: Acme United Corp (ACU); Acme Widgets Holdings Inc (ACMX)." in err
    assert "still pending (1 of 3 attempts)" in err
    assert f"[saved to {built[1].research.trace.dir}]" in err
    assert "Unresolved questions (not saved; ask them again in a new session):\n- How did Acme do?" in err


def test_cancel_and_resume(tmp_path, monkeypatch, capsys):
    lines = [ACME_Q, "/resume", "/cancel", "/cancel", "/context", "/resume"]
    _, _, err, built = chat(tmp_path, monkeypatch, capsys, lines, [ACME_ASK])
    assert len(built) == 1
    assert "A clarification is pending: answer it, or /cancel it first." in err
    assert f"Set aside: {ACME_Q} · /resume returns to it." in err
    assert "Nothing is pending." in err
    assert f"Parked: {ACME_Q} · /resume returns to it" in err
    assert f"Resumed: {ACME_Q}\nThe question was: Which Acme do you mean?\n" in err
    assert "Candidates: Acme United Corp (ACU); Acme Widgets Holdings Inc (ACMX)" in err


def test_a_new_question_after_cancel_is_an_ordinary_turn(tmp_path, monkeypatch, capsys):
    _, out, err, _ = chat(tmp_path, monkeypatch, capsys, [ACME_Q, "/cancel", Q1], [ACME_ASK, NORMAL])
    assert "# Example Corp: revenue and profitability" in out
    assert "Unresolved questions" in err and f"- {ACME_Q}" in err        # still parked at the end


def test_reset_clears_pending_and_parked(tmp_path, monkeypatch, capsys):
    _, _, err, _ = chat(tmp_path, monkeypatch, capsys, [ACME_Q, "/reset", "/context"], [ACME_ASK])
    assert "Pending and parked questions were cleared too." in err
    assert "Unresolved questions" not in err


def test_an_independent_request_is_answered_and_the_question_set_aside(tmp_path, monkeypatch, capsys):
    _, out, err, _ = chat(tmp_path, monkeypatch, capsys, [ACME_Q, "EXMP revenue?"],
                          [ACME_ASK, [*EXMP_RESEARCH, GOOD_REPORT]])
    assert "**Question:** EXMP revenue?" in out
    assert f"Your reply was answered as a new question. The earlier question was set aside: {ACME_Q}" in err


def test_three_unresolved_replies_set_the_question_aside(tmp_path, monkeypatch, capsys):
    lines = [ACME_Q, "the other", "hmm", "XYZQ"]
    scripts = [ACME_ASK, EXMP_RESEARCH, [[resolve("Acme")], [ask("ACU or ACMX?")]], [[resolve("XYZQ")], [finish()]]]
    _, _, err, _ = chat(tmp_path, monkeypatch, capsys, lines, scripts)
    assert f"No reply resolved the question after 3 attempts. It was set aside: {ACME_Q} · /resume tries again." in err


def test_a_failed_answer_keeps_the_question_pending(tmp_path, monkeypatch, capsys):
    _, _, err, _ = chat(tmp_path, monkeypatch, capsys, [ACME_Q, "ACU", "/context"],
                        [ACME_ASK, [[resolve("ACU")], SourceUnavailable("HTTP 503")]])
    assert "Turn failed (SourceUnavailable)" in err
    assert f"Pending: {ACME_Q} · asked: Which Acme do you mean? · attempts: 0 of 3" in err


def test_a_session_limit_while_pending_prints_the_question(tmp_path, monkeypatch, capsys):
    _, _, err, built = chat(tmp_path, monkeypatch, capsys, [ACME_Q, "ACU"], [ACME_ASK],
                            session=ChatSession(max_turns=1))
    assert len(built) == 1 and "Turn limit reached (1 of 1)" in err
    assert f"- {ACME_Q}" in err
