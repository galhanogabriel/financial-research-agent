"""The tool registry and the three data tools (Phase 2, step 2).

Everything here runs against the synthetic fixture company and fake providers: no network,
no LLM. A `ToolCall` is built by hand, exactly as the adapter would hand it over.
"""

import json
from datetime import date

import pytest

from fra.agent.tools import DATA_TOOLS, ToolRegistry, ToolSession, tool_specs
from fra.agent.workflow import ResearchWorkflow, writer_payload
from fra.analysis.years import select_years
from fra.data.provider import Company, CompanyResolution, MetricSeries, MetricValue, SourceRecord
from fra.errors import SourceUnavailable
from fra.llm.openai_compat import inline_refs
from fra.llm.types import ToolCall
from tests.integration.test_workflow import GOOD_REPORT, FakeProvider, plan, run

EXMP = "0001234567"
APPLE = "0000320193"


class CountingProvider(FakeProvider):
    def __init__(self):
        self.resolved: list[str] = []
        self.fetched: list[list[str]] = []

    def resolve_company(self, query):
        self.resolved.append(query)
        return super().resolve_company(query)

    def get_annual_metrics(self, company, metrics):
        self.fetched.append(list(metrics))
        return super().get_annual_metrics(company, metrics)


class Harness:
    """A registry over the fixture data, with a short way to make one tool call."""

    def __init__(self, provider=None):
        self.provider = provider or CountingProvider()
        self.session = ToolSession(provider=self.provider)
        self.registry = ToolRegistry(self.session)
        self._n = 0

    def call(self, name, arguments):
        self._n += 1
        raw = arguments if isinstance(arguments, str) else json.dumps(arguments)
        result = self.registry.execute(ToolCall(id=f"call_{self._n}", name=name, arguments=raw))
        assert result.call_id == f"call_{self._n}" and result.name == name
        payload = json.loads(result.content)
        assert payload["status"] == result.status or result.status == "ok"
        return result, payload

    def resolved(self, query="EXMP"):
        _, payload = self.call("resolve_company", {"query": query})
        return payload["company"]["company_id"]


@pytest.fixture
def h():
    return Harness()


def error(h, name, arguments):
    result, payload = h.call(name, arguments)
    assert result.status == "error" and payload["status"] == "error"
    return payload


# --- registry: schemas -------------------------------------------------------------------

def test_three_tools_with_flat_schemas():
    specs = tool_specs()
    assert [s.name for s in specs] == ["resolve_company", "get_financials", "calculate_indicators"]
    for spec, tool in zip(specs, DATA_TOOLS, strict=True):
        assert spec.description
        assert spec.parameters == tool.args_model.model_json_schema()   # one definition: schema and validation
        text = json.dumps(inline_refs(spec.parameters))
        for banned in ("$ref", "$defs", "oneOf", "anyOf", "allOf"):
            assert banned not in text, (spec.name, banned)


def test_schemas_list_the_closed_vocabularies():
    from fra.analysis.formulas import FORMULAS
    from fra.data.provider import METRICS

    by_name = {s.name: s.parameters for s in tool_specs()}
    assert by_name["get_financials"]["properties"]["metrics"]["items"]["enum"] == list(METRICS)
    assert by_name["calculate_indicators"]["properties"]["formulas"]["items"]["enum"] == list(FORMULAS)


def test_no_argument_can_carry_a_financial_figure():
    """The structural form of 'the LLM never supplies figures': there is nowhere to put one."""
    control_numbers = {"num_years", "fiscal_years"}
    for spec in tool_specs():
        schema = spec.parameters
        assert schema["additionalProperties"] is False, spec.name   # unknown fields are rejected
        for field, prop in schema["properties"].items():
            kinds = {prop.get("type"), prop.get("items", {}).get("type")}
            assert "number" not in kinds, (spec.name, field)       # no decimals anywhere
            if "integer" in kinds:
                assert field in control_numbers, (spec.name, field)


@pytest.mark.parametrize("smuggled", [
    {"company_id": EXMP, "metrics": ["revenue"], "revenue": 1.8e9},
    {"company_id": EXMP, "metrics": ["revenue"], "values": {"2024": "$1.80 billion"}},
])
def test_extra_fields_are_rejected(h, smuggled):
    h.resolved()
    payload = error(h, "get_financials", smuggled)
    assert payload["kind"] == "invalid_arguments"
    assert h.provider.fetched == []


