"""Step 5: choosing the mode, and showing how an agent run ended (Phase 2).

- `fra ask` stays workflow unless `--mode agent` is given; `build_workflow` picks the class.
- An agent run's ending reaches the page as a `LoopSummary`: a clarification page, an
  "incomplete research" banner, the mode line. Workflow pages are pinned separately, byte for
  byte, by tests/regression/test_render_snapshots.py.
- The "no company" sentence is replaced only where it was false: a company was found but no
  data reached the report (owner decision D2).
"""

import json
from pathlib import Path

import httpx
import pytest

from fra import cli
from fra.agent.loop import AgentResearch
from fra.agent.workflow import ResearchWorkflow
from fra.config import Settings
from fra.trace import format_trace
from tests.conftest import TICKERS_JSON, build_example_companyfacts
from tests.integration.test_agent_loop import (
    JUDGEMENT,
    NORMAL,
    PLAIN_REPORT,
    ask,
    events,
    financials,
    finish,
    indicators,
    resolve,
    run_agent,
)
from tests.integration.test_workflow import GOOD_REPORT, plan, run
from tests.regression.test_render_snapshots import FOUND_WITHOUT_DATA, RENDER, normalise
from tests.unit.test_assembly import ACME, TwoCompanyProvider

NO_COMPANY = "No company could be identified from the question, so no data was retrieved."
REPORT_JSON_KEYS = ["question", "lang", "plan", "data", "written", "validation", "meta"]   # as in Phase 1


def settings(tmp_path, **overrides):
    return Settings(sec_user_agent="Test test@example.com", llm_base_url="https://llm.example.com/v1",
                    llm_model="gemini-3.1-flash-lite", llm_api_key="k", cache_path=tmp_path / "c.sqlite3",
                    runs_dir=tmp_path / "runs", **overrides)


def report_json(result):
    return json.loads((result.run_dir / "report.json").read_text(encoding="utf-8"))


# --- mode selection -----------------------------------------------------------------------

def test_build_workflow_defaults_to_the_workflow(tmp_path):
    built = cli.build_workflow(settings(tmp_path), lang="en", use_cache=True, question="q")
    assert type(built) is ResearchWorkflow and built.mode == "workflow"


def test_build_workflow_builds_the_agent_on_request(tmp_path):
    built = cli.build_workflow(settings(tmp_path), lang="en", use_cache=True, question="q", mode="agent")
    assert isinstance(built, AgentResearch) and built.mode == "agent"


def test_build_workflow_rejects_an_unknown_mode(tmp_path):
    with pytest.raises(ValueError, match="mode"):
        cli.build_workflow(settings(tmp_path), lang="en", use_cache=True, question="q", mode="auto")


def test_the_cli_rejects_an_unknown_mode(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["ask", "question", "--mode", "auto"])
    assert exc.value.code == 2 and "invalid choice" in capsys.readouterr().err


@pytest.mark.parametrize("argv, mode", [(["ask", "q"], "workflow"), (["ask", "q", "--mode", "workflow"], "workflow"),
                                        (["ask", "q", "--mode", "agent", "--lang", "pt"], "agent")])
def test_fra_ask_passes_the_mode_and_keeps_workflow_as_default(tmp_path, monkeypatch, argv, mode):
    seen = {}

    def fake_build(s, *, lang, use_cache, question, mode="workflow"):
        seen.update(mode=mode, lang=lang)
        raise SystemExit(0)

    monkeypatch.setattr(cli, "load_settings", lambda: settings(tmp_path))
    monkeypatch.setattr(cli, "build_workflow", fake_build)
    with pytest.raises(SystemExit):
        cli.main(argv)
    assert seen["mode"] == mode


def cli_output(tmp_path, monkeypatch, capsys, research, question="q"):
    monkeypatch.setattr(cli, "load_settings", lambda: settings(tmp_path))
    monkeypatch.setattr(cli, "build_workflow", lambda *a, **k: research)
    code = cli.main(["ask", question])
    out = capsys.readouterr()
    return code, out.out, out.err


