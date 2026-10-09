"""`ResearchState` and its adapter to the Phase 1 contract (Phase 2, step 3).

The tools write into a `ResearchState`; `adapt` turns it into the `(ResearchPlan,
ResearchData)` pair the writer, validator, renderer and evals already read.

Expected results come from three places that do not share the code under test:
- `old_execute`, the frozen pre-extraction copy of the Phase 1 execute step;
- the golden fixtures (real Apple data and the recorded expectations);
- figures written out by hand from the synthetic fixture.
"""

import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from fra import golden
from fra.agent.schemas import MAX_COMPANIES, MAX_YEARS, ResearchPlan, WrittenReport
from fra.agent.state import DataRequest, ResearchState, adapt, requested_cells
from fra.agent.validate import validate
from fra.agent.workflow import writer_payload
from fra.errors import (
    AuthError,
    InvalidRequest,
    NotFound,
    QuotaExhausted,
    RateLimited,
    RequestTimeout,
    SourceUnavailable,
)
from fra.report.i18n import t
from fra.report.render import RunMeta, render_markdown
from tests.integration.test_workflow import GOOD_REPORT, plan, run
from tests.unit.test_assembly import ACME, EXMP, AnyCompanyProvider, TwoCompanyProvider, old_execute
from tests.unit.test_tools import CountingProvider, Harness

APPLE = "0000320193"
GOLDEN = golden.golden_dirs(Path(__file__).parents[1] / "fixtures" / "golden")


class CountingTwo(CountingProvider, TwoCompanyProvider):
    pass


class CountingAny(CountingProvider, AnyCompanyProvider):
    pass


def adapted(h, **fields):
    base = {"interpretation": "What the user asked.", "is_advice_request": False, "out_of_scope_parts": []}
    return adapt(h.session.state, **{**base, **fields})


def dump(data):
    return data.model_dump(mode="json")


def ok(h, name, arguments):
    result, payload = h.call(name, arguments)
    assert result.status == "ok", payload
    return payload


def rejected(h, name, arguments, kind):
    result, payload = h.call(name, arguments)
    assert result.status == "error" and payload["kind"] == kind, payload
    return payload


def assembled_cells(data) -> set[tuple[str, str, int]]:
    """Every (company, metric or formula, fiscal year) the final data holds a value for."""
    cells = set()
    for c in data.companies:
        cid = c.company.source_company_id
        cells |= {(cid, name, v.fiscal_year) for name, s in c.metrics.items() for v in s.values}
        cells |= {(cid, name, v.fiscal_year) for name, fs in c.formulas.items() for v in fs.values
                  if v.value is not None}
    return cells


# --- the request log ---------------------------------------------------------------------

def test_successful_data_calls_are_logged_with_their_selected_years():
    h = Harness()
    cid = h.resolved()                                                                   # call_1
    ok(h, "get_financials", {"company_id": cid, "metrics": ["revenue", "net_income"], "num_years": 3})
    ok(h, "calculate_indicators", {"company_id": cid, "formulas": ["roe"], "fiscal_years": [2024, 2023]})
    assert h.session.state.requests == [
        DataRequest(tool="get_financials", call_id="call_2", company_id=EXMP,
                    metrics=["revenue", "net_income"], fiscal_years=[2022, 2023, 2024]),
        DataRequest(tool="calculate_indicators", call_id="call_3", company_id=EXMP,
                    formulas=["roe"], fiscal_years=[2023, 2024]),
    ]


def test_the_log_holds_requests_not_figures_or_messages():
    h = Harness()
    cid = h.resolved()
    ok(h, "get_financials", {"company_id": cid, "metrics": ["revenue"], "num_years": 1})
    (entry,) = h.session.state.requests
    assert set(entry.model_dump()) == {"tool", "call_id", "company_id", "metrics", "formulas", "fiscal_years"}


