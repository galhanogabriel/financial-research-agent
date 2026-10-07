"""Tool calling in the OpenAI-compatible adapter (Phase 2, step 1).

The adapter only translates: our neutral types to the provider's wire format and back.
It never parses tool arguments and never runs a tool. Those belong to the tool registry
and the agent loop, which come later.
"""

import json

import httpx
import pytest
from pydantic import BaseModel

from fra.errors import SourceFormatError
from fra.llm.openai_compat import OpenAICompatClient
from fra.llm.types import Message, ToolCall, ToolSpec


class Inner(BaseModel):
    code: str


class LookupArgs(BaseModel):
    colour: str
    extra: Inner | None = None


LOOKUP = ToolSpec(name="lookup_code", description="Look up the code of a colour.",
                  parameters={"type": "object", "properties": {"colour": {"type": "string"}}, "required": ["colour"]})
USAGE = {"prompt_tokens": 1000, "completion_tokens": 200, "total_tokens": 1200}


def wire_call(call_id="call_abc", name="lookup_code", arguments='{"colour": "teal"}', **extra):
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": arguments}, **extra}


def tool_body(tool_calls, content=None, finish_reason="tool_calls"):
    return {"choices": [{"message": {"role": "assistant", "content": content, "tool_calls": tool_calls},
                         "finish_reason": finish_reason}], "usage": USAGE}


def make_client(handler, **kw):
    return OpenAICompatClient(
        base_url="https://llm.example.com/v1", api_key="secret-key", model="gemini-3.1-flash-lite",
        transport=httpx.MockTransport(handler), sleep=lambda s: None, **kw,
    )


def capture(seen: list, body: dict):
    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json=body)
    return handler


