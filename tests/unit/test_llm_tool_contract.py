"""Contract test: the adapter against a real tool-calling exchange recorded from the provider.

tests/fixtures/llm/tool_probe.json is written by `uv run python evals/probe_tool_calling.py`
(two live calls with a toy tool). The provider accepted every request in it. Replaying it
offline proves that today's adapter still reads those responses and still builds, byte for
byte, the follow-up request the provider accepted. test_llm_tools.py checks the documented
format; this checks what the provider really sent.
"""

import json
from pathlib import Path

import httpx

from fra.llm.openai_compat import OpenAICompatClient
from fra.llm.types import Message, ToolSpec

FIXTURE = Path(__file__).parents[1] / "fixtures" / "llm" / "tool_probe.json"


def load():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def replay(recorded):
    """Run the recorded conversation through the real adapter, the provider replaced by the recording."""
    exchanges = recorded["exchanges"]
    responses = [e["response"] for e in exchanges]
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json=responses[len(sent) - 1])

    client = OpenAICompatClient(base_url="https://llm.example.com/v1", api_key="k", model=recorded["model"],
                                reasoning_effort=recorded["reasoning_effort"], transport=httpx.MockTransport(handler))
    first = exchanges[0]["request"]
    tools = [ToolSpec(**t["function"]) for t in first["tools"]]
    messages = [Message(**m) for m in first["messages"]]
    parsed = []
    for i, _ in enumerate(exchanges):
        response = client.complete(messages, temperature=first["temperature"], tools=tools)
        parsed.append(response)
        if not response.tool_calls:
            break
        messages.append(Message(role="assistant", content=response.text, tool_calls=response.tool_calls))
        # The tool results are taken from the recording: producing them is not the adapter's job.
        results = [m for m in exchanges[i + 1]["request"]["messages"] if m["role"] == "tool"][-len(response.tool_calls):]
        messages += [Message(**m) for m in results]
    return sent, parsed


def test_recorded_probe_passed_every_check():
    recorded = load()
    assert recorded["error"] is None
    assert all(recorded["checks"].values()), recorded["checks"]


def test_adapter_rebuilds_the_requests_the_provider_accepted():
    recorded = load()
    sent, _ = replay(recorded)
    assert sent == [e["request"] for e in recorded["exchanges"]]


def test_adapter_reads_the_recorded_tool_calls():
    recorded = load()
    _, parsed = replay(recorded)
    raw_calls = recorded["exchanges"][0]["response"]["choices"][0]["message"]["tool_calls"]
    calls = parsed[0].tool_calls
    assert parsed[0].text == ""
    assert [c.id for c in calls] == [c["id"] for c in raw_calls]            # the provider's own ids are kept
    assert [c.name for c in calls] == [c["function"]["name"] for c in raw_calls]
    assert [c.arguments for c in calls] == [c["function"]["arguments"] for c in raw_calls]
    for call in calls:
        json.loads(call.arguments)                                          # JSON text, parsed by nobody until here
    # Whatever else the provider attached to a call is carried along, never interpreted.
    assert [c.provider_extra for c in calls] == [
        {k: v for k, v in c.items() if k not in ("id", "type", "function")} for c in raw_calls]
    assert parsed[-1].tool_calls == [] and parsed[-1].text