def test_failed_calls_leave_no_log_entry_and_no_output():
    h = Harness()
    cid = h.resolved()
    ok(h, "get_financials", {"company_id": cid, "metrics": ["revenue"], "num_years": 2})
    before_log, before = list(h.session.state.requests), dump(adapted(h)[1])

    rejected(h, "get_financials", {"company_id": cid, "metrics": ["ebitda"]}, "invalid_arguments")
    rejected(h, "get_financials", {"company_id": APPLE, "metrics": ["net_income"]}, "unknown_company")
    rejected(h, "get_financials", {"company_id": cid, "metrics": ["revenue"], "num_years": 2}, "duplicate_call")
    rejected(h, "calculate_indicators", {"company_id": cid, "formulas": ["roe"], "revenue": 1}, "invalid_arguments")
    rejected(h, "get_stock_price", {"company_id": cid}, "unknown_tool")
    rejected(h, "get_financials", '{"company_id": "', "invalid_json")

    assert h.session.state.requests == before_log
    plan_, data = adapted(h)
    assert dump(data) == before
    assert plan_.metrics == ["revenue"] and plan_.formulas == []


# --- one company: the adapter reproduces the Phase 1 execute step -------------------------

ONE_COMPANY = [
    {},
    {"num_years": 1},
    {"fiscal_years": [2022, 2024]},
    {"metrics": ["gross_profit"], "formulas": ["gross_margin"]},
    {"metrics": ["revenue"], "formulas": ["revenue_growth_yoy", "gross_margin"], "fiscal_years": [2021, 2022, 2023, 2024]},
    {"metrics": ["revenue", "net_income"], "formulas": ["revenue_growth_yoy", "roe"], "fiscal_years": [2023, 2024]},
    {"metrics": ["revenue", "total_assets"], "formulas": ["free_cash_flow", "current_ratio"], "fiscal_years": [2024]},
]


def drive(h, p: ResearchPlan):
    """Make the tool calls a model would make to carry out this plan."""
    for query in p.companies:
        _, resolved = h.call("resolve_company", {"query": query})
        if resolved["status"] != "found":
            continue
        years = {"fiscal_years": p.fiscal_years} if p.fiscal_years else {"num_years": p.num_years}
        cid = resolved["company"]["company_id"]
        if p.metrics:
            h.call("get_financials", {"company_id": cid, "metrics": p.metrics, **years})
        if p.formulas:
            h.call("calculate_indicators", {"company_id": cid, "formulas": p.formulas, **years})


@pytest.mark.parametrize("overrides", ONE_COMPANY, ids=range(len(ONE_COMPANY)))
def test_one_company_matches_the_frozen_phase_1_execute(overrides):
    asked = ResearchPlan(**plan(**overrides))
    h = Harness(CountingTwo())
    drive(h, asked)
    plan_, data = adapted(h, interpretation=asked.interpretation)

    assert dump(data) == dump(old_execute(TwoCompanyProvider(), asked))
    assert (plan_.companies, plan_.metrics, plan_.formulas) == (asked.companies, asked.metrics, asked.formulas)
    # The synthesised plan is self-consistent: Phase 1 would rebuild the same data from it.
    assert dump(old_execute(TwoCompanyProvider(), plan_)) == dump(data)


def test_writer_payload_is_the_same_as_in_workflow_mode(tmp_path):
    result, _ = run(tmp_path, [plan(), GOOD_REPORT])
    h = Harness()
    drive(h, result.plan)
    _, data = adapted(h)
    for lang in ("en", "pt"):
        assert writer_payload(data, lang) == writer_payload(result.data, lang)
    verdict = validate(WrittenReport(**GOOD_REPORT), data, "en")
    assert (verdict.ok, verdict.numbers_checked) == (result.validation.ok, result.validation.numbers_checked)


def test_sources_dates_and_ids_written_out_by_hand():
    """Provenance end to end: values, period dates, filing dates and the S-numbers."""
    h = Harness()
    drive(h, ResearchPlan(**plan()))            # revenue, net_income, net_margin, FY2022-FY2024
    _, data = adapted(h)
    (company,) = data.companies
    by_year = {v.fiscal_year: v for v in company.metrics["revenue"].values}
    assert (by_year[2023].value, by_year[2023].period_start, by_year[2023].period_end) == (
        1450e6, date(2022, 7, 1), date(2023, 6, 30))                                     # as restated
    assert by_year[2023].source.accession == "0001234567-24-000010" and by_year[2023].source.filed == date(2024, 8, 13)
    assert [(sid, s.accession, s.filed) for sid, s in data.sources.items()] == [
        ("S1", "0001234567-23-000010", date(2023, 8, 14)),
        ("S2", "0001234567-24-000010", date(2024, 8, 13)),
    ]
    assert data.source_facts["S1"] == ["us-gaap:NetIncomeLoss FY2022"]
    # every value is the provider's own object: same number, same dates, same filing
    full = TwoCompanyProvider().get_annual_metrics(company.company, ["revenue", "net_income"])
    for name, series in company.metrics.items():
        for value in series.values:
            assert value in full[name].values
    for fv in company.formulas["net_margin"].values:
        assert {i.accession for i in fv.inputs} <= {s.accession for s in data.sources.values()}


