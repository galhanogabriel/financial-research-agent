"""When the adapter may drop `reasoning_effort` and retry (the fix made before Phase 2, step 4).

Before: any HTTP 400 whose text contained the word "reasoning" made the adapter drop the
parameter for the rest of the run and retry. In an agent loop, tool-related 400s can
contain that word, so a real error would have been hidden and every later call would have
lost its cap on thinking tokens.

Now the provider must say, in its own error object, that `reasoning_effort` itself is the
problem. Everything else is raised as it came, and the request is not changed.
"""

import json

import httpx
import pytest

from fra.errors import InvalidRequest, SourceUnavailable
from fra.llm.openai_compat import OpenAICompatClient
from fra.llm.types import Message, ToolCall, ToolSpec

FALLBACK_EVENT = {"event": "llm_fallback", "reason": "provider rejected reasoning_effort; dropping it"}
OK = {"choices": [{"message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
      "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12}}
HI = [Message(role="user", content="hi")]
SCHEMA = {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}
LOOKUP = ToolSpec(name="lookup_code", description="Look up the code of a colour.",
                  parameters={"type": "object", "properties": {"colour": {"type": "string"}}, "required": ["colour"]})


class Provider:
    """Answers with the scripted responses in order and keeps every request body it received."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.bodies: list[dict] = []

    def __call__(self, request):
        self.bodies.append(json.loads(request.content))
        status, body = self.responses.pop(0)
        text = body if isinstance(body, str) else json.dumps(body)   # so tests know the exact text sent
        return httpx.Response(status, text=text, headers={"Content-Type": "application/json"})


def make(provider, reasoning_effort="low", **kw):
    events: list[dict] = []
    client = OpenAICompatClient(
        base_url="https://llm.example.com/v1", api_key="secret-key", model="gemini-3.1-flash-lite",
        reasoning_effort=reasoning_effort, transport=httpx.MockTransport(provider), sleep=lambda s: None,
        on_event=events.append, **kw,
    )
    return client, events


def without_effort(body: dict) -> dict:
    return {k: v for k, v in body.items() if k != "reasoning_effort"}


# --- the provider clearly rejects reasoning_effort: drop it, retry once -------------------

REJECTIONS = {
    "openai_param_and_message": {"error": {
        "message": "Unsupported parameter: 'reasoning_effort' is not supported with this model.",
        "type": "invalid_request_error", "param": "reasoning_effort", "code": "unsupported_parameter"}},
    "param_only": {"error": {"message": "Bad request.", "param": "reasoning_effort"}},
    "google_unknown_name_in_a_list": [{"error": {
        "code": 400, "message": 'Invalid JSON payload received. Unknown name "reasoning_effort": Cannot find field.',
        "status": "INVALID_ARGUMENT"}}],
    "unrecognized_argument": {"error": {"message": "Unrecognized request argument supplied: reasoning_effort",
                                        "param": None}},
    "backticks": {"error": {"message": "`reasoning_effort` is not supported with this model"}},
    "error_as_text": {"error": "reasoning_effort is not allowed for this model"},
    "unsupported_value": {"error": {"message": "Invalid value for reasoning_effort: 'low'."}},
}


@pytest.mark.parametrize("rejection", REJECTIONS.values(), ids=REJECTIONS.keys())
def test_explicit_rejection_drops_only_reasoning_effort_and_retries_once(rejection):
    provider = Provider((400, rejection), (200, OK), (200, OK))
    client, events = make(provider)

    assert client.complete(HI).text == "ok"

    first, second = provider.bodies
    assert first["reasoning_effort"] == "low"
    assert second == without_effort(first)                 # nothing else moved
    assert events == [FALLBACK_EVENT]                      # logged, as before
    # The provider said it does not take the parameter: later calls do not send it, and do not fail first.
    client.complete(HI)
    assert len(provider.bodies) == 3 and "reasoning_effort" not in provider.bodies[2]
    assert events == [FALLBACK_EVENT]


@pytest.mark.parametrize("separators", [(",", ":"), (", ", ": "), (" ,\n ", " :\n ")])
def test_the_rule_reads_the_error_object_not_its_spacing(separators):
    """Providers format JSON differently. Only the test provider's RESPONSE text varies here."""
    text = json.dumps(REJECTIONS["google_unknown_name_in_a_list"], separators=separators)
    provider = Provider((400, text), (200, OK))
    client, events = make(provider)
    client.complete(HI)
    assert provider.bodies[1] == without_effort(provider.bodies[0]) and events == [FALLBACK_EVENT]


def test_fallback_keeps_a_tool_conversation_exactly_as_it_was():
    """The loop's second request: assistant tool calls with provider data, then our results."""
    signature = {"extra_content": {"google": {"thought_signature": "EjQKMgG+Pvb7abc=="}}}
    messages = [
        Message(role="system", content="Use the tools."),
        Message(role="user", content="Codes for teal and amber?"),
        Message(role="assistant", content="", tool_calls=[
            ToolCall(id="call_917984", name="lookup_code", arguments='{"colour":"teal"}', provider_extra=signature),
            ToolCall(id="call_917985", name="lookup_code", arguments='{"colour": "amber"}'),
        ]),
        Message(role="tool", content='{"code": "T-1"}', tool_call_id="call_917984"),
        Message(role="tool", content='{"code": "A-7"}', tool_call_id="call_917985"),
    ]
    provider = Provider((400, REJECTIONS["google_unknown_name_in_a_list"]), (200, OK))
    client, events = make(provider)

    client.complete(messages, tools=[LOOKUP], temperature=0.0)

    first, second = provider.bodies
    assert "reasoning_effort" in first and second == without_effort(first)
    assert json.dumps(second, sort_keys=True) == json.dumps(without_effort(first), sort_keys=True)
    # Spelled out, so the test does not only compare the adapter with itself:
    assert second["tools"] == [{"type": "function", "function": {
        "name": "lookup_code", "description": "Look up the code of a colour.", "parameters": LOOKUP.parameters}}]
    assistant = second["messages"][2]
    assert assistant["content"] is None
    assert assistant["tool_calls"] == [
        {"id": "call_917984", "type": "function", "function": {"name": "lookup_code", "arguments": '{"colour":"teal"}'},
         "extra_content": {"google": {"thought_signature": "EjQKMgG+Pvb7abc=="}}},
        {"id": "call_917985", "type": "function", "function": {"name": "lookup_code", "arguments": '{"colour": "amber"}'}},
    ]
    assert second["messages"][3:] == [
        {"role": "tool", "content": '{"code": "T-1"}', "tool_call_id": "call_917984"},
        {"role": "tool", "content": '{"code": "A-7"}', "tool_call_id": "call_917985"},
    ]
    assert second["temperature"] == 0.0 and events == [FALLBACK_EVENT]


def test_fallback_keeps_the_structured_output_request():
    provider = Provider((400, REJECTIONS["openai_param_and_message"]), (200, OK))
    client, events = make(provider)
    client.complete(HI, json_schema=SCHEMA, schema_name="thing")
    first, second = provider.bodies
    assert second == without_effort(first)
    assert second["response_format"]["type"] == "json_schema" and client.structured_output == "json_schema"
    assert events == [FALLBACK_EVENT]


# --- anything else: raised as it came, request and client untouched -----------------------

UNRELATED = {
    # the word "reasoning", but not the parameter
    "reasoning_tokens_limit": {"error": {"message": "The reasoning tokens exceed the limit for this model."}},
    "tool_error_mentioning_reasoning": {"error": {
        "code": 400, "status": "INVALID_ARGUMENT",
        "message": "Function call is missing a thought_signature in functionCall parts. This is required for "
                   "reasoning models to work correctly. Unsupported request."}},
    "reasoning_field_not_the_parameter": {"error": {"message": "Invalid value for reasoning: effort is unknown."}},
    "longer_identifier": {"error": {"message": 'Unknown name "max_reasoning_effort_tokens": Cannot find field.'}},
    # ambiguous: names the parameter without rejecting it, or blames something else
    "identifier_without_a_rejection": {"error": {
        "message": "Request with reasoning_effort=low and 3 tools: tool call call_1 has no matching result."}},
    "another_param_is_blamed": {"error": {
        "message": "Invalid schema for function 'lookup_code' (reasoning_effort was low).",
        "param": "tools[0].function.parameters"}},
    # malformed
    "plain_text": "Bad Request: reasoning_effort is not supported",
    "html": "<html><body><h1>400 Bad Request</h1>reasoning_effort unsupported</body></html>",
    "empty": "",
    "truncated_json": '{"error": {"message": "Unsupported parameter: reasoning_effort',
    "no_error_object": {"message": "reasoning_effort is not supported"},
    "error_is_null": {"error": None},
    "error_is_a_number": {"error": 400},
    "message_is_not_text": {"error": {"message": {"reasoning_effort": "unsupported"}}},
    "json_text_only": "\"reasoning_effort is not supported\"",
    "two_errors": [{"error": {"message": "reasoning_effort is not supported"}}, {"error": {"message": "other"}}],
    "empty_list": [],
}


@pytest.mark.parametrize("body", UNRELATED.values(), ids=UNRELATED.keys())
@pytest.mark.parametrize("with_tools", [False, True], ids=["plain", "tools"])
def test_other_400s_are_raised_without_touching_the_request(body, with_tools):
    provider = Provider((400, body))
    client, events = make(provider)

    with pytest.raises(InvalidRequest) as raised:
        client.complete(HI, tools=[LOOKUP] if with_tools else None)

    assert len(provider.bodies) == 1                       # no second, modified request
    assert client.reasoning_effort == "low" and events == []
    text = body if isinstance(body, str) else json.dumps(body)
    assert raised.value.status == 400 and raised.value.body == text
    assert str(raised.value) == f"HTTP 400 from https://llm.example.com/v1/chat/completions: {text[:500]}"


@pytest.mark.parametrize("status", [413, 422])
def test_only_http_400_can_trigger_the_fallback(status):
    provider = Provider((status, REJECTIONS["openai_param_and_message"]))
    client, events = make(provider)
    with pytest.raises(InvalidRequest):
        client.complete(HI)
    assert len(provider.bodies) == 1 and client.reasoning_effort == "low" and events == []


def test_a_client_that_sends_no_reasoning_effort_has_nothing_to_drop():
    provider = Provider((400, REJECTIONS["openai_param_and_message"]))
    client, events = make(provider, reasoning_effort=None)
    with pytest.raises(InvalidRequest):
        client.complete(HI, tools=[LOOKUP])
    assert len(provider.bodies) == 1 and "reasoning_effort" not in provider.bodies[0] and events == []


def test_requests_without_reasoning_effort_are_unchanged():
    provider = Provider((200, OK))
    client, events = make(provider, reasoning_effort=None)
    client.complete([Message(role="system", content="s"), *HI])
    assert provider.bodies == [{"model": "gemini-3.1-flash-lite", "temperature": 0.2,
                                "messages": [{"role": "system", "content": "s"}, {"role": "user", "content": "hi"}]}]
    assert events == []


# --- the retry is the only retry -----------------------------------------------------------

@pytest.mark.parametrize("second_error", [
    REJECTIONS["openai_param_and_message"],                 # even the same complaint again
    {"error": {"message": "Unsupported schema field.", "param": "response_format"}},
    "not json",
])
def test_a_failed_retry_is_raised_and_no_other_variant_is_tried(second_error):
    provider = Provider((400, REJECTIONS["openai_param_and_message"]), (400, second_error))
    client, events = make(provider)

    with pytest.raises(InvalidRequest) as raised:
        client.complete(HI, json_schema=SCHEMA)             # json_schema set: the other fallback must not chain on

    assert len(provider.bodies) == 2
    assert provider.bodies[1] == without_effort(provider.bodies[0])
    assert provider.bodies[1]["response_format"]["type"] == "json_schema" and client.structured_output == "json_schema"
    assert raised.value.body == (second_error if isinstance(second_error, str) else json.dumps(second_error))
    assert events == [FALLBACK_EVENT]


def test_an_outage_during_the_retry_follows_the_normal_retry_policy_only():
    provider = Provider((400, REJECTIONS["param_only"]), (503, "overloaded"), (503, "overloaded"))
    client, events = make(provider, max_retries=1)

    with pytest.raises(SourceUnavailable):
        client.complete(HI, tools=[LOOKUP])

    assert len(provider.bodies) == 3                        # 1 rejected + the retry sent twice by the 503 policy
    assert provider.bodies[1] == provider.bodies[2] == without_effort(provider.bodies[0])
    assert [e["event"] for e in events] == ["llm_fallback", "retry"]


# --- the json_schema fallback is still reached, and is not confused with this one ----------

def test_a_schema_rejection_that_mentions_reasoning_still_falls_back_to_json_object():
    rejection = "Invalid JSON payload: response_format schema field 'reasoning' is unsupported"
    provider = Provider((400, rejection), (200, OK))
    client, events = make(provider)

    client.complete(HI, json_schema=SCHEMA)

    first, second = provider.bodies
    assert [b["response_format"]["type"] for b in provider.bodies] == ["json_schema", "json_object"]
    assert first["reasoning_effort"] == second["reasoning_effort"] == "low"      # kept: it was not the problem
    assert client.reasoning_effort == "low"
    assert events == [{"event": "llm_fallback", "reason": "provider rejected json_schema; using json_object"}]


def test_a_structured_schema_rejection_in_json_also_reaches_the_schema_fallback():
    rejection = {"error": {"message": "Unknown name \"additionalProperties\" at 'response_format.json_schema': "
                                      "Cannot find field. Reasoning models accept a subset of JSON Schema."}}
    provider = Provider((400, rejection), (200, OK))
    client, events = make(provider)
    client.complete(HI, json_schema=SCHEMA)
    assert [b["response_format"]["type"] for b in provider.bodies] == ["json_schema", "json_object"]
    assert all(b["reasoning_effort"] == "low" for b in provider.bodies)
    assert [e["reason"] for e in events] == ["provider rejected json_schema; using json_object"]
