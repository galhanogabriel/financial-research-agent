"""The real HttpClient, EdgarProvider and OpenAICompatClient, with the network replaced by
httpx MockTransports. This proves the wiring works end to end without calling any API.
"""

import json
from pathlib import Path

import httpx

from fra.cli import build_workflow
from fra.config import Settings
from tests.conftest import TICKERS_JSON, build_example_companyfacts
from tests.integration.test_workflow import GOOD_REPORT, plan


def test_full_stack_offline(tmp_path):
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
                        runs_dir=tmp_path / "runs")
    wf = build_workflow(settings, lang="en", use_cache=True, question="Example Corp revenue?",
                        http_transport=httpx.MockTransport(sec), llm_transport=httpx.MockTransport(llm))
    result = wf.run("How did Example Corp's revenue and margin evolve?")

    assert result.validation.ok
    assert requested == ["https://www.sec.gov/files/company_tickers.json",
                         "https://data.sec.gov/api/xbrl/companyfacts/CIK0001234567.json"]
    assert [b["response_format"]["json_schema"]["name"] for b in llm_bodies] == ["research_plan", "written_report"]
    assert result.trace.cost_usd > 0
    assert Path(result.run_dir, "report.md").read_text(encoding="utf-8").startswith("# Example Corp")