# --- golden fixtures: real data, expectations recorded from hand-checked runs --------------

@pytest.mark.parametrize("golden_dir", GOLDEN, ids=[p.name for p in GOLDEN])
def test_tools_and_adapter_reproduce_the_golden_runs(golden_dir):
    case = json.loads((golden_dir / "case.json").read_text(encoding="utf-8"))
    recorded_plan = ResearchPlan(**json.loads(case["answers"][0]))
    h = Harness(golden.GoldenProvider(golden_dir))
    drive(h, recorded_plan)
    _, data = adapted(h)

    validation = None
    if len(case["answers"]) > 1:
        validation = validate(WrittenReport(**json.loads(case["answers"][-1])), data, case["lang"])
    result = SimpleNamespace(data=data, validation=validation,
                             trace=SimpleNamespace(llm_calls=case["expected"]["llm_calls"]))   # no LLM here
    assert golden.compare(case["expected"], result) == []


# --- several year sets for one company (decision 1) ---------------------------------------

def test_visible_years_are_the_union_of_what_the_calls_selected():
    h = Harness()
    cid = h.resolved()
    ok(h, "get_financials", {"company_id": cid, "metrics": ["revenue"], "fiscal_years": [2022]})
    ok(h, "get_financials", {"company_id": cid, "metrics": ["net_income"], "fiscal_years": [2024]})
    plan_, data = adapted(h)
    assert data.companies[0].fiscal_years == [2022, 2024]
    assert (plan_.fiscal_years, plan_.num_years) == ([2022, 2024], 2)
    assert h.session.state.visible_years(cid) == [2022, 2024]


def test_assembled_coverage_is_wider_than_requested_coverage_and_says_how():
    """The final data is a rectangle (Phase 1 behaviour); the agent asked for less. Both are derivable."""
    h = Harness()
    cid = h.resolved()
    ok(h, "get_financials", {"company_id": cid, "metrics": ["revenue"], "fiscal_years": [2022]})
    ok(h, "calculate_indicators", {"company_id": cid, "formulas": ["net_margin", "revenue_growth_yoy"],
                                   "fiscal_years": [2024]})
    _, data = adapted(h)

    requested = requested_cells(h.session.state)
    assert requested == {(EXMP, "revenue", 2022), (EXMP, "net_margin", 2024), (EXMP, "revenue_growth_yoy", 2024)}
    assembled = assembled_cells(data)
    assert requested <= assembled
    assert assembled - requested == {
        # 1. the rectangle: each requested metric and formula for every visible year
        (EXMP, "revenue", 2024), (EXMP, "net_margin", 2022), (EXMP, "revenue_growth_yoy", 2022),
        # 2. formula inputs the agent never asked to see
        (EXMP, "net_income", 2022), (EXMP, "net_income", 2024),
        # 3. the prior years kept for the growth formula (not visible years)
        (EXMP, "revenue", 2021), (EXMP, "revenue", 2023), (EXMP, "net_income", 2021), (EXMP, "net_income", 2023),
    }
    # None of it came from anywhere but the provider and the formula registry.
    company = data.companies[0]
    full = TwoCompanyProvider().get_annual_metrics(company.company, ["revenue", "net_income"])
    assert all(v in full[name].values for name, s in company.metrics.items() for v in s.values)
    growth_2022 = next(v for v in company.formulas["revenue_growth_yoy"].values if v.fiscal_year == 2022)
    assert growth_2022.value == pytest.approx(1200 / 1000 - 1)
    assert [(i.fiscal_year, i.value, i.accession) for i in growth_2022.inputs] == [
        (2022, 1200e6, "0001234567-24-000010"), (2021, 1000e6, "0001234567-23-000010")]
    # ...and every value the agent WAS shown is the same value in the final payload.
    assert dump(data) == dump(old_execute(TwoCompanyProvider(), ResearchPlan(**plan(
        metrics=["revenue"], formulas=["net_margin", "revenue_growth_yoy"], fiscal_years=[2022, 2024]))))