# --- registry: problems the model can recover from ---------------------------------------

def test_unknown_tool(h):
    payload = error(h, "get_stock_price", {"ticker": "EXMP"})
    assert payload["kind"] == "unknown_tool"
    assert "resolve_company" in payload["detail"]      # the valid names are given


@pytest.mark.parametrize("raw", ['{"query": "EX', "", "not json"])
def test_malformed_json(h, raw):
    assert error(h, "resolve_company", raw)["kind"] == "invalid_json"
    assert h.provider.resolved == []


@pytest.mark.parametrize("raw", ['["EXMP"]', '"EXMP"', "42", "null"])
def test_json_that_is_not_an_object(h, raw):
    assert error(h, "resolve_company", raw)["kind"] == "invalid_json"


def test_unknown_metric_names_the_allowed_values(h):
    cid = h.resolved()
    payload = error(h, "get_financials", {"company_id": cid, "metrics": ["ebitda"]})
    assert payload["kind"] == "invalid_arguments"
    assert "metrics" in payload["detail"] and "'revenue'" in payload["detail"]


def test_unknown_formula(h):
    cid = h.resolved()
    payload = error(h, "calculate_indicators", {"company_id": cid, "formulas": ["peg_ratio"]})
    assert payload["kind"] == "invalid_arguments" and "'net_margin'" in payload["detail"]


@pytest.mark.parametrize("arguments", [
    {"company_id": EXMP},                                          # metrics missing
    {"company_id": EXMP, "metrics": []},                           # nothing asked for
    {"company_id": EXMP, "metrics": ["revenue"], "num_years": 0},
    {"company_id": EXMP, "metrics": ["revenue"], "num_years": 50},
    {"company_id": EXMP, "metrics": ["revenue"], "fiscal_years": ["last"]},
])
def test_invalid_arguments(h, arguments):
    h.resolved()
    assert error(h, "get_financials", arguments)["kind"] == "invalid_arguments"


def test_company_id_must_come_from_resolve_company_in_this_run(h):
    """A correct-looking id the model remembered is not accepted: only code identifies companies."""
    for name, extra in (("get_financials", {"metrics": ["revenue"]}), ("calculate_indicators", {"formulas": ["roe"]})):
        payload = error(h, name, {"company_id": EXMP, **extra})
        assert payload["kind"] == "unknown_company"
    assert h.provider.fetched == []


def test_ambiguous_candidates_are_not_usable_ids(h):
    _, payload = h.call("resolve_company", {"query": "Acme"})
    candidate = payload["candidates"][0]["company_id"]
    assert error(h, "get_financials", {"company_id": candidate, "metrics": ["revenue"]})["kind"] == "unknown_company"


def test_duplicate_call_is_not_run_again(h):
    cid = h.resolved()
    args = {"company_id": cid, "metrics": ["revenue"], "num_years": 3}
    first, _ = h.call("get_financials", args)
    assert first.status == "ok"
    payload = error(h, "get_financials", {"num_years": 3, "metrics": ["revenue"], "company_id": cid})  # same call
    assert payload["kind"] == "duplicate_call"
    assert error(h, "resolve_company", {"query": "EXMP"})["kind"] == "duplicate_call"
    assert len(h.provider.resolved) == 1


def test_default_arguments_count_as_the_same_call(h):
    cid = h.resolved()
    h.call("get_financials", {"company_id": cid, "metrics": ["revenue"]})
    assert error(h, "get_financials", {"company_id": cid, "metrics": ["revenue"], "num_years": 5,
                                       "fiscal_years": []})["kind"] == "duplicate_call"


def test_a_failed_call_may_be_retried(h):
    error(h, "get_financials", {"company_id": EXMP, "metrics": ["revenue"]})    # not resolved yet
    h.resolved()
    result, _ = h.call("get_financials", {"company_id": EXMP, "metrics": ["revenue"]})
    assert result.status == "ok"


def test_result_becomes_a_tool_message(h):
    result, _ = h.call("resolve_company", {"query": "EXMP"})
    message = result.to_message()
    assert (message.role, message.tool_call_id, message.content) == ("tool", "call_1", result.content)


