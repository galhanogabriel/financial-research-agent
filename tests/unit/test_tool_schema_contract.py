"""Contract test: today's tool schemas are the ones the provider was shown and accepted.

tests/fixtures/llm/tool_schemas_probe.json is written by `uv run python evals/probe_tool_schemas.py`
(one live call offering the three data tools; nothing is executed). If a tool's arguments
change, the first test here fails: the new schema has not been accepted by the provider
yet, so run the probe again and review the recording.
"""

import json
from pathlib import Path

from fra.agent.tools import DATA_TOOLS, tool_specs
from fra.llm.openai_compat import OpenAICompatClient

FIXTURE = Path(__file__).parents[1] / "fixtures" / "llm" / "tool_schemas_probe.json"


def load():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_current_schemas_are_the_ones_the_provider_accepted():
    recorded = load()
    assert recorded["error"] is None and all(recorded["checks"].values()), recorded["checks"]
    client = OpenAICompatClient(base_url="https://llm.example.com/v1", api_key="k", model=recorded["model"])
    assert client.build_payload([], None, "response", 0.0, tool_specs())["tools"] == recorded["request"]["tools"]


def test_the_calls_the_model_made_pass_validation():
    recorded = load()
    client = OpenAICompatClient(base_url="https://llm.example.com/v1", api_key="k", model=recorded["model"])
    calls = client.parse_response(recorded["response"], latency_ms=0).tool_calls
    assert calls
    models = {t.name: t.args_model for t in DATA_TOOLS}
    for call in calls:
        models[call.name].model_validate(json.loads(call.arguments))   # raises if the registry would reject it