def test_values_shown_to_the_agent_equal_the_final_payload():
    h = Harness()
    cid = h.resolved()
    shown_m = ok(h, "get_financials", {"company_id": cid, "metrics": ["revenue", "operating_income"], "num_years": 2})
    shown_f = ok(h, "calculate_indicators", {"company_id": cid, "formulas": ["revenue_growth_yoy", "roe"],
                                             "fiscal_years": [2021, 2024]})
    _, data = adapted(h)
    (company,) = writer_payload(data, "en")["companies"]
    assert company["fiscal_years"] == [2021, 2023, 2024]
    for name, rows in shown_m["metrics"].items():
        final = {r["fy"]: r for r in company["metrics"][name]["values"]}
        for row in rows:
            assert {k: final[row["fy"]][k] for k in row} == row
    for name, block in shown_f["indicators"].items():
        final = {r["fy"]: r for r in company["indicators"][name]["values"]}
        for row in block["values"]:
            assert {k: final[row["fy"]][k] for k in row} == row


def test_prior_year_of_a_growth_formula_is_not_a_visible_year():
    h = Harness()
    cid = h.resolved()
    ok(h, "calculate_indicators", {"company_id": cid, "formulas": ["revenue_growth_yoy"], "fiscal_years": [2023, 2024]})
    plan_, data = adapted(h)
    company = data.companies[0]
    assert company.fiscal_years == plan_.fiscal_years == [2023, 2024]
    assert [v.fiscal_year for v in company.metrics["revenue"].values] == [2022, 2023, 2024]   # kept as an input
    assert "FY2022" not in render(plan_, data).split("## Sources")[0].split("## Data")[1]     # not a column


def test_a_prior_year_that_was_asked_for_is_visible():
    h = Harness()
    cid = h.resolved()
    ok(h, "calculate_indicators", {"company_id": cid, "formulas": ["revenue_growth_yoy"], "fiscal_years": [2023, 2024]})
    ok(h, "get_financials", {"company_id": cid, "metrics": ["revenue"], "fiscal_years": [2022]})
    plan_, data = adapted(h)
    assert data.companies[0].fiscal_years == plan_.fiscal_years == [2022, 2023, 2024]
    assert "FY2022" in render(plan_, data).split("## Sources")[0].split("## Data")[1]


# --- the year limit (decision 3) ----------------------------------------------------------

def test_an_eleventh_visible_year_is_rejected_and_nothing_of_the_call_is_kept():
    h = Harness()
    cid = h.resolved()
    ten = list(range(2015, 2025))
    # The growth formula keeps FY2014 as an input: that does not count towards the ten.
    ok(h, "calculate_indicators", {"company_id": cid, "formulas": ["revenue_growth_yoy"], "fiscal_years": ten})
    assert len(ten) == MAX_YEARS
    before = dump(adapted(h)[1])

    payload = rejected(h, "get_financials", {"company_id": cid, "metrics": ["net_income"], "fiscal_years": [2014, 2024]},
                       "year_limit")
    assert "10" in payload["detail"] and "FY2015" in payload["detail"]
    # The rejected call did fetch net_income into the cache...
    assert "net_income" in h.session.state.series[cid]
    # ...but the cache is not the research: output, plan and log are untouched, and no year was truncated in.
    plan_, data = adapted(h)
    assert dump(data) == before
    assert "net_income" not in data.companies[0].metrics and plan_.metrics == []
    assert data.companies[0].fiscal_years == ten and len(h.session.state.requests) == 1
    assert not any("net_income" in fact for facts in data.source_facts.values() for fact in facts)

    # A call that stays inside the ten years is still accepted, and the rejected one may be corrected.
    ok(h, "get_financials", {"company_id": cid, "metrics": ["net_income"], "fiscal_years": [2024]})
    assert adapted(h)[1].companies[0].fiscal_years == ten


def test_one_call_cannot_exceed_the_limit_and_num_years_stays_valid():
    h = Harness()
    cid = h.resolved()
    ok(h, "get_financials", {"company_id": cid, "metrics": ["revenue"], "num_years": 10})   # six years exist
    plan_, _ = adapted(h)
    assert (plan_.num_years, plan_.fiscal_years) == (6, [2019, 2020, 2021, 2022, 2023, 2024])


# --- the company limit (decision 2) -------------------------------------------------------

