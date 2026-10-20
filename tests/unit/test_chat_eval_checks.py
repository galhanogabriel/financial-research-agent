"""Phase 2.5, Step 4a: the request-provenance recorder and the classification of failed turns."""

import pytest

from fra.agent.chat import TurnRefused
from fra.campaign import EvalLimitExceeded
from fra.chat_eval import _Recorder, error_category
from fra.errors import (
    AuthError,
    BudgetExceeded,
    ConfigError,
    InvalidRequest,
    LLMOutputError,
    QuotaExhausted,
    RateLimited,
    RequestTimeout,
    SourceUnavailable,
)
from fra.llm.types import LLMResponse, Message, ToolCall, Usage


class Echo:
    model = "m"

    def __init__(self, responses):
        self.responses = list(responses)

    def complete(self, messages, **kwargs):
        return self.responses.pop(0)


def text(t="x"):
    return LLMResponse(text=t, model="m", finish_reason="stop", usage=Usage(), latency_ms=1, cost_usd=0.0)


def tools(*ids):
    return LLMResponse(text="", tool_calls=[ToolCall(id=i, name="resolve_company", arguments="{}") for i in ids],
                       model="m", finish_reason="tool_calls", usage=Usage(), latency_ms=1, cost_usd=0.0)


SYSTEM, USER = Message(role="system", content="s"), Message(role="user", content="q")


def test_a_turn_that_only_resends_its_own_messages_is_clean():
    rec = _Recorder(Echo([tools("a"), text("draft"), text("fixed")]))
    rec.complete([SYSTEM, USER], tools=[1])
    rec.complete([SYSTEM, USER, Message(role="assistant", content="", tool_calls=[ToolCall(id="a", name="n",
                  arguments="{}")]), Message(role="tool", content="r", tool_call_id="a")], tools=[1])
    rec.complete([SYSTEM, USER, Message(role="assistant", content="draft"), Message(role="user", content="fix")])
    assert rec.provenance_ok


@pytest.mark.parametrize("messages", [
    [SYSTEM, USER, Message(role="assistant", content="an earlier report")],              # a draft never received
    [SYSTEM, USER, Message(role="tool", content="r", tool_call_id="old")],               # an unknown tool result
    [SYSTEM, USER, Message(role="assistant", content="", tool_calls=[ToolCall(id="old", name="n", arguments="{}")])],
    [USER],                                                                              # not a fresh start
])
def test_a_message_from_outside_the_turn_is_detected(messages):
    rec = _Recorder(Echo([text()]))
    rec.complete(messages)
    assert not rec.provenance_ok


@pytest.mark.parametrize(("exc", "category"), [
    (None, "eval_stopped"),
    (KeyboardInterrupt(), "eval_stopped"),
    (EvalLimitExceeded("campaign_budget", "x"), "eval_stopped"),
    (EvalLimitExceeded("run_cost", "x"), "runaway"),
    (TurnRefused("x"), "session_limit"),
    (AuthError("x"), "configuration"),
    (ConfigError("x"), "configuration"),
    (InvalidRequest("x"), "configuration"),
    (SourceUnavailable("x", url="https://generativelanguage.googleapis.com/v1beta"), "provider_outage"),
    (RequestTimeout("x", url="https://generativelanguage.googleapis.com/v1beta"), "provider_outage"),
    (RateLimited("x"), "provider_outage"),
    (QuotaExhausted("x"), "provider_outage"),
    (SourceUnavailable("x", url="https://data.sec.gov/api/xbrl/x.json"), "data_source_outage"),
    (RequestTimeout("x", url="https://www.sec.gov/files/company_tickers.json"), "data_source_outage"),
    (LLMOutputError("x"), "system_failure"),
    (BudgetExceeded("x"), "system_failure"),
])
def test_why_a_turn_did_not_complete(exc, category):
    assert error_category(exc) == category