def test_workflow_cli_summary_is_unchanged(tmp_path, monkeypatch, capsys):
    from fra.trace import RunTrace
    from tests.integration.test_workflow import FakeProvider, ScriptedLLM

    research = ResearchWorkflow(provider=FakeProvider(), llm=ScriptedLLM([plan(), GOOD_REPORT]),
                                trace=RunTrace(tmp_path, label="w"))
    code, out, err = cli_output(tmp_path, monkeypatch, capsys, research)
    assert code == 0 and out.startswith("# Example Corp")
    assert "[2 LLM calls · 2,000 in / 200 out tokens · est. $0.0020 at paid prices · validation passed]" in err
    assert "mode" not in err


def test_agent_cli_summary_names_the_mode_and_the_ending(tmp_path, monkeypatch, capsys):
    from tests.integration.test_agent_loop import agent

    research, _ = agent(tmp_path, NORMAL)
    code, out, err = cli_output(tmp_path, monkeypatch, capsys, research, question="How did EXMP do?")
    assert code == 0
    assert "[4 LLM calls · 4,000 in / 400 out tokens · est. $0.0040 at paid prices · validation passed]" in err
    assert "[mode agent · research ended: finished after 3 loop calls]" in err


# --- the whole stack, agent mode, through the real adapter --------------------------------

def tool_response(*calls):
    return {"choices": [{"finish_reason": "tool_calls", "message": {"role": "assistant", "tool_calls": [
        {"id": f"call_{name}_{i}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)},
         **({"extra_content": {"google": {"thought_signature": "c2ln"}}} if i == 0 else {})}
        for i, (name, args) in enumerate(calls)]}}],
        "usage": {"prompt_tokens": 2000, "completion_tokens": 50, "total_tokens": 2050}}


def text_response(content):
    return {"choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": content}}],
            "usage": {"prompt_tokens": 2000, "completion_tokens": 300, "total_tokens": 2300}}


def test_full_stack_agent_mode_offline(tmp_path):
    def sec(request):
        if request.url.path == "/files/company_tickers.json":
            return httpx.Response(200, json=TICKERS_JSON)
        if request.url.path == "/api/xbrl/companyfacts/CIK0001234567.json":
            return httpx.Response(200, json=build_example_companyfacts())
        return httpx.Response(404)

    answers = [tool_response(resolve()), tool_response(financials(), indicators()), tool_response(finish()),
               text_response(json.dumps(GOOD_REPORT))]
    bodies = []

    def llm(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json=answers.pop(0))

    research = cli.build_workflow(settings(tmp_path), lang="en", use_cache=True, question="q", mode="agent",
                                  http_transport=httpx.MockTransport(sec), llm_transport=httpx.MockTransport(llm))
    result = research.run("How did Example Corp's revenue and margin evolve?")
    assert result.validation.ok and not answers
    assert [("tools" in b, "response_format" in b) for b in bodies] == [(True, False)] * 3 + [(False, True)]
    replayed = [m for m in bodies[2]["messages"] if m["role"] == "assistant"][-1]["tool_calls"][0]
    assert replayed["extra_content"] == {"google": {"thought_signature": "c2ln"}}      # survived the real adapter
    assert result.loop.ending == "finished" and result.loop.model_calls == 3
    assert events(result, "run_start")[0]["mode"] == "agent"
    saved = report_json(result)
    assert list(saved) == [*REPORT_JSON_KEYS, "agent"]
    assert saved["agent"] == {"mode": "agent", "ending": "finished", "model_calls": 3, "clarification": None}


def test_workflow_artifacts_keep_their_shape(tmp_path):
    result, _ = run(tmp_path, [plan(), GOOD_REPORT])
    assert list(report_json(result)) == REPORT_JSON_KEYS
    assert result.loop is None
    assert events(result, "run_start")[0]["mode"] == "workflow"


# --- clarification pages ------------------------------------------------------------------

ASKED = "Which company do you mean: Acme United Corp or Acme Widgets Holdings Inc?"