def test_a_fourth_company_is_rejected_without_touching_the_result():
    h = Harness(CountingAny())
    h.call("resolve_company", {"query": "Acme"})          # ambiguous: does not use up the limit
    h.call("resolve_company", {"query": "XYZQ"})          # not found: neither
    ids = [h.resolved(q) for q in ("EXMP", "AAPL", "GOOGL", "ACU")]   # resolving a fourth company is allowed
    for cid in ids[:3]:
        ok(h, "get_financials", {"company_id": cid, "metrics": ["revenue"], "num_years": 2})
    ok(h, "calculate_indicators", {"company_id": ids[0], "formulas": ["net_margin"], "num_years": 2})  # same company
    assert len(ids[:3]) == MAX_COMPANIES
    before, fetched = dump(adapted(h)[1]), list(h.provider.fetched)

    payload = rejected(h, "get_financials", {"company_id": ids[3], "metrics": ["revenue"]}, "company_limit")
    assert "Example Corp" in payload["detail"] and "Acme United Corp" in payload["detail"]
    rejected(h, "calculate_indicators", {"company_id": ids[3], "formulas": ["roe"]}, "company_limit")

    assert h.provider.fetched == fetched                  # the source was not even asked
    plan_, data = adapted(h)
    assert dump(data) == before
    assert [c.company.source_company_id for c in data.companies] == ids[:3]
    assert plan_.companies == ["EXMP", "AAPL", "GOOGL"]
    assert ids[3] not in h.session.state.series

    # The three accepted companies can still be researched further.
    ok(h, "get_financials", {"company_id": ids[1], "metrics": ["net_income"], "num_years": 2})


# --- several companies --------------------------------------------------------------------

def test_companies_with_different_fiscal_years_keep_their_own():
    asked = ResearchPlan(**plan(companies=["EXMP", "ACU"], formulas=["net_margin", "revenue_growth_yoy"]))
    h = Harness(CountingTwo())
    drive(h, asked)                                       # "the last 3 years" of each company
    plan_, data = adapted(h)

    assert [(c.company.source_company_id, c.fiscal_years) for c in data.companies] == [
        (EXMP, [2022, 2023, 2024]), (ACME, [2021, 2022, 2023])]
    assert dump(data) == dump(old_execute(TwoCompanyProvider(), asked))       # values, sources, limitations
    # One plan cannot hold two year sets. num_years: the most years shown for any one company;
    # fiscal_years: every year shown for at least one. The per-company truth is in the data.
    assert (plan_.num_years, plan_.fiscal_years) == (3, [2021, 2022, 2023, 2024])
    assert plan_.companies == ["EXMP", "ACU"]
    # Source numbering runs on across companies, each company's filings oldest first.
    assert [(sid, s.company_id, str(s.filed)) for sid, s in data.sources.items()] == [
        ("S1", EXMP, "2022-08-15"), ("S2", EXMP, "2023-08-14"), ("S3", EXMP, "2024-08-13"),
        ("S4", ACME, "2021-08-13"), ("S5", ACME, "2022-08-15"), ("S6", ACME, "2023-08-14")]
    # S4 is cited only for FY2020 revenue: the prior year kept for Acme's FY2021 growth, not a visible year.
    assert data.source_facts["S4"] == ["us-gaap:SalesRevenueNet FY2020"]
    acme = {v.fiscal_year: v.value for v in data.companies[1].metrics["revenue"].values}
    assert acme[2023] == 1500e6                                               # Acme's own figure, not restated
    payload = writer_payload(data, "en")
    assert [c["fiscal_years"] for c in payload["companies"]] == [[2022, 2023, 2024], [2021, 2022, 2023]]


def test_each_company_keeps_only_what_was_asked_about_it():
    h = Harness(CountingTwo())
    a, b = h.resolved("EXMP"), h.resolved("ACU")
    ok(h, "get_financials", {"company_id": a, "metrics": ["revenue"], "fiscal_years": [2024]})
    ok(h, "calculate_indicators", {"company_id": b, "formulas": ["net_margin"], "fiscal_years": [2022, 2023]})
    plan_, data = adapted(h)
    first, second = data.companies
    assert (list(first.metrics), list(first.formulas), first.fiscal_years) == (["revenue"], [], [2024])
    assert (list(second.metrics), list(second.formulas), second.fiscal_years) == (
        ["net_income", "revenue"], ["net_margin"], [2022, 2023])
    assert (plan_.metrics, plan_.formulas, plan_.num_years, plan_.fiscal_years) == (
        ["revenue"], ["net_margin"], 2, [2022, 2023, 2024])
    assert render(plan_, data)                                                # the renderer accepts it


