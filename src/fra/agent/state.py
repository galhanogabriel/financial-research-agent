"""The agent's research state, and its adapter to the Phase 1 contract (Phase 2, step 3).

In workflow mode a `ResearchPlan` says up front what to fetch, and `execute` fetches it.
In agent mode there is no plan: the model asks for one thing at a time through the tools.
`ResearchState` is what code remembers of that work:

    resolve_company("Apple")                 -> state.resolutions, state.companies
    get_financials(id, [revenue], 5 years)   -> state.series (full series, with their filings)
                                                state.requests (who asked for what, which years)

`adapt` then turns the state into the same `(ResearchPlan, ResearchData)` pair that
`execute` produces, so the writer, validator, renderer and evals read exactly what they
read today.

Three things to keep apart:

- `series` is a CACHE of what the source returned. It can hold more than the research
  (all years of a metric; series fetched by a call that was then rejected).
- `requests` is the research: only calls that succeeded. `adapt` reads the cache only
  through the log, so nothing enters the report unless an accepted call asked for it.
- The final data is wider than what was asked for, exactly as in Phase 1: every
  requested metric and formula is shown for every visible year of its company, formula
  inputs are included, and the year before is kept for growth formulas. `requested_cells`
  gives the narrower set, so the difference can always be computed.

Nothing here holds a figure the model wrote, a tool result, or a message. Indicators are
not stored at all: `adapt` computes them again with `fx.compute`, the one calculation path.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, Field

from fra.agent.assembly import (
    ambiguous_limitation,
    assemble_company,
    assign_sources,
    no_data_limitation,
    not_found_limitation,
    out_of_scope_limitation,
)
from fra.agent.schemas import MAX_COMPANIES, MAX_YEARS, CompanyData, ResearchData, ResearchPlan
from fra.analysis import formulas as fx
from fra.data.provider import Company, CompanyResolution, MetricSeries
from fra.errors import FraError


class ResearchLimitError(FraError):
    """A request would take the research past a fixed limit. The tools report it to the model."""

    def __init__(self, kind: str, detail: str):
        super().__init__(detail)
        self.kind = kind
        self.detail = detail


class DataRequest(BaseModel):
    """One successful data-tool call: what was asked for, and which fiscal years it selected."""

    tool: Literal["get_financials", "calculate_indicators"]
    call_id: str
    company_id: str
    metrics: list[str] = []
    formulas: list[str] = []
    fiscal_years: list[int]


class ResearchState(BaseModel):
    companies: dict[str, Company] = Field(default_factory=dict)                 # found in this run, by id
    resolutions: list[CompanyResolution] = Field(default_factory=list)          # every attempt, in order
    series: dict[str, dict[str, MetricSeries]] = Field(default_factory=dict)    # cache: full series with sources
    without_data: list[str] = Field(default_factory=list)                       # found, but the source has no figures
    requests: list[DataRequest] = Field(default_factory=list)                   # successful data calls, in order

    def visible_years(self, company_id: str) -> list[int]:
        """The fiscal years shown for a company: the union of what its accepted calls selected."""
        return sorted({y for r in self.requests if r.company_id == company_id for y in r.fiscal_years})

    def check_company_limit(self, company_id: str) -> None:
        """Called before any data is fetched, so a fourth company costs no request to the source."""
        covered = list(dict.fromkeys(r.company_id for r in self.requests))
        if company_id not in covered and len(covered) >= MAX_COMPANIES:
            names = ", ".join(self.companies[c].name for c in covered)
            raise ResearchLimitError(
                "company_limit",
                f"This run already covers {MAX_COMPANIES} companies ({names}), which is the maximum. "
                f"No data was retrieved for {self.companies[company_id].name}.",
            )

    def record(self, request: DataRequest) -> None:
        """Accept a successful call into the research, or refuse it whole. Never truncates."""
        self.check_company_limit(request.company_id)
        already = self.visible_years(request.company_id)
        combined = sorted({*already, *request.fiscal_years})
        if len(combined) > MAX_YEARS:
            raise ResearchLimitError(
                "year_limit",
                f"This call would show {len(combined)} fiscal years for {self.companies[request.company_id].name}; "
                f"the maximum is {MAX_YEARS}. Already selected: {_fy_list(already) or 'none'}. "
                "Nothing from this call was kept; ask for years within the limit.",
            )
        self.requests.append(request)


def _fy_list(years: Sequence[int]) -> str:
    return ", ".join(f"FY{y}" for y in years)


def requested_cells(state: ResearchState) -> set[tuple[str, str, int]]:
    """Requested coverage: every (company_id, metric or formula, fiscal year) an accepted call asked for.

    The final data covers more (see the module docstring). Comparing the two shows which
    values reach the writer without the loop model having asked for them.
    """
    return {(r.company_id, name, year)
            for r in state.requests for name in (*r.metrics, *r.formulas) for year in r.fiscal_years}


def adapt(state: ResearchState, *, interpretation: str, is_advice_request: bool,
          out_of_scope_parts: Sequence[str]) -> tuple[ResearchPlan, ResearchData]:
    """The state as the Phase 1 pair. Deterministic: the same state always gives the same pair.

    `interpretation`, `is_advice_request` and `out_of_scope_parts` are judgements about the
    question, which no tool call records. They are passed in; this function does not infer them.
    """
    limitations = [out_of_scope_limitation(p) for p in out_of_scope_parts]
    companies: list[CompanyData] = []
    queries: list[str] = []
    handled: set[str] = set()

    # Walk the resolution attempts in order, as `execute` walks `plan.companies`.
    for position, resolution in enumerate(state.resolutions):
        if resolution.status == "ambiguous":
            if not _settled_later(state, position):
                limitations.append(ambiguous_limitation(resolution))
            continue
        if resolution.status == "not_found" or resolution.company is None:
            limitations.append(not_found_limitation(resolution.query))
            continue

        company = resolution.company
        company_id = company.source_company_id
        if company_id in handled:           # the same company found again under another name
            continue
        handled.add(company_id)

        requests = [r for r in state.requests if r.company_id == company_id]
        if not requests:
            if company_id in state.without_data:
                limitations.append(no_data_limitation(company))
            continue

        metrics = list(dict.fromkeys(m for r in requests for m in r.metrics))
        formulas = list(dict.fromkeys(f for r in requests for f in r.formulas))
        needed = list(dict.fromkeys([*metrics, *sorted(fx.required_metrics(formulas))]))
        series = {name: state.series[company_id][name] for name in needed}   # only what the log names
        data, notes = assemble_company(company, series, metrics=metrics, formulas=formulas,
                                       years=state.visible_years(company_id))
        companies.append(data)
        queries.append(resolution.query)
        limitations += notes

    sources, source_facts = assign_sources(companies)
    plan = ResearchPlan(
        interpretation=interpretation,
        companies=queries,
        metrics=list(dict.fromkeys(m for r in state.requests for m in r.metrics)),
        formulas=list(dict.fromkeys(f for r in state.requests for f in r.formulas)),
        # One plan cannot hold a year set per company. These two summarise; CompanyData.fiscal_years is exact.
        num_years=max((len(c.fiscal_years) for c in companies), default=1),
        fiscal_years=sorted({y for c in companies for y in c.fiscal_years}),
        is_advice_request=is_advice_request,
        out_of_scope_parts=list(out_of_scope_parts),
    )
    data = ResearchData(resolutions=list(state.resolutions), companies=companies, sources=sources,
                        source_facts=source_facts, limitations=limitations)
    return plan, data


def _settled_later(state: ResearchState, position: int) -> bool:
    """Was this ambiguous attempt followed by finding, and using, one of its own candidates?

    The only link code can verify: the provider itself listed that company as a candidate
    for the query. A "not found" query has no candidates, so it is never treated as settled.
    """
    candidates = {c.source_company_id for c in state.resolutions[position].candidates}
    reported = {r.company_id for r in state.requests} | set(state.without_data)
    return any(later.status == "found" and later.company is not None
               and later.company.source_company_id in candidates & reported
               for later in state.resolutions[position + 1:])
