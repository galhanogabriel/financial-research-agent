"""End-to-end runs of the workflow with a fake data provider and a scripted fake LLM.

No network, no API key: these tests exercise the orchestration, validation, retry and
rendering logic exactly as a real run would, with fully predictable inputs.
"""

import json

import pytest

from fra.agent.workflow import ResearchWorkflow
from fra.data.edgar import tickers
from fra.data.edgar.provider import extract_annual_metrics
from fra.errors import BudgetExceeded, NotFound
from fra.llm.types import LLMResponse, Usage
from fra.trace import RunTrace, format_trace
from tests.conftest import TICKERS_JSON, build_example_companyfacts


class FakeProvider:
    name = "fake_edgar"

    def resolve_company(self, query):
        return tickers.resolve(query, TICKERS_JSON)

    def get_annual_metrics(self, company, metrics):
        if company.source_company_id != "0001234567":
            raise NotFound("no data")
        return extract_annual_metrics(build_example_companyfacts(), company, metrics)


class ScriptedLLM:
    model = "gemini-3.1-flash-lite"

    def __init__(self, answers, cost=0.001):
        self.answers = [a if isinstance(a, str) else json.dumps(a) for a in answers]
        self.calls = []
        self.cost = cost

    def complete(self, messages, **kw):
        self.calls.append(messages)
        return LLMResponse(text=self.answers.pop(0), model=self.model, finish_reason="stop",
                           usage=Usage(input_tokens=1000, output_tokens=100), latency_ms=5, cost_usd=self.cost)


def plan(**overrides):
    base = {
        "interpretation": "Revenue and net margin trend for Example Corp.",
        "companies": ["EXMP"], "metrics": ["revenue", "net_income"], "formulas": ["net_margin"],
        "num_years": 3, "fiscal_years": [], "is_advice_request": False, "out_of_scope_parts": [],
    }
    return {**base, **overrides}


GOOD_REPORT = {
    "title": "Example Corp: revenue and profitability",
    "summary": "Revenue rose each year from FY2022 to FY2024, reaching $1.80 billion, and net margin was 15.00% in FY2024.",
    "findings": [
        {"text": "Revenue was $1.20 billion in FY2022 and $1.80 billion in FY2024.", "source_ids": ["S2"]},
        {"text": "FY2023 revenue was restated to $1.45 billion.", "source_ids": ["S2"]},
        {"text": "Net margin was 15.00% in FY2024.", "source_ids": ["S2"]},
    ],
}
BAD_REPORT = {**GOOD_REPORT, "findings": [{"text": "Revenue grew by $600 million over two years.", "source_ids": ["S2"]}]}


def run(tmp_path, answers, lang="en", max_cost=0.10, question="How did Example Corp's revenue and margin evolve?"):
    llm = ScriptedLLM(answers)
    wf = ResearchWorkflow(provider=FakeProvider(), llm=llm, trace=RunTrace(tmp_path, label="test"),
                          lang=lang, max_cost_usd=max_cost)
    return wf.run(question), llm


def test_happy_path(tmp_path):
    result, llm = run(tmp_path, [plan(), GOOD_REPORT])
    assert len(llm.calls) == 2
    assert result.validation.ok, result.validation.issues()
    md = result.markdown
    assert "| Revenue | $1.20 billion | $1.45 billion | $1.80 billion |" in md
    assert "Net margin" in md and "15.00%" in md
    assert "net_income / revenue" in md                         # definition printed
    assert "0001234567-24-000010-index.htm" in md               # source link
    assert "not investment, financial, legal or tax advice" in md  # disclaimer from code
    for name in ("trace.jsonl", "plan.json", "data.json", "report.md", "report.json"):
        assert (result.run_dir / name).exists()
    assert "llm_call" in format_trace(result.run_dir)


def test_writer_gets_one_correction(tmp_path):
    result, llm = run(tmp_path, [plan(), BAD_REPORT, GOOD_REPORT])
    assert len(llm.calls) == 3
    assert result.validation.ok
    feedback = llm.calls[2][-1].content
    assert "600 million" in feedback  # the model was told exactly what was wrong


def test_validation_events_record_dates_checked(tmp_path):
    # FY2024 of the fixture company ends on 2024-06-30, so the date is grounded in the data.
    dated = {**GOOD_REPORT, "summary": GOOD_REPORT["summary"] + " Fiscal year 2024 ended on 2024-06-30."}
    result, _ = run(tmp_path, [plan(), {**dated, "findings": BAD_REPORT["findings"]}, dated])
    events = [json.loads(line) for line in (result.run_dir / "trace.jsonl").read_text(encoding="utf-8").splitlines()]
    validations = [e for e in events if e["event"] == "validation"]
    assert [(e["attempt"], e["ok"], e["dates_checked"]) for e in validations] == [(1, False, 1), (2, True, 1)]
    assert validations[-1]["numbers_checked"] == result.validation.numbers_checked
    assert '"dates_checked": 1' in format_trace(result.run_dir)