def test_company_order_follows_resolution_not_the_order_of_data_calls():
    h = Harness(CountingTwo())
    a, b = h.resolved("EXMP"), h.resolved("ACU")
    ok(h, "get_financials", {"company_id": b, "metrics": ["revenue"], "num_years": 1})
    ok(h, "get_financials", {"company_id": a, "metrics": ["revenue"], "num_years": 1})
    plan_, data = adapted(h)
    assert [c.company.source_company_id for c in data.companies] == [a, b]
    assert plan_.companies == ["EXMP", "ACU"]


# --- resolutions and limitations (decision 4) ---------------------------------------------

def phase_1_limitations(**overrides):
    return old_execute(TwoCompanyProvider(), ResearchPlan(**plan(**overrides))).limitations


def test_unresolved_companies_are_reported_in_the_phase_1_words():
    h = Harness()
    h.call("resolve_company", {"query": "Acme"})
    h.call("resolve_company", {"query": "XYZQ"})
    plan_, data = adapted(h, out_of_scope_parts=["the share price"])
    assert data.limitations == phase_1_limitations(companies=["Acme", "XYZQ"], out_of_scope_parts=["the share price"])
    assert data.limitations[0] == "Not covered by this version: the share price"
    assert [(r.query, r.status) for r in data.resolutions] == [("Acme", "ambiguous"), ("XYZQ", "not_found")]
    assert data.companies == [] and data.sources == {} and plan_.companies == []


def test_an_ambiguity_settled_by_a_later_resolution_is_history_not_a_limitation():
    h = Harness(CountingTwo())
    _, first = h.call("resolve_company", {"query": "Acme"})
    assert ACME in [c["company_id"] for c in first["candidates"]]
    cid = h.resolved("ACU")                                # one of the candidates, found by ticker
    ok(h, "get_financials", {"company_id": cid, "metrics": ["revenue"], "num_years": 1})
    _, data = adapted(h)
    assert data.limitations == []
    assert [c.company.source_company_id for c in data.companies] == [ACME]
    # The attempt itself is kept, in order, for whoever audits the run.
    assert [(r.query, r.status) for r in data.resolutions] == [("Acme", "ambiguous"), ("ACU", "found")]


def test_an_ambiguity_is_not_settled_by_a_candidate_that_was_never_used():
    h = Harness(CountingTwo())
    h.call("resolve_company", {"query": "Acme"})
    h.resolved("ACU")                                      # found, but no data was ever requested for it
    _, data = adapted(h)
    assert data.limitations == phase_1_limitations(companies=["Acme"]) and data.companies == []


def test_an_ambiguity_is_not_settled_by_an_unrelated_or_earlier_company():
    h = Harness(CountingTwo())
    cid = h.resolved("EXMP")                               # not a candidate of "Acme"
    ok(h, "get_financials", {"company_id": cid, "metrics": ["revenue"], "num_years": 1})
    acme = h.resolved("ACU")                               # a candidate, but resolved BEFORE the ambiguous attempt
    ok(h, "get_financials", {"company_id": acme, "metrics": ["revenue"], "num_years": 1})
    h.call("resolve_company", {"query": "Acme"})
    _, data = adapted(h)
    assert data.limitations == phase_1_limitations(companies=["Acme"])


def test_a_query_that_was_not_found_stays_a_limitation_even_if_another_query_then_worked():
    """Code cannot know that "XYZQ" and "EXMP" meant the same company, so it does not guess."""
    h = Harness()
    h.call("resolve_company", {"query": "XYZQ"})
    cid = h.resolved("EXMP")
    ok(h, "get_financials", {"company_id": cid, "metrics": ["revenue"], "num_years": 1})
    _, data = adapted(h)
    assert data.limitations == ['"XYZQ" was not found among SEC-registered companies.']


def test_company_without_financial_data_is_a_limitation_not_a_company():
    h = Harness()                                          # FakeProvider: Apple resolves but has no data
    cid = h.resolved("AAPL")
    rejected(h, "get_financials", {"company_id": cid, "metrics": ["revenue"]}, "no_financial_data")
    rejected(h, "calculate_indicators", {"company_id": cid, "formulas": ["roe"]}, "no_financial_data")
    plan_, data = adapted(h)
    assert data.limitations == phase_1_limitations(companies=["AAPL"])
    assert data.limitations == ["Apple Inc.: no XBRL financial data is available from the SEC."]
    assert data.companies == [] and h.session.state.requests == [] and plan_.companies == []