def test_clarification_page_shows_the_question_and_the_candidates_from_the_resolution(tmp_path):
    result, llm, _ = run_agent(tmp_path, [[resolve("Acme")], [ask(ASKED)]], question="How did Acme's revenue evolve?")
    md = result.markdown
    assert md.startswith("# Clarification needed\n")
    assert f"> {ASKED}" in md
    assert "### Possible matches" in md
    assert "- Acme United Corp (ACU · CIK 0000000111)" in md                   # from the provider, not the model
    assert "- Acme Widgets Holdings Inc (ACMX · CIK 0000000222)" in md
    assert NO_COMPANY not in md and "## Data\n" not in md and "## Sources" not in md
    assert "## Automatic checks" not in md and "## Summary" not in md
    assert "matches several companies" in md                                   # the limitation is still listed
    assert "- Mode: agent · research ended: clarification (2 model calls)" in md
    assert len(llm.calls) == 2


def test_clarification_without_candidates_lists_none(tmp_path):
    result, _, _ = run_agent(tmp_path, [[ask("Which company are you asking about?")]],
                             question="Which year had the largest decline in revenue?")
    assert "> Which company are you asking about?" in result.markdown
    assert "- Mode: agent · research ended: clarification (1 model call)" in result.markdown
    assert "Possible matches" not in result.markdown and NO_COMPANY not in result.markdown


def test_clarification_shows_the_advice_notice_when_flagged(tmp_path):
    result, _, _ = run_agent(tmp_path, [[ask("Which company?", is_advice_request=True)]], question="Should I buy it?")
    assert result.markdown.index("does not give investment advice") < result.markdown.index("> Which company?")


def test_clarification_after_data_shows_no_data_and_calls_no_writer(tmp_path):
    """D1: the clarification wins. The data gathered stays in the artifacts, not on the page."""
    script = [[resolve(), resolve("Acme")], [financials(), indicators()], [ask(ASKED)]]
    result, llm, _ = run_agent(tmp_path, script, question="Compare Example Corp and Acme on revenue.")
    assert len(llm.calls) == 3 and result.written is None and result.validation is None
    md = result.markdown
    assert "| Revenue |" not in md and "$1.80 billion" not in md and "## Sources" not in md
    assert f"> {ASKED}" in md and "- Acme United Corp (ACU · CIK 0000000111)" in md
    assert [c.company.name for c in result.data.companies] == ["Example Corp"]           # kept internally
    saved = json.loads((result.run_dir / "data.json").read_text(encoding="utf-8"))
    assert [c["company"]["name"] for c in saved["companies"]] == ["Example Corp"]
    assert report_json(result)["agent"]["ending"] == "clarification"
    assert report_json(result)["written"] is None


def test_clarification_page_in_portuguese(tmp_path):
    result, _, _ = run_agent(tmp_path, [[resolve("Acme")], [ask("Qual empresa você quer dizer?")]], lang="pt",
                             question="Como evoluiu a receita da Acme?")
    md = result.markdown
    assert md.startswith("# Esclarecimento necessário\n") and "### Possíveis correspondências" in md
    assert "- Modo: agente · pesquisa encerrada: clarification (2 chamadas ao modelo)" in md


# --- no data: the corrected sentence ------------------------------------------------------

def test_workflow_found_without_data_changes_in_exactly_one_sentence(tmp_path):
    before = (RENDER / "found_without_data.md").read_text(encoding="utf-8")
    result, _ = run(tmp_path, *[FOUND_WITHOUT_DATA[0]], lang=FOUND_WITHOUT_DATA[1], question=FOUND_WITHOUT_DATA[2])
    after = normalise(result.markdown)
    fixed = ("A company was identified (Acme United Corp), but no financial data was retrieved for it, "
             "so no report was written. See the data limitations.")
    assert after == before.replace(NO_COMPANY, fixed)
    assert NO_COMPANY in before and before != after


def test_agent_company_found_but_nothing_retrieved(tmp_path):
    result, _, _ = run_agent(tmp_path, [[resolve()], "Done.", JUDGEMENT])
    md = result.markdown
    assert "A company was identified (Example Corp), but no financial data was retrieved" in md
    assert NO_COMPANY not in md
    assert "**Incomplete research:**" in md                                        # and it ended early