# --- resolve_company ---------------------------------------------------------------------

def test_resolve_found(h):
    result, payload = h.call("resolve_company", {"query": "EXMP"})
    assert result.status == "ok"
    assert payload == {"status": "found",
                       "company": {"company_id": EXMP, "name": "Example Corp", "tickers": ["EXMP"]}}
    assert h.session.state.companies[EXMP].name == "Example Corp"


def test_resolve_ambiguous(h):
    result, payload = h.call("resolve_company", {"query": "Acme"})
    assert result.status == "ok" and payload["status"] == "ambiguous"
    assert [c["name"] for c in payload["candidates"]] == ["Acme United Corp", "Acme Widgets Holdings Inc"]
    assert h.session.state.companies == {}


def test_resolve_not_found(h):
    result, payload = h.call("resolve_company", {"query": "XYZQ"})
    assert result.status == "ok" and payload == {"status": "not_found", "query": "XYZQ"}
    # Every attempt is kept: the report must be able to say what was looked for and not found.
    assert [(r.query, r.status) for r in h.session.state.resolutions] == [("XYZQ", "not_found")]


# --- get_financials ----------------------------------------------------------------------

def test_get_financials(h):
    cid = h.resolved()
    result, payload = h.call("get_financials", {"company_id": cid, "metrics": ["revenue", "net_income"], "num_years": 3})
    assert result.status == "ok"
    assert payload["company"] == "Example Corp" and payload["fiscal_years"] == [2022, 2023, 2024]
    assert payload["metrics"]["revenue"] == [
        {"fy": 2022, "period_end": "2022-06-30", "display": "$1.20 billion"},
        {"fy": 2023, "period_end": "2023-06-30", "display": "$1.45 billion"},   # the restated value
        {"fy": 2024, "period_end": "2024-06-30", "display": "$1.80 billion"},
    ]
    assert payload["metrics"]["net_income"][-1]["display"] == "$270.00 million"
    assert payload["not_reported"] == [] and payload["missing_years"] == {}


def test_get_financials_for_named_years(h):
    cid = h.resolved()
    _, payload = h.call("get_financials", {"company_id": cid, "metrics": ["revenue"], "fiscal_years": [2024, 2021]})
    assert payload["fiscal_years"] == [2021, 2024]
    assert [r["fy"] for r in payload["metrics"]["revenue"]] == [2021, 2024]


def test_results_hold_display_strings_and_no_raw_values_or_sources(h):
    cid = h.resolved()
    result, _ = h.call("get_financials", {"company_id": cid, "metrics": ["revenue"], "num_years": 3})
    assert "1800000000" not in result.content and "0001234567-24" not in result.content
    assert '"S1"' not in result.content and "source" not in result.content


def test_unreported_metric_is_reported_as_missing_not_estimated(h):
    cid = h.resolved()
    result, payload = h.call("get_financials", {"company_id": cid, "metrics": ["revenue", "gross_profit"], "num_years": 2})
    assert result.status == "ok"
    assert payload["not_reported"] == ["gross_profit"] and "gross_profit" not in payload["metrics"]


def test_years_a_metric_lacks_are_listed(h):
    cid = h.resolved()
    _, payload = h.call("get_financials", {"company_id": cid, "metrics": ["revenue", "operating_income"], "num_years": 5})
    assert payload["fiscal_years"] == [2020, 2021, 2022, 2023, 2024]
    assert payload["missing_years"] == {"operating_income": [2020, 2021]}
    assert [r["fy"] for r in payload["metrics"]["operating_income"]] == [2022, 2023, 2024]


def test_company_without_financial_data(h):
    cid = h.resolved("AAPL")            # found in the ticker file; the fake provider has no facts for it
    assert cid == APPLE
    payload = error(h, "get_financials", {"company_id": cid, "metrics": ["revenue"]})
    assert payload["kind"] == "no_financial_data"


# --- calculate_indicators ----------------------------------------------------------------