def test_the_same_company_found_twice_appears_once():
    h = Harness()
    cid = h.resolved("EXMP")
    assert h.resolved("Example Corp") == cid
    ok(h, "get_financials", {"company_id": cid, "metrics": ["revenue"], "num_years": 1})
    plan_, data = adapted(h)
    assert len(data.companies) == 1 and plan_.companies == ["EXMP"] and len(data.resolutions) == 2


# --- the plan ----------------------------------------------------------------------------

def test_an_empty_state_still_gives_a_valid_plan_and_data():
    plan_, data = adapt(ResearchState(), interpretation="Largest decline in revenue, company not named.",
                        is_advice_request=False, out_of_scope_parts=[])
    assert ResearchPlan(**plan_.model_dump()) == plan_
    assert (plan_.companies, plan_.metrics, plan_.formulas, plan_.num_years, plan_.fiscal_years) == ([], [], [], 1, [])
    assert dump(data) == {"resolutions": [], "companies": [], "sources": {}, "source_facts": {}, "limitations": []}


def test_planner_only_fields_are_passed_through_not_inferred():
    h = Harness()
    cid = h.resolved()
    ok(h, "get_financials", {"company_id": cid, "metrics": ["revenue"], "num_years": 1})
    plan_, data = adapted(h, interpretation="Should I buy Example Corp?", is_advice_request=True,
                          out_of_scope_parts=["whether to buy"])
    assert (plan_.interpretation, plan_.is_advice_request, plan_.out_of_scope_parts) == (
        "Should I buy Example Corp?", True, ["whether to buy"])
    assert data.limitations == ["Not covered by this version: whether to buy"]
    assert f"> {t('en', 'advice_notice')}" in render(plan_, data)      # the renderer's fixed notice still appears


def test_plan_lists_metrics_and_formulas_in_the_order_first_asked_for():
    h = Harness()
    cid = h.resolved()
    ok(h, "calculate_indicators", {"company_id": cid, "formulas": ["roe", "net_margin"], "num_years": 1})
    ok(h, "get_financials", {"company_id": cid, "metrics": ["net_income", "revenue"], "num_years": 1})
    ok(h, "get_financials", {"company_id": cid, "metrics": ["revenue", "cash"], "num_years": 2})
    ok(h, "calculate_indicators", {"company_id": cid, "formulas": ["net_margin", "roa"], "num_years": 1})
    plan_, _ = adapted(h)
    assert plan_.metrics == ["net_income", "revenue", "cash"]
    assert plan_.formulas == ["roe", "net_margin", "roa"]


# --- `without_data` means "the source confirmed it has no figures", and nothing else -------

class FailingProvider(AnyCompanyProvider):
    """Serves the fixture, except that it raises `error` for one company or one metric."""

    def __init__(self, error, *, company_id=None, metric=None):
        self.error, self.company_id, self.metric = error, company_id, metric
        self.fetched: list[tuple[str, list[str]]] = []

    def get_annual_metrics(self, company, metrics):
        self.fetched.append((company.source_company_id, list(metrics)))
        if company.source_company_id == self.company_id or self.metric in metrics:
            raise self.error
        return super().get_annual_metrics(company, metrics)


OPERATIONAL = [SourceUnavailable("HTTP 503", status=503), RequestTimeout("timed out"), RateLimited("429", status=429),
               AuthError("HTTP 403", status=403), QuotaExhausted("quota"), InvalidRequest("HTTP 400", status=400)]


@pytest.mark.parametrize("failure", OPERATIONAL, ids=[type(e).__name__ for e in OPERATIONAL])
def test_an_operational_failure_is_never_recorded_as_absence_of_data(failure):
    h = Harness(FailingProvider(failure, company_id=APPLE))
    good, bad = h.resolved("EXMP"), h.resolved("AAPL")
    ok(h, "get_financials", {"company_id": good, "metrics": ["revenue"], "num_years": 2})
    before = dump(adapted(h)[1])

    for name, extra in (("get_financials", {"metrics": ["revenue"]}), ("calculate_indicators", {"formulas": ["roe"]})):
        with pytest.raises(type(failure)):                 # the run ends; it is not a tool result
            h.call(name, {"company_id": bad, **extra})

    assert h.session.state.without_data == []
    assert bad not in h.session.state.series and len(h.session.state.requests) == 1
    _, data = adapted(h)                                   # even if someone assembled the state anyway
    assert dump(data) == before
    assert not any("no XBRL financial data" in note for note in data.limitations)


