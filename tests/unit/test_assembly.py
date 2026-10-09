"""The per-company assembly shared by the workflow and the agent (Phase 2, step 3).

`fra.agent.assembly` was extracted from `ResearchWorkflow.execute`. The proof that the
extraction changed nothing does not rest on the new code agreeing with itself: this file
holds a FROZEN COPY of `execute` and its helpers as they were before the extraction
(commit dcabc63), and compares the two on one-company, two-company and no-company plans.
The golden replays (tests/regression) are the second, independent check on real data.
"""

import json

import pytest

from fra.agent.assembly import assemble_company
from fra.agent.schemas import CompanyData, ResearchData, ResearchPlan
from fra.agent.workflow import ResearchWorkflow
from fra.analysis import formulas as fx
from fra.data.edgar.provider import extract_annual_metrics
from fra.errors import NotFound
from fra.trace import RunTrace
from tests.conftest import FILED, build_example_companyfacts
from tests.integration.test_workflow import FakeProvider, plan

EXMP = "0001234567"
ACME = "0000000111"


# --- a second company, so that two companies can have different fiscal years --------------

def acme_companyfacts() -> dict:
    """The fixture's figures under Acme United's own filing IDs, without the FY2024 10-K.

    Its latest fiscal year is therefore FY2023 (and FY2023 revenue is the un-restated 1,500).
    """
    facts = json.loads(json.dumps(build_example_companyfacts()).replace("0001234567-", "0000000111-"))
    facts["cik"], facts["entityName"] = 111, "Acme United Corp"
    for namespace in facts["facts"].values():
        for tag in namespace.values():
            for unit, rows in tag["units"].items():
                tag["units"][unit] = [r for r in rows if r["filed"] != FILED[2024]]
    return facts


class TwoCompanyProvider(FakeProvider):
    def get_annual_metrics(self, company, metrics):
        if company.source_company_id == ACME:
            return extract_annual_metrics(acme_companyfacts(), company, metrics)
        return super().get_annual_metrics(company, metrics)


class AnyCompanyProvider(FakeProvider):
    """Every company in the ticker file has (the fixture's) data. For the company limit."""

    def get_annual_metrics(self, company, metrics):
        return extract_annual_metrics(build_example_companyfacts(), company, metrics)


# --- Phase 1 `execute`, frozen as of commit dcabc63 (trace events removed) ----------------

def _old_only_years(series, years):
    return series.model_copy(update={"values": [v for v in series.values if v.fiscal_year in years]})


def _old_limitations_for(name, plan_, series, computed, years):
    notes = []
    for metric, s in series.items():
        if s.status == "not_reported":
            notes.append(f"{name}: {metric} not found in SEC data (tags tried: {', '.join(s.concepts_tried)}).")
        else:
            missing = [y for y in years if y not in {v.fiscal_year for v in s.values}]
            if missing and metric in plan_.metrics:
                notes.append(f"{name}: {metric} not available for FY{', FY'.join(map(str, missing))}.")
    for fname, fs in computed.items():
        for fv in fs.values:
            if fv.status != "ok":
                notes.append(f"{name}: {fname} FY{fv.fiscal_year} not calculated ({fv.note}).")
    return notes


def _old_assign_sources(companies):
    records, facts, order = {}, {}, []
    for c in companies:
        values = [v for s in c.metrics.values() for v in s.values]
        for v in sorted(values, key=lambda v: (v.source.filed, v.source.accession)):
            acc = v.source.accession
            if acc not in records:
                records[acc] = v.source
                order.append(acc)
                facts[acc] = []
            label = f"{v.concept} FY{v.fiscal_year}"
            if label not in facts[acc]:
                facts[acc].append(label)
    ids = {acc: f"S{i}" for i, acc in enumerate(order, start=1)}
    return ({ids[a]: records[a] for a in order}, {ids[a]: facts[a] for a in order})


def old_execute(provider, plan_: ResearchPlan) -> ResearchData:
    limitations = [f"Not covered by this version: {p}" for p in plan_.out_of_scope_parts]
    needed = list(dict.fromkeys([*plan_.metrics, *sorted(fx.required_metrics(plan_.formulas))]))
    resolutions = []
    companies = []
    for query in plan_.companies:
        resolution = provider.resolve_company(query)
        resolutions.append(resolution)
        if resolution.status == "ambiguous":
            names = "; ".join(f"{c.name} ({', '.join(c.tickers)})" for c in resolution.candidates)
            limitations.append(f'"{query}" matches several companies ({names}). Ask again using the ticker.')
            continue
        if resolution.status == "not_found" or resolution.company is None:
            limitations.append(f'"{query}" was not found among SEC-registered companies.')
            continue
        company = resolution.company
        try:
            series = provider.get_annual_metrics(company, needed) if needed else {}
        except NotFound:
            limitations.append(f"{company.name}: no XBRL financial data is available from the SEC.")
            continue
        if plan_.fiscal_years:
            years = sorted(set(plan_.fiscal_years))
        else:
            primary = [series[m] for m in plan_.metrics if m in series and series[m].status == "ok"]
            pool = primary or [s for s in series.values() if s.status == "ok"]
            years = sorted({v.fiscal_year for s in pool for v in s.values})[-plan_.num_years:]
        computed = {name: fx.compute(name, series, years) for name in plan_.formulas}
        keep = set(years)
        if any(fx.FORMULAS[n].uses_prior_year for n in plan_.formulas):
            keep |= {y - 1 for y in years}
        companies.append(CompanyData(company=company, fiscal_years=years,
                                     metrics={name: _old_only_years(s, keep) for name, s in series.items()},
                                     formulas=computed))
        limitations += _old_limitations_for(company.name, plan_, series, computed, years)
    sources, source_facts = _old_assign_sources(companies)
    return ResearchData(resolutions=resolutions, companies=companies, sources=sources,
                        source_facts=source_facts, limitations=limitations)