def test_calculate_indicators(h):
    cid = h.resolved()
    result, payload = h.call("calculate_indicators", {"company_id": cid, "formulas": ["net_margin", "revenue_growth_yoy"],
                                                      "num_years": 2})
    assert result.status == "ok" and payload["fiscal_years"] == [2023, 2024]
    assert payload["indicators"]["net_margin"] == {
        "definition": "net_income / revenue",
        "values": [{"fy": 2023, "display": "12.41%"}, {"fy": 2024, "display": "15.00%"}],
    }
    assert payload["indicators"]["revenue_growth_yoy"]["values"][-1] == {"fy": 2024, "display": "24.14%"}
    assert h.provider.fetched == [["net_income", "revenue"]]     # the tool fetched its own inputs


def test_formula_with_a_missing_input_is_not_available(h):
    cid = h.resolved()
    _, payload = h.call("calculate_indicators", {"company_id": cid, "formulas": ["gross_margin", "roe"],
                                                 "fiscal_years": [2022]})
    assert payload["indicators"]["gross_margin"]["values"] == [
        {"fy": 2022, "not_available": "missing: gross_profit FY2022"}]
    assert payload["indicators"]["roe"]["values"] == [
        {"fy": 2022, "not_available": "missing: stockholders_equity FY2022"}]


def _series(metric, value):
    source = SourceRecord(provider="stub", company_id="1", company_name="Stub Co", form="10-K", accession="0000000001-24-000001",
                          filed=date(2024, 8, 1), url="https://example.com")
    return MetricSeries(metric=metric, status="ok", values=[MetricValue(
        fiscal_year=2024, period_start=None, period_end=date(2024, 6, 30), value=value, currency="USD",
        concept=f"stub:{metric}", source=source)])


class StubProvider:
    """One company with negative equity, so return on equity is not meaningful."""

    name = "stub"
    company = Company(source="stub", source_company_id="1", name="Stub Co", tickers=["STUB"])

    def resolve_company(self, query):
        return CompanyResolution(query=query, status="found", company=self.company)

    def get_annual_metrics(self, company, metrics):
        values = {"net_income": 50e6, "stockholders_equity": -200e6}
        return {m: _series(m, values[m]) for m in metrics}


def test_ratio_that_is_not_meaningful_is_not_calculated():
    h = Harness(StubProvider())
    cid = h.resolved("STUB")
    _, payload = h.call("calculate_indicators", {"company_id": cid, "formulas": ["roe"], "num_years": 1})
    (row,) = payload["indicators"]["roe"]["values"]
    assert row["fy"] == 2024 and "display" not in row and "denominator" in row["not_available"]


# --- infrastructure failures are run failures, never tool results --------------------------

class DownProvider(FakeProvider):
    def __init__(self, fail_on):
        self.fail_on = fail_on

    def resolve_company(self, query):
        if self.fail_on == "resolve":
            raise SourceUnavailable("HTTP 503 from sec.gov", url="https://www.sec.gov/x", status=503)
        return super().resolve_company(query)

    def get_annual_metrics(self, company, metrics):
        raise SourceUnavailable("HTTP 503 from data.sec.gov", url="https://data.sec.gov/x", status=503)


def test_source_outage_propagates_from_resolve_company():
    h = Harness(DownProvider("resolve"))
    with pytest.raises(SourceUnavailable):
        h.call("resolve_company", {"query": "EXMP"})


@pytest.mark.parametrize("name,extra", [("get_financials", {"metrics": ["revenue"]}),
                                        ("calculate_indicators", {"formulas": ["net_margin"]})])
def test_source_outage_propagates_from_data_tools(name, extra):
    h = Harness(DownProvider("data"))
    cid = h.resolved()
    with pytest.raises(SourceUnavailable):
        h.call(name, {"company_id": cid, **extra})
    # The failed call left nothing behind that a later call could mistake for data.
    assert h.session.state.series.get(cid, {}) == {}


# --- session -----------------------------------------------------------------------------

def test_series_are_fetched_once_per_run(h):
    cid = h.resolved()
    h.call("get_financials", {"company_id": cid, "metrics": ["revenue", "net_income"], "num_years": 3})
    h.call("calculate_indicators", {"company_id": cid, "formulas": ["net_margin", "roe"], "num_years": 3})
    h.call("get_financials", {"company_id": cid, "metrics": ["revenue"], "num_years": 1})
    assert h.provider.fetched == [["revenue", "net_income"], ["stockholders_equity"]]