TEXT_BODY = {"choices": [{"message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}], "usage": USAGE}


# --- existing calls must not change ------------------------------------------------------

def test_request_without_tools_is_unchanged():
    """The guard for baseline v2: plan and write requests carry exactly what they did before."""
    seen = []
    client = make_client(capture(seen, TEXT_BODY), reasoning_effort="low")
    response = client.complete([Message(role="system", content="s"), Message(role="user", content="hi")])
    assert seen[0] == {
        "model": "gemini-3.1-flash-lite",
        "messages": [{"role": "system", "content": "s"}, {"role": "user", "content": "hi"}],
        "temperature": 0.2,
        "reasoning_effort": "low",
    }
    assert response.tool_calls == []


# --- request side ------------------------------------------------------------------------

def test_tools_are_sent_in_wire_format_with_flat_schemas():
    seen = []
    client = make_client(capture(seen, TEXT_BODY))
    nested = ToolSpec(name="nested", description="d", parameters=LookupArgs.model_json_schema())
    client.complete([Message(role="user", content="hi")], tools=[LOOKUP, nested])
    tools = seen[0]["tools"]
    assert tools[0] == {"type": "function", "function": {
        "name": "lookup_code", "description": "Look up the code of a colour.", "parameters": LOOKUP.parameters}}
    assert tools[1]["function"]["name"] == "nested"
    assert "$ref" not in json.dumps(tools) and "$defs" not in json.dumps(tools)
    assert "response_format" not in seen[0]


def test_tool_turns_are_replayed_in_wire_format():
    """The second request of a tool cycle: our assistant turn and the tool result go back as the API expects."""
    seen = []
    client = make_client(capture(seen, TEXT_BODY))
    call = ToolCall(id="call_abc", name="lookup_code", arguments='{"colour": "teal"}',
                    provider_extra={"extra_content": {"vendor": {"signature": "opaque=="}}})
    client.complete([
        Message(role="user", content="code for teal?"),
        Message(role="assistant", content="", tool_calls=[call]),
        Message(role="tool", content='{"code": "TK-4471"}', tool_call_id="call_abc"),
    ], tools=[LOOKUP])
    assert seen[0]["messages"] == [
        {"role": "user", "content": "code for teal?"},
        {"role": "assistant", "content": None, "tool_calls": [{
            "id": "call_abc", "type": "function",
            "function": {"name": "lookup_code", "arguments": '{"colour": "teal"}'},
            "extra_content": {"vendor": {"signature": "opaque=="}}}]},   # returned exactly as received
        {"role": "tool", "content": '{"code": "TK-4471"}', "tool_call_id": "call_abc"},
    ]


def test_assistant_text_next_to_tool_calls_is_kept():
    seen = []
    client = make_client(capture(seen, TEXT_BODY))
    call = ToolCall(id="c1", name="lookup_code", arguments="{}")
    client.complete([Message(role="assistant", content="Let me check.", tool_calls=[call])], tools=[LOOKUP])
    assert seen[0]["messages"][0]["content"] == "Let me check."


def test_tools_and_json_schema_together_are_rejected():
    calls = []
    client = make_client(capture(calls, TEXT_BODY))
    with pytest.raises(ValueError, match="tools"):
        client.complete([Message(role="user", content="hi")], tools=[LOOKUP], json_schema={"type": "object"})
    assert calls == []  # nothing was sent


# --- response side -----------------------------------------------------------------------

def test_tool_call_response_is_parsed():
    client = make_client(lambda r: httpx.Response(200, json=tool_body([wire_call()])))
    response = client.complete([Message(role="user", content="hi")], tools=[LOOKUP])
    assert response.text == ""                       # the provider sent content: null
    assert response.finish_reason == "tool_calls"
    assert response.tool_calls == [ToolCall(id="call_abc", name="lookup_code", arguments='{"colour": "teal"}')]


def test_parallel_tool_calls_keep_their_order():
    body = tool_body([wire_call("c1", arguments='{"colour": "teal"}'), wire_call("c2", arguments='{"colour": "amber"}')])
    client = make_client(lambda r: httpx.Response(200, json=body))
    response = client.complete([Message(role="user", content="hi")], tools=[LOOKUP])
    assert [(c.id, c.arguments) for c in response.tool_calls] == [
        ("c1", '{"colour": "teal"}'), ("c2", '{"colour": "amber"}')]


@pytest.mark.parametrize("bad_id", [None, "", "MISSING"])
def test_missing_tool_call_ids_get_unique_replacements(bad_id):
    """Some compatibility layers omit the id. Each call still needs one to pair it with its result."""
    def one():
        call = wire_call()
        if bad_id == "MISSING":
            del call["id"]
        else:
            call["id"] = bad_id
        return call

    client = make_client(lambda r: httpx.Response(200, json=tool_body([one(), one()])))
    first = client.complete([Message(role="user", content="hi")], tools=[LOOKUP])
    second = client.complete([Message(role="user", content="hi")], tools=[LOOKUP])
    ids = [c.id for c in first.tool_calls + second.tool_calls]
    assert all(ids) and len(set(ids)) == 4  # unique across the whole conversation, not only one response


def test_malformed_arguments_are_returned_raw_not_raised():
    """Arguments are text the model wrote. Judging them is the tool registry's job, not the adapter's."""
    client = make_client(lambda r: httpx.Response(200, json=tool_body([wire_call(arguments='{"colour": "te')])))
    response = client.complete([Message(role="user", content="hi")], tools=[LOOKUP])
    assert response.tool_calls[0].arguments == '{"colour": "te'


def test_arguments_sent_as_an_object_or_missing_become_json_text():
    body = tool_body([wire_call("c1", arguments={"colour": "teal"}), wire_call("c2", arguments=None)])
    client = make_client(lambda r: httpx.Response(200, json=body))
    response = client.complete([Message(role="user", content="hi")], tools=[LOOKUP])
    assert json.loads(response.tool_calls[0].arguments) == {"colour": "teal"}
    assert response.tool_calls[1].arguments == "{}"


def test_unknown_tool_call_fields_are_kept_as_provider_extra():
    extra = {"extra_content": {"vendor": {"signature": "opaque=="}}}
    client = make_client(lambda r: httpx.Response(200, json=tool_body([wire_call(**extra)])))
    response = client.complete([Message(role="user", content="hi")], tools=[LOOKUP])
    assert response.tool_calls[0].provider_extra == extra


def test_response_tool_calls_round_trip_into_the_next_request():
    """What we parse from one response must go back unchanged in the next request."""
    wire = wire_call(extra_content={"vendor": {"signature": "opaque=="}})
    bodies = [tool_body([wire]), TEXT_BODY]
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json=bodies.pop(0))

    client = make_client(handler)
    history = [Message(role="user", content="code for teal?")]
    first = client.complete(history, tools=[LOOKUP])
    history += [Message(role="assistant", content=first.text, tool_calls=first.tool_calls),
                Message(role="tool", content="TK-4471", tool_call_id=first.tool_calls[0].id)]
    final = client.complete(history, tools=[LOOKUP])
    assert seen[1]["messages"][1]["tool_calls"] == [wire]
    assert final.text == "ok" and final.tool_calls == []


def test_tool_call_without_a_name_is_a_format_error():
    broken = {"id": "c1", "type": "function", "function": {"arguments": "{}"}}
    client = make_client(lambda r: httpx.Response(200, json=tool_body([broken])))
    with pytest.raises(SourceFormatError):
        client.complete([Message(role="user", content="hi")], tools=[LOOKUP])


def test_usage_and_cost_are_counted_on_a_tool_call_response():
    client = make_client(lambda r: httpx.Response(200, json=tool_body([wire_call()])))
    response = client.complete([Message(role="user", content="hi")], tools=[LOOKUP])
    assert response.usage.input_tokens == 1000 and response.usage.output_tokens == 200
    assert response.cost_usd == pytest.approx(1000 * 0.25 / 1e6 + 200 * 1.50 / 1e6)