# --- the workflow after the extraction equals the frozen copy -----------------------------

PLANS = [
    {},
    {"num_years": 1},
    {"num_years": 10},
    {"fiscal_years": [2024, 2022, 2022]},
    {"metrics": ["gross_profit"], "formulas": ["gross_margin"]},                       # metric not reported
    {"metrics": [], "formulas": ["roe"], "num_years": 5},                              # years from formula inputs
    {"metrics": ["operating_income", "revenue"], "formulas": [], "num_years": 4},      # a metric lacking years
    {"metrics": ["revenue"], "formulas": ["revenue_growth_yoy", "gross_margin"], "num_years": 4},   # prior year kept
    {"metrics": ["revenue", "net_income"], "formulas": ["revenue_growth_yoy", "net_income_growth_yoy", "roe"],
     "num_years": 6},
    {"metrics": ["revenue", "total_assets", "cash"], "formulas": ["free_cash_flow", "current_ratio", "debt_to_equity"]},
    {"companies": ["EXMP", "ACU"]},                                                     # different fiscal years
    {"companies": ["ACU", "EXMP"], "formulas": ["revenue_growth_yoy", "net_margin"], "num_years": 2},
    {"companies": ["EXMP", "ACU"], "fiscal_years": [2021, 2024]},
    {"companies": ["XYZQ"]},                                                            # not found
    {"companies": ["Acme"]},                                                            # ambiguous
    {"companies": ["AAPL"]},                                                            # found, no data
    {"companies": ["Acme", "EXMP", "XYZQ"], "out_of_scope_parts": ["the share price", "analyst views"]},
    {"companies": []},
    {"metrics": [], "formulas": []},
]


@pytest.mark.parametrize("overrides", PLANS, ids=range(len(PLANS)))
def test_workflow_execute_is_unchanged_by_the_extraction(tmp_path, overrides):
    p = ResearchPlan(**plan(**overrides))
    workflow = ResearchWorkflow(provider=TwoCompanyProvider(), llm=None, trace=RunTrace(tmp_path, label="t"))
    assert workflow.execute(p).model_dump(mode="json") == old_execute(TwoCompanyProvider(), p).model_dump(mode="json")


def test_the_two_fixture_companies_have_different_fiscal_years():
    """Guards the fixture itself: without this the multi-company cases above would prove less."""
    data = old_execute(TwoCompanyProvider(), ResearchPlan(**plan(companies=["EXMP", "ACU"])))
    assert [(c.company.source_company_id, c.fiscal_years) for c in data.companies] == [
        (EXMP, [2022, 2023, 2024]), (ACME, [2021, 2022, 2023])]


# --- assemble_company, against values written out by hand ---------------------------------

def _fixture_series(names):
    company = FakeProvider().resolve_company("EXMP").company
    return company, FakeProvider().get_annual_metrics(company, names)


def test_prior_year_is_kept_as_an_input_but_is_not_a_visible_year():
    company, series = _fixture_series(["revenue", "net_income"])
    data, notes = assemble_company(company, series, metrics=["revenue", "net_income"],
                                   formulas=["revenue_growth_yoy"], years=[2023, 2024])
    assert data.fiscal_years == [2023, 2024]
    # FY2022 stays, for EVERY metric (Phase 1 behaviour), so the growth input keeps its value and filing.
    assert [v.fiscal_year for v in data.metrics["revenue"].values] == [2022, 2023, 2024]
    assert [v.fiscal_year for v in data.metrics["net_income"].values] == [2022, 2023, 2024]
    growth = {v.fiscal_year: v for v in data.formulas["revenue_growth_yoy"].values}
    assert growth[2023].value == pytest.approx(1450 / 1200 - 1)
    assert [(i.metric, i.fiscal_year, i.value) for i in growth[2023].inputs] == [
        ("revenue", 2023, 1450e6), ("revenue", 2022, 1200e6)]
    assert notes == []


def test_without_a_growth_formula_no_prior_year_is_kept():
    company, series = _fixture_series(["revenue", "net_income"])
    data, _ = assemble_company(company, series, metrics=["revenue"], formulas=["net_margin"], years=[2023, 2024])
    assert [v.fiscal_year for v in data.metrics["revenue"].values] == [2023, 2024]
    assert [round(v.value, 6) for v in data.formulas["net_margin"].values] == [round(180 / 1450, 6), 0.15]


def test_limitations_report_gaps_only_for_metrics_that_were_asked_for():
    company, series = _fixture_series(["revenue", "gross_profit", "stockholders_equity", "net_income"])
    _, notes = assemble_company(company, series, metrics=["revenue", "gross_profit"], formulas=["roe"],
                                years=[2022, 2024])
    assert notes == [
        "Example Corp: gross_profit not found in SEC data (tags tried: us-gaap:GrossProfit).",
        # stockholders_equity lacks FY2022 too, but it is only a formula input: the formula line reports it
        "Example Corp: roe FY2022 not calculated (missing: stockholders_equity FY2022).",
    ]