def test_session_keeps_every_value_with_its_source(h):
    """Tool results omit sources on purpose; the session must not. Citations are assigned from it later."""
    cid = h.resolved()
    h.call("get_financials", {"company_id": cid, "metrics": ["revenue"], "num_years": 1})
    values = h.session.state.series[cid]["revenue"].values
    assert [v.fiscal_year for v in values] == [2019, 2020, 2021, 2022, 2023, 2024]   # the full series, not the slice
    assert values[-1].value == 1800e6 and values[-1].source.accession == "0001234567-24-000010"
    assert values[-2].source.accession == "0001234567-24-000010"                     # FY2023 as restated


# --- the tools and the Phase 1 workflow agree --------------------------------------------

def _old_select_years(plan_, series):
    """The Phase 1 rule exactly as it was in ResearchWorkflow._select_years before the extraction."""
    if plan_.fiscal_years:
        return sorted(set(plan_.fiscal_years))
    primary = [series[m] for m in plan_.metrics if m in series and series[m].status == "ok"]
    pool = primary or [s for s in series.values() if s.status == "ok"]
    available = sorted({v.fiscal_year for s in pool for v in s.values})
    return available[-plan_.num_years:]


@pytest.mark.parametrize("overrides", [
    {},
    {"num_years": 1},
    {"num_years": 10},
    {"fiscal_years": [2024, 2022, 2022]},
    {"metrics": ["gross_profit"], "formulas": ["gross_margin"]},          # primary metric not reported
    {"metrics": [], "formulas": ["roe"], "num_years": 5},                 # years come from the formula inputs
    {"metrics": ["operating_income", "revenue"], "formulas": [], "num_years": 4},
])
def test_year_selection_is_unchanged_by_the_extraction(overrides):
    from fra.agent.schemas import ResearchPlan
    from fra.analysis import formulas as fx

    p = ResearchPlan(**plan(**overrides))
    needed = list(dict.fromkeys([*p.metrics, *sorted(fx.required_metrics(p.formulas))]))
    series = FakeProvider().get_annual_metrics(FakeProvider().resolve_company("EXMP").company, needed)
    expected = _old_select_years(p, series)
    assert ResearchWorkflow._select_years(p, series) == expected
    assert select_years(p.metrics, series, p.num_years, p.fiscal_years) == expected


def _without(rows, *keys):
    return [{k: v for k, v in row.items() if k not in keys} for row in rows]


def test_tools_show_the_same_years_and_display_strings_as_the_workflow(tmp_path, h):
    result, _ = run(tmp_path, [plan(), GOOD_REPORT])     # revenue, net_income, net_margin over 3 years
    (company,) = writer_payload(result.data, "en")["companies"]

    cid = h.resolved()
    _, financials = h.call("get_financials", {"company_id": cid, "metrics": ["revenue", "net_income"], "num_years": 3})
    _, indicators = h.call("calculate_indicators", {"company_id": cid, "formulas": ["net_margin"], "num_years": 3})

    assert financials["fiscal_years"] == indicators["fiscal_years"] == company["fiscal_years"]
    for metric in ("revenue", "net_income"):
        assert financials["metrics"][metric] == _without(company["metrics"][metric]["values"], "source")
    assert indicators["indicators"]["net_margin"]["values"] == _without(
        company["indicators"]["net_margin"]["values"], "sources")
    assert indicators["indicators"]["net_margin"]["definition"] == company["indicators"]["net_margin"]["definition"]


def test_growth_and_unavailable_indicators_match_the_workflow(tmp_path, h):
    answers = [plan(metrics=["revenue"], formulas=["revenue_growth_yoy", "gross_margin"], num_years=4), GOOD_REPORT, GOOD_REPORT]
    result, _ = run(tmp_path, answers)
    (company,) = writer_payload(result.data, "en")["companies"]

    cid = h.resolved()
    _, payload = h.call("calculate_indicators", {"company_id": cid, "formulas": ["revenue_growth_yoy", "gross_margin"],
                                                 "fiscal_years": company["fiscal_years"]})
    for name in ("revenue_growth_yoy", "gross_margin"):
        assert payload["indicators"][name]["values"] == _without(company["indicators"][name]["values"], "sources")