def test_remaining_problems_are_shown_not_hidden(tmp_path):
    result, _ = run(tmp_path, [plan(), BAD_REPORT, BAD_REPORT])
    assert not result.validation.ok
    assert "⚠️" in result.markdown and "600 million" in result.markdown


def test_unknown_company_skips_the_writer(tmp_path):
    result, llm = run(tmp_path, [plan(companies=["XYZQ"])])
    assert len(llm.calls) == 1
    assert "No company could be identified" in result.markdown
    assert '"XYZQ" was not found' in result.markdown


def test_ambiguous_company_is_reported(tmp_path):
    result, _ = run(tmp_path, [plan(companies=["Acme"])])
    assert "matches several companies" in result.markdown


def test_missing_metric_is_a_limitation(tmp_path):
    report = {"title": "Example Corp gross margin", "summary": "Gross profit is not reported, so gross margin "
              "could not be calculated.", "findings": [{"text": "Revenue was $1.80 billion in FY2024.",
                                                       "source_ids": ["S1"]}]}
    result, _ = run(tmp_path, [plan(metrics=["gross_profit"], formulas=["gross_margin"]), report])
    assert result.validation.ok, result.validation.issues()
    assert "gross_profit not found in SEC data" in result.markdown
    assert "gross_margin FY2024 not calculated" in result.markdown


def test_advice_request_shows_notice(tmp_path):
    result, llm = run(tmp_path, [plan(is_advice_request=True), GOOD_REPORT], question="Should I buy EXMP?")
    assert "does not give investment advice" in result.markdown
    assert "cannot give investment advice" in llm.calls[1][0].content  # instruction reached the writer


def test_portuguese_report(tmp_path):
    report_pt = {
        "title": "Example Corp: receita e rentabilidade",
        "summary": "A receita chegou a US$ 1,80 bilhões no ano fiscal de 2024, com margem líquida de 15,00%.",
        "findings": [{"text": "A receita de 2023 foi reapresentada para US$ 1,45 bilhões.", "source_ids": ["S2"]}],
    }
    result, llm = run(tmp_path, [plan(), report_pt], lang="pt")
    assert result.validation.ok, result.validation.issues()
    assert "| Receita | US$ 1,20 bilhões |" in result.markdown
    assert "Este relatório é gerado automaticamente" in result.markdown
    assert "Brazilian Portuguese" in llm.calls[1][0].content


def test_writer_receives_display_strings_not_raw_dumps(tmp_path):
    _, llm = run(tmp_path, [plan(), GOOD_REPORT])
    writer_prompt = llm.calls[1][0].content
    assert '"display": "$1.80 billion"' in writer_prompt
    assert "1800000000" not in writer_prompt


def test_budget_stops_the_run(tmp_path):
    with pytest.raises(BudgetExceeded):
        run(tmp_path, [plan(), GOOD_REPORT], max_cost=0.0005)  # the plan call alone costs 0.001


# --- eval checker ---------------------------------------------------------------------

def test_eval_checker_passes_and_fails_correctly(tmp_path):
    from fra.evaluation import check_case

    case = {"id": "t", "expect": {
        "companies": ["0001234567"], "required_metrics": ["revenue"], "required_formulas": ["net_margin"],
        "values": [{"company": "0001234567", "metric": "revenue", "fiscal_year": 2023, "value": 1450e6}],
        "formulas": [{"company": "0001234567", "formula": "net_margin", "fiscal_year": 2024, "value": 0.15}],
        "advice_notice": False, "max_llm_calls": 4}}
    result, _ = run(tmp_path, [plan(), GOOD_REPORT])
    assert check_case(case, result).passed

    case["expect"]["values"][0]["value"] = 1500e6  # the pre-restatement value is wrong
    bad = check_case(case, result)
    assert not bad.passed and bad.checks["numbers"] is False


def test_eval_case_files_are_valid():
    from pathlib import Path

    from fra.analysis.formulas import FORMULAS
    from fra.data.provider import METRICS
    from fra.evaluation import load_cases

    cases = load_cases(Path(__file__).parents[2] / "evals" / "cases")
    assert cases
    for case in cases:
        assert case["question"] and case.get("lang", "en") in ("en", "pt")
        expect = case["expect"]
        assert set(expect.get("required_metrics", [])) <= set(METRICS)
        assert set(expect.get("required_formulas", [])) <= set(FORMULAS)


def test_report_states_the_value_vintage_policy(tmp_path):
    """ADR-0006: reports must say that values are 'as most recently reported'."""
    result, _ = run(tmp_path, [plan(), GOOD_REPORT])
    assert "Values are as most recently reported" in result.markdown
    report_pt = {"title": "Example Corp", "summary": "A receita chegou a US$ 1,80 bilhões.",
                 "findings": [{"text": "A receita foi de US$ 1,80 bilhões.", "source_ids": ["S2"]}]}
    result_pt, _ = run(tmp_path, [plan(), report_pt], lang="pt")
    assert "Os valores são os mais recentemente reportados" in result_pt.markdown