def test_only_a_not_found_from_the_source_marks_a_company_as_without_data():
    h = Harness(FailingProvider(NotFound("HTTP 404", status=404), company_id=APPLE))
    good, bad = h.resolved("EXMP"), h.resolved("AAPL")
    ok(h, "get_financials", {"company_id": good, "metrics": ["revenue"], "num_years": 2})
    before = dump(adapted(h)[1])

    rejected(h, "get_financials", {"company_id": bad, "metrics": ["revenue"]}, "no_financial_data")
    rejected(h, "calculate_indicators", {"company_id": bad, "formulas": ["roe"]}, "no_financial_data")

    assert h.session.state.without_data == [bad]           # once, however often it was asked
    _, data = adapted(h)
    # The one intended effect of a failed call: a limitation line, in the Phase 1 words. Nothing else moves.
    assert data.limitations == ["Apple Inc.: no XBRL financial data is available from the SEC."]
    after = dump(data)
    assert {k: v for k, v in after.items() if k not in ("limitations", "resolutions")} == {
        k: v for k, v in before.items() if k not in ("limitations", "resolutions")}


def test_request_mistakes_and_limits_never_mark_a_company_as_without_data():
    # Every company would answer 404 for net_income, if it were ever asked.
    h = Harness(FailingProvider(NotFound("HTTP 404", status=404), metric="net_income"))
    ids = [h.resolved(q) for q in ("EXMP", "AAPL", "GOOGL", "ACU")]
    for cid in ids[:3]:
        ok(h, "get_financials", {"company_id": cid, "metrics": ["revenue"], "num_years": 2})
    ok(h, "get_financials", {"company_id": ids[0], "metrics": ["revenue"], "fiscal_years": list(range(2015, 2023))})
    assert len(h.session.state.visible_years(ids[0])) == MAX_YEARS       # FY2015-FY2024: the limit is reached
    asked = list(h.provider.fetched)

    rejected(h, "get_financials", {"company_id": ids[3], "metrics": ["net_income"]}, "company_limit")
    rejected(h, "get_financials", {"company_id": ids[0], "metrics": ["revenue"], "num_years": 2}, "duplicate_call")
    rejected(h, "get_financials", {"company_id": ids[0], "metrics": ["ebitda"]}, "invalid_arguments")
    rejected(h, "get_financials", {"company_id": "0000000999", "metrics": ["net_income"]}, "unknown_company")
    rejected(h, "get_financials", '{"company_id": "', "invalid_json")
    rejected(h, "get_financials", {"company_id": ids[0], "metrics": ["revenue"], "fiscal_years": [2012]}, "year_limit")

    assert h.provider.fetched == asked                     # none of them reached the source
    assert h.session.state.without_data == []
    assert not any("no XBRL" in note for note in adapted(h)[1].limitations)


def test_a_failed_fetch_for_a_company_already_in_the_research_changes_nothing():
    """Isolation: values, visible years, indicators and source IDs of accepted work stay as they were."""
    h = Harness(FailingProvider(SourceUnavailable("HTTP 503", status=503), metric="stockholders_equity"))
    cid = h.resolved("EXMP")
    ok(h, "get_financials", {"company_id": cid, "metrics": ["revenue", "net_income"], "num_years": 3})
    ok(h, "calculate_indicators", {"company_id": cid, "formulas": ["net_margin"], "num_years": 3})
    plan_before, before = adapted(h)

    with pytest.raises(SourceUnavailable):
        h.call("calculate_indicators", {"company_id": cid, "formulas": ["roe"], "num_years": 5})

    plan_after, after = adapted(h)
    assert dump(after) == dump(before) and plan_after == plan_before
    assert dump(after) == dump(old_execute(TwoCompanyProvider(), ResearchPlan(**plan())))   # and it is the Phase 1 result
    assert "roe" not in after.companies[0].formulas and h.session.state.without_data == []


def render(plan_, data) -> str:
    meta = RunMeta(model="none", input_tokens=0, output_tokens=0, cost_usd=None, generated="now")
    return render_markdown("A question", "en", plan_, data, None, None, meta)
