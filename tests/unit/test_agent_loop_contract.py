"""Contract test: the agent loop against a real exchange recorded from the provider.

tests/fixtures/llm/agent_loop_probe.json is written by `uv run python evals/probe_agent_loop.py`
(the loop on two questions and one classification call, all live). The provider accepted
every request in it, and the model ended each loop the intended way.

Replaying it offline proves that today's prompt, tool schemas, loop and adapter still build,
byte for byte, the requests that were accepted: the same system prompt, the same five tools,
the same history with each tool call's provider data in place. If this fails after a
deliberate change to any of those, the live behaviour is no longer known: run the probe
again and review the diff.

Tool results are taken from the recording (they came from live SEC data); producing them is
covered by test_tools.py and test_agent_loop.py.
"""

import json
from pathlib import Path

import httpx

from fra.agent.loop import AgentResearch, run_loop
from fra.agent.tools import ToolResult, ToolSession, tool_specs
from fra.data.provider import Company
from fra.llm.openai_compat import OpenAICompatClient
from fra.trace import RunTrace

FIXTURE = Path(__file__).parents[1] / "fixtures" / "llm" / "agent_loop_probe.json"


def load():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


class RecordedRegistry:
    """Answers each tool call with the result the live run produced for that call id."""

    def __init__(self, exchanges):
        self.session = ToolSession(provider=None)
        self._results = {m["tool_call_id"]: m["content"] for e in exchanges for m in e["request"]["messages"]
                         if m["role"] == "tool"}

    def specs(self):
        return tool_specs()

    def execute(self, call):
        content = self._results[call.id]
        payload = json.loads(content)
        if call.name == "resolve_company" and payload["status"] == "found":
            found = payload["company"]
            self.session.state.companies[found["company_id"]] = Company(
                source="recorded", source_company_id=found["company_id"], name=found["name"],
                tickers=found["tickers"])
        return ToolResult(call_id=call.id, name=call.name, content=content,
                          status="error" if payload["status"] == "error" else "ok")


def client_for(recorded, exchanges, sent):
    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json=exchanges[len(sent) - 1]["response"])

    return OpenAICompatClient(base_url="https://llm.example.com/v1", api_key="k", model=recorded["model"],
                              reasoning_effort=recorded["reasoning_effort"], transport=httpx.MockTransport(handler))


def replay(recorded, run, tmp_path):
    sent = []
    outcome = run_loop(run["question"], llm=client_for(recorded, run["exchanges"], sent),
                       registry=RecordedRegistry(run["exchanges"]), trace=RunTrace(tmp_path, label=run["label"]))
    return sent, outcome


def test_recorded_probe_passed_every_check():
    recorded = load()
    assert all(recorded["checks"].values()), recorded["checks"]
    assert recorded["reasoning_effort"] is None                 # the benchmark configuration (PROGRESS, 2026-10-12)
    assert all(r["error"] is None for r in (*recorded["runs"], recorded["classify"]))
    assert not [e for e in recorded["notes"]["retries and fallbacks"] if e["event"] == "llm_fallback"]


def test_the_loop_rebuilds_the_requests_the_provider_accepted(tmp_path):
    recorded = load()
    for run in recorded["runs"]:
        sent, outcome = replay(recorded, run, tmp_path)
        assert sent == [e["request"] for e in run["exchanges"]], run["label"]
        assert outcome.ending == run["ending"] and outcome.model_calls == run["model_calls"]
        assert outcome.clarification == run["clarification"]
        if run["ending"] == "finished":
            assert outcome.judgement.model_dump() == run["judgement"]


def test_recorded_tool_calls_keep_their_provider_data_in_the_next_request(tmp_path):
    recorded = load()
    run = recorded["runs"][0]
    sent, _ = replay(recorded, run, tmp_path)
    signed = 0
    for exchange, following in zip(run["exchanges"], sent[1:]):
        raw_calls = exchange["response"]["choices"][0]["message"]["tool_calls"]
        replayed = [m for m in following["messages"] if m["role"] == "assistant"][-1]
        assert replayed["tool_calls"] == raw_calls and replayed["content"] is None
        signed += sum("extra_content" in c for c in raw_calls)
    assert signed >= 2                                          # a signature per turn, each kept in place


def test_the_recorded_normal_run_used_one_turn_for_both_data_tools():
    run = load()["runs"][0]
    turns = [[c["function"]["name"] for c in e["response"]["choices"][0]["message"]["tool_calls"]]
             for e in run["exchanges"]]
    assert turns == [["resolve_company"], ["get_financials", "calculate_indicators"], ["finish_research"]]
    assert all(e["usage"]["output_tokens"] < 200 for e in run["exchanges"])    # no hidden thinking was billed


def test_the_classification_request_is_the_one_the_provider_accepted(tmp_path):
    recorded = load()
    classify, sent = recorded["classify"], []
    research = AgentResearch(provider=None, llm=client_for(recorded, classify["exchanges"], sent),
                             trace=RunTrace(tmp_path, label="classify"))
    judgement = research.classify(classify["question"], "text")
    assert sent == [e["request"] for e in classify["exchanges"]]
    assert judgement.model_dump() == classify["judgement"] and judgement.is_advice_request is True
    assert "tools" not in sent[0] and sent[0]["response_format"]["type"] == "json_schema"
    assert [m["role"] for m in sent[0]["messages"]] == ["system", "user"]
