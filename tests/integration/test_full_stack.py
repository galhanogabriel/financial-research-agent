"""The real HttpClient, EdgarProvider and OpenAICompatClient, with the network replaced by
httpx MockTransports. This proves the wiring works end to end without calling any API.
"""

import json
from pathlib import Path

import httpx
import pytest

from fra.cli import build_workflow
from fra.config import Settings
from tests.conftest import TICKERS_JSON, build_example_companyfacts
from tests.integration.test_workflow import GOOD_REPORT, plan


def run_stack(tmp_path, **settings):
    requested = []

    def sec(request: httpx.Request):
        requested.append(str(request.url))
        assert "@" in request.headers["user-agent"]
        if request.url.path == "/files/company_tickers.json":
            return httpx.Response(200, json=TICKERS_JSON)
        if request.url.path == "/api/xbrl/companyfacts/CIK0001234567.json":
            return httpx.Response(200, json=build_example_companyfacts())
        return httpx.Response(404)

    answers = [json.dumps(plan()), json.dumps(GOOD_REPORT)]
    llm_bodies = []

    def llm(request: httpx.Request):
        llm_bodies.append(json.loads(request.content))
        return httpx.Response(200, json={
            "choices": [{"message": {"content": answers.pop(0)}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 1500, "completion_tokens": 300, "total_tokens": 1800}})

    settings = Settings(sec_user_agent="Test test@example.com", llm_base_url="https://llm.example.com/v1",
                        llm_model="gemini-3.1-flash-lite", llm_api_key="k", cache_path=tmp_path / "c.sqlite3",
                        runs_dir=tmp_path / "runs", **settings)
    wf = build_workflow(settings, lang="en", use_cache=True, question="Example Corp revenue?",
                        http_transport=httpx.MockTransport(sec), llm_transport=httpx.MockTransport(llm))
    return wf.run("How did Example Corp's revenue and margin evolve?"), requested, llm_bodies


def test_full_stack_offline(tmp_path):
    result, requested, llm_bodies = run_stack(tmp_path)

    assert result.validation.ok
    assert requested == ["https://www.sec.gov/files/company_tickers.json",
                         "https://data.sec.gov/api/xbrl/companyfacts/CIK0001234567.json"]
    assert [b["response_format"]["json_schema"]["name"] for b in llm_bodies] == ["research_plan", "written_report"]
    assert result.trace.cost_usd > 0
    assert Path(result.run_dir, "report.md").read_text(encoding="utf-8").startswith("# Example Corp")


def test_reasoning_effort_is_not_sent_unless_configured(tmp_path):
    """Settings built without it: neither the plan nor the write request carries the key."""
    _, _, llm_bodies = run_stack(tmp_path)
    assert len(llm_bodies) == 2 and all("reasoning_effort" not in body for body in llm_bodies)


@pytest.mark.parametrize("effort", ["low", "high"])
def test_a_configured_reasoning_effort_reaches_every_request(tmp_path, effort):
    result, _, llm_bodies = run_stack(tmp_path, llm_reasoning_effort=effort)
    assert result.validation.ok
    assert [body["reasoning_effort"] for body in llm_bodies] == [effort, effort]
