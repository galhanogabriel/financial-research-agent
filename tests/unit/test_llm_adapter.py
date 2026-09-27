import json

import httpx
import pytest
from pydantic import BaseModel

from fra.errors import AuthError, LLMOutputError
from fra.llm.openai_compat import OpenAICompatClient, inline_refs
from fra.llm.structured import complete_structured, extract_json
from fra.llm.types import Message


class Inner(BaseModel):
    x: int


class Outer(BaseModel):
    items: list[Inner]
    name: str


def ok_body(content: str, usage=None):
    return {
        "choices": [{"message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
        "usage": usage or {"prompt_tokens": 1000, "completion_tokens": 200, "total_tokens": 1200},
    }


def make_client(handler, **kw):
    return OpenAICompatClient(
        base_url="https://llm.example.com/v1", api_key="secret-key", model="gemini-3.1-flash-lite",
        transport=httpx.MockTransport(handler), sleep=lambda s: None, **kw,
    )


def test_request_shape_and_auth_header():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=ok_body('{"items": [], "name": "a"}'))

    client = make_client(handler, reasoning_effort="low")
    client.complete([Message(role="user", content="hi")], json_schema=Outer.model_json_schema(), schema_name="outer")
    assert seen["url"] == "https://llm.example.com/v1/chat/completions"
    assert seen["auth"] == "Bearer secret-key"
    body = seen["body"]
    assert body["model"] == "gemini-3.1-flash-lite"
    assert body["reasoning_effort"] == "low"
    assert body["response_format"]["type"] == "json_schema"
    assert "$ref" not in json.dumps(body["response_format"])  # schema was flattened


def test_usage_and_cost():
    client = make_client(lambda r: httpx.Response(200, json=ok_body("hello")))
    resp = client.complete([Message(role="user", content="hi")])
    assert resp.text == "hello"
    assert resp.usage.input_tokens == 1000 and resp.usage.output_tokens == 200
    assert resp.cost_usd == pytest.approx(1000 * 0.25 / 1e6 + 200 * 1.50 / 1e6)


def test_hidden_thinking_tokens_are_counted_as_output():
    usage = {"prompt_tokens": 1000, "completion_tokens": 200, "total_tokens": 2200}  # 1,000 thinking tokens
    client = make_client(lambda r: httpx.Response(200, json=ok_body("x", usage)))
    assert client.complete([Message(role="user", content="hi")]).usage.output_tokens == 1200


def test_unknown_model_has_no_cost():
    client = make_client(lambda r: httpx.Response(200, json=ok_body("x")))
    client.model = "some-new-model"
    assert client.complete([Message(role="user", content="hi")]).cost_usd is None


def test_falls_back_to_json_object_when_schema_rejected():
    formats = []

    def handler(request):
        body = json.loads(request.content)
        formats.append(body["response_format"]["type"])
        if body["response_format"]["type"] == "json_schema":
            return httpx.Response(400, text="Invalid JSON payload: unsupported schema field")
        return httpx.Response(200, json=ok_body('{"items": [], "name": "a"}'))

    events = []
    client = make_client(handler, on_event=events.append)
    client.complete([Message(role="user", content="hi")], json_schema=Outer.model_json_schema())
    assert formats == ["json_schema", "json_object"]
    assert events[0]["event"] == "llm_fallback"


def test_auth_error_is_not_retried():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(401, text="API key not valid")

    with pytest.raises(AuthError):
        make_client(handler).complete([Message(role="user", content="hi")])
    assert len(calls) == 1


def test_inline_refs():
    flat = inline_refs(Outer.model_json_schema())
    assert "$defs" not in flat
    assert flat["properties"]["items"]["items"]["properties"]["x"]["type"] == "integer"


def test_extract_json_strips_code_fence():
    assert extract_json('```json\n{"a": 1}\n```') == {"a": 1}


class ScriptedLLM:
    """A fake LLMClient returning prepared answers in order."""

    model = "fake"

    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = []

    def complete(self, messages, **kw):
        from fra.llm.types import LLMResponse, Usage

        self.calls.append(messages)
        return LLMResponse(text=self.answers.pop(0), model="fake", finish_reason="stop", usage=Usage(),
                           latency_ms=1, cost_usd=0.0)


def test_structured_repair_succeeds_on_second_try():
    llm = ScriptedLLM(['{"items": [{"x": "not a number"}], "name": "a"}', '{"items": [{"x": 3}], "name": "a"}'])
    result = complete_structured(llm, [Message(role="user", content="q")], Outer, schema_name="outer")
    assert result.items[0].x == 3
    assert "not valid" in llm.calls[1][-1].content  # the error was fed back


def test_structured_gives_up_after_one_repair():
    llm = ScriptedLLM(["not json", "still not json"])
    with pytest.raises(LLMOutputError):
        complete_structured(llm, [Message(role="user", content="q")], Outer, schema_name="outer")