def test_nothing_found_keeps_the_original_sentence_in_both_modes(tmp_path):
    workflow, _ = run(tmp_path / "w", [plan(companies=["XYZQ"])])
    agent_, _, _ = run_agent(tmp_path / "a", [[resolve("XYZQ")], [finish(interpretation="Revenue of XYZQ.")]],
                             question="What was the revenue of XYZQ?")
    for md in (workflow.markdown, agent_.markdown):
        assert NO_COMPANY in md and "A company was identified" not in md


# --- incomplete research and the mode line ------------------------------------------------

def test_incomplete_research_has_a_banner_before_the_report(tmp_path):
    script = [[resolve(), resolve("ACU")], [financials(), indicators()], [financials()], [financials()], JUDGEMENT,
              GOOD_REPORT]
    result, _, _ = run_agent(tmp_path, script, question="Compare Example Corp and Acme United.",
                             provider=TwoCompanyProvider())
    md = result.markdown
    banner = ("> **Incomplete research:** the research step ended early (several turns in a row produced no usable "
              "tool call). The report covers only the data below.")
    assert banner in md
    assert md.index(banner) < md.index("**Question:**") < md.index("## Summary")
    assert "Acme United Corp: identified, but no data was retrieved" in md
    assert "- Mode: agent · research ended: stalled (4 model calls)" in md
    assert ACME not in [c.company.source_company_id for c in result.data.companies]


@pytest.mark.parametrize("ending, script, reason", [
    ("text", [[resolve()], [financials(), indicators()], "Done.", JUDGEMENT, PLAIN_REPORT],
     "the model stopped calling tools without declaring the research finished"),
    ("max_calls", [[resolve()], *[[financials(metrics=["revenue"], num_years=n)] for n in range(1, 8)], JUDGEMENT,
                   PLAIN_REPORT], "the limit of 8 model calls was reached"),
])
def test_each_early_ending_names_its_reason(tmp_path, ending, script, reason):
    result, _, _ = run_agent(tmp_path, script)
    assert result.loop.ending == ending
    assert f"ended early ({reason})" in result.markdown


def test_a_finished_agent_run_has_a_mode_line_and_no_banner(tmp_path):
    result, _, _ = run_agent(tmp_path, NORMAL)
    md = result.markdown
    assert "Incomplete research" not in md
    assert "- Mode: agent · research ended: finished (3 model calls)" in md
    assert md.index("- Model:") < md.index("- Mode: agent")


# --- trace formatting -----------------------------------------------------------------------

def test_agent_events_print_as_readable_lines(tmp_path):
    result, _, _ = run_agent(tmp_path, [[resolve()], [financials(), ("get_financials", "{")], [indicators()],
                                        [finish()], GOOD_REPORT])
    text = format_trace(result.run_dir)
    assert "tool_call    turn 1  resolve_company       ok" in text
    assert "tool_call    turn 2  get_financials        error invalid_json" in text
    assert '{"company_id": "0001234567"' in text or '"company_id":' in text                  # arguments shown
    assert "loop_end     finished after 4 model calls" in text
    assert "adapted      companies: Example Corp · sources: 2 · limitations: 0" in text
    assert '"event"' not in text


def test_clarification_and_classification_failure_print_readably(tmp_path):
    result, _, _ = run_agent(tmp_path, [[ask("Which company?")]], question="Which year?")
    assert 'loop_end     clarification after 1 model call: "Which company?"' in format_trace(result.run_dir)

    trace_dir = Path(tmp_path / "failed")
    trace_dir.mkdir()
    (trace_dir / "trace.jsonl").write_text(json.dumps(
        {"t_ms": 5, "event": "classification_failed", "ending": "text", "error": "invalid output"}) + "\n",
        encoding="utf-8")
    assert "classification_failed ending text: invalid output" in format_trace(trace_dir)


def test_run_start_without_a_mode_still_prints(tmp_path):
    (tmp_path / "trace.jsonl").write_text(json.dumps(
        {"t_ms": 1, "event": "run_start", "question": "q", "lang": "en", "model": "m", "provider": "p"}) + "\n",
        encoding="utf-8")
    assert '"question": "q"' in format_trace(tmp_path)
