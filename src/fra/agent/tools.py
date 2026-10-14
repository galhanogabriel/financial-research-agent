"""The tool registry and the three data tools of the agent (Phase 2, step 2).

A tool is a named operation the model may ask for. The model chooses WHICH operation and
with which names (a company as text, metrics and formulas from closed lists, how many
years). Everything else is decided here and in the code these tools wrap:

    model:  {"name": "get_financials", "arguments": "{\"company_id\": ..., \"metrics\": [\"revenue\"]}"}
    registry.execute:  known tool? -> valid JSON? -> valid arguments (pydantic)? -> not a repeat?
    handler:           calls the same provider, formula registry and formatters as Phase 1
    result:            compact JSON text for the model, e.g. {"fy": 2025, "display": "$416.16 billion"}

Division of responsibility:
- The registry owns tool lookup, JSON parsing, argument validation, duplicate detection and
  the wording of errors the model can recover from.
- Company resolution, data retrieval, normalisation, formulas and number formatting stay
  where they were (`fra.data`, `fra.analysis`, `fra.report.format`). Handlers only call them.

Two rules that are structural, not just instructions to the model:
- No argument can carry a financial figure: the only numbers accepted are a count of years
  and fiscal years, and unknown fields are rejected.
- A `company_id` is accepted only if `resolve_company` returned it as found in this run.

Failures come in two kinds. A request the model got wrong comes back as a result with
`"status": "error"`, so the model can correct itself. A failure of the outside world (the
SEC is down, a timeout) is raised as a typed error and ends the run: an error message
must never be mistaken for data.

Results carry no source IDs on purpose. Every value keeps its `SourceRecord` in the
session's `ResearchState`; citations are numbered once, at the end, by the same code as in
Phase 1. A data call that succeeds is recorded there as a `DataRequest`; one that fails or is
refused leaves no record, so it cannot reach the report (`fra.agent.state`).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from fra.agent.schemas import MAX_YEARS, FormulaName, MetricName
from fra.analysis import formulas as fx
from fra.agent.state import DataRequest, ResearchLimitError, ResearchState
from fra.analysis.years import select_years
from fra.data.provider import METRICS, Company, FinancialDataProvider, MetricSeries
from fra.errors import NotFound
from fra.llm.types import Message, ToolCall, ToolSpec
from fra.report.format import format_currency, format_formula_value

DISPLAY_LANG = "en"   # what the loop model reads; the report's language is applied later, by writer and renderer
MAX_DETAIL = 600      # error text is resent on every later model call, so it is kept short


class ToolRequestError(Exception):
    """The model asked for something that cannot be done as asked. Becomes an error result, never a crash."""

    def __init__(self, kind: str, detail: str):
        super().__init__(detail)
        self.kind = kind
        self.detail = detail


# ----------------------------------------------------------------------------------------
# Session: what the tools work with during one run
# ----------------------------------------------------------------------------------------

@dataclass
class ToolSession:
    """What the tools work with during one run.

    `state` is the research itself (`fra.agent.state`): what was resolved, fetched and asked
    for. `provider` and `seen_calls` are only needed while the tools are running.
    """

    provider: FinancialDataProvider
    state: ResearchState = field(default_factory=ResearchState)
    seen_calls: set[str] = field(default_factory=set)

    def company(self, company_id: str) -> Company:
        company = self.state.companies.get(company_id)
        if company is None:
            raise ToolRequestError(
                "unknown_company",
                f"company_id {company_id!r} was not returned as found by resolve_company in this run. "
                "Call resolve_company with the company's name or ticker first.",
            )
        return company

    def metrics(self, company: Company, names: list[str]) -> dict[str, MetricSeries]:
        """Series for these metrics, asking the provider only for those not fetched yet in this run."""
        self.state.check_company_limit(company.source_company_id)   # before the source is asked for anything
        have = self.state.series.get(company.source_company_id, {})
        missing = [n for n in names if n not in have]
        if missing:
            try:
                fetched = self.provider.get_annual_metrics(company, missing)
            except NotFound as exc:  # the company exists but has no structured financial data
                if company.source_company_id not in self.state.without_data:
                    self.state.without_data.append(company.source_company_id)   # a fact the report must state
                raise ToolRequestError("no_financial_data", f"{company.name}: no financial data is available "
                                                            f"from {self.provider.name}.") from exc
            have = self.state.series.setdefault(company.source_company_id, {})
            have.update(fetched)
        return {n: have[n] for n in names}


# ----------------------------------------------------------------------------------------
# The three tools: arguments (what the model may say) and handlers (thin wrappers)
# ----------------------------------------------------------------------------------------

class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid")   # a field we did not define is an error, not ignored


class ResolveCompanyArgs(_Args):
    query: str = Field(min_length=1, max_length=100, description="Company name or ticker as the user wrote it.")


class GetFinancialsArgs(_Args):
    company_id: str = Field(description="The company_id returned by resolve_company.")
    metrics: list[MetricName] = Field(min_length=1, max_length=len(METRICS), description="Reported figures to retrieve.")
    num_years: int = Field(default=5, ge=1, le=MAX_YEARS, description="How many of the most recent fiscal years.")
    fiscal_years: list[int] = Field(default_factory=list, max_length=MAX_YEARS,
                                    description="Specific fiscal years. If given, num_years is ignored.")


class CalculateIndicatorsArgs(_Args):
    company_id: str = Field(description="The company_id returned by resolve_company.")
    formulas: list[FormulaName] = Field(min_length=1, max_length=len(fx.FORMULAS), description="Indicators to calculate.")
    num_years: int = Field(default=5, ge=1, le=MAX_YEARS, description="How many of the most recent fiscal years.")
    fiscal_years: list[int] = Field(default_factory=list, max_length=MAX_YEARS,
                                    description="Specific fiscal years. If given, num_years is ignored.")


def _company_view(company: Company) -> dict[str, Any]:
    return {"company_id": company.source_company_id, "name": company.name, "tickers": company.tickers}


def resolve_company(args: ResolveCompanyArgs, session: ToolSession, call_id: str) -> dict[str, Any]:
    resolution = session.provider.resolve_company(args.query)
    session.state.resolutions.append(resolution)
    if resolution.status == "found" and resolution.company is not None:
        session.state.companies[resolution.company.source_company_id] = resolution.company
        return {"status": "found", "company": _company_view(resolution.company)}
    if resolution.status == "ambiguous":
        return {"status": "ambiguous", "candidates": [_company_view(c) for c in resolution.candidates]}
    return {"status": "not_found", "query": args.query}


def get_financials(args: GetFinancialsArgs, session: ToolSession, call_id: str) -> dict[str, Any]:
    company = session.company(args.company_id)
    series = session.metrics(company, list(args.metrics))
    years = select_years(args.metrics, series, args.num_years, args.fiscal_years)
    metrics: dict[str, list[dict[str, Any]]] = {}
    missing_years: dict[str, list[int]] = {}
    for name, s in series.items():
        if s.status != "ok":
            continue
        by_year = {v.fiscal_year: v for v in s.values}
        metrics[name] = [{"fy": y, "period_end": str(by_year[y].period_end),
                          "display": format_currency(by_year[y].value, by_year[y].currency, DISPLAY_LANG)}
                         for y in years if y in by_year]
        absent = [y for y in years if y not in by_year]
        if absent:
            missing_years[name] = absent
    # Last step: only a call that got this far becomes part of the research (or is refused whole).
    session.state.record(DataRequest(tool="get_financials", call_id=call_id, company_id=args.company_id,
                                     metrics=list(args.metrics), fiscal_years=years))
    return {"status": "ok", "company": company.name, "fiscal_years": years, "metrics": metrics,
            "not_reported": [name for name, s in series.items() if s.status != "ok"],
            "missing_years": missing_years}


def calculate_indicators(args: CalculateIndicatorsArgs, session: ToolSession, call_id: str) -> dict[str, Any]:
    company = session.company(args.company_id)
    inputs = session.metrics(company, sorted(fx.required_metrics(list(args.formulas))))
    years = select_years([], inputs, args.num_years, args.fiscal_years)
    indicators: dict[str, dict[str, Any]] = {}
    for name in args.formulas:
        formula = fx.FORMULAS[name]
        rows = []
        for fv in fx.compute(name, inputs, years).values:
            if fv.status == "ok" and fv.value is not None:
                # "USD" as in the writer payload: the data layer is USD-only until Phase 3.
                rows.append({"fy": fv.fiscal_year,
                             "display": format_formula_value(fv.value, formula.display, "USD", DISPLAY_LANG)})
            else:
                rows.append({"fy": fv.fiscal_year, "not_available": fv.note})
        indicators[name] = {"definition": formula.definition_en, "values": rows}
    # The values above are for the loop model only and are not stored: the final data computes
    # them again from the same series with the same function (fra.agent.state.adapt).
    session.state.record(DataRequest(tool="calculate_indicators", call_id=call_id, company_id=args.company_id,
                                     formulas=list(args.formulas), fiscal_years=years))
    return {"status": "ok", "company": company.name, "fiscal_years": years, "indicators": indicators}


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    args_model: type[BaseModel]
    handler: Callable[[Any, ToolSession, str], dict[str, Any]]


DATA_TOOLS: tuple[Tool, ...] = (
    Tool("resolve_company",
         "Identify a company from its name or ticker. Returns the company with its company_id, or a list of "
         "candidates if the name is ambiguous, or not_found. Other tools need the company_id it returns.",
         ResolveCompanyArgs, resolve_company),
    Tool("get_financials",
         "Annual reported figures for one company from its official filings, as display strings per fiscal year. "
         "Reports which metrics the company does not report and which years are missing.",
         GetFinancialsArgs, get_financials),
    Tool("calculate_indicators",
         "Calculate indicators (margins, growth, ratios) for one company with fixed formulas. It fetches the "
         "figures it needs itself, so get_financials does not have to be called first.",
         CalculateIndicatorsArgs, calculate_indicators),
)


def tool_specs(tools: tuple[Tool, ...] = DATA_TOOLS) -> list[ToolSpec]:
    """What the model is shown. The schema is generated from the same class that validates the arguments."""
    return [ToolSpec(name=t.name, description=t.description, parameters=t.args_model.model_json_schema()) for t in tools]


# ----------------------------------------------------------------------------------------
# The registry
# ----------------------------------------------------------------------------------------

class ToolResult(BaseModel):
    call_id: str
    name: str
    status: Literal["ok", "error"]
    content: str            # JSON text, sent back to the model as the tool's answer

    def to_message(self) -> Message:
        return Message(role="tool", content=self.content, tool_call_id=self.call_id)


def parse_arguments[A: BaseModel](args_model: type[A], arguments: str) -> A:
    """The model's argument text as a validated object, or a `ToolRequestError` the model can act on.

    Shared with the loop's two control tools (`fra.agent.loop`), so that every tool the model
    is offered is checked the same way and refused in the same words.
    """
    try:
        raw = json.loads(arguments)
    except json.JSONDecodeError as exc:
        raise ToolRequestError("invalid_json", f"The arguments are not valid JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise ToolRequestError("invalid_json", "The arguments must be a JSON object.")
    try:
        return args_model.model_validate(raw)
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(map(str, e['loc'])) or 'arguments'}: {e['msg']}" for e in exc.errors())
        raise ToolRequestError("invalid_arguments", problems) from exc


def error_result(call: ToolCall, kind: str, detail: str) -> ToolResult:
    """A refusal in the form the model reads: `{"status":"error","kind":...,"detail":...}`."""
    payload = {"status": "error", "kind": kind, "detail": detail[:MAX_DETAIL]}
    return ToolResult(call_id=call.id, name=call.name, status="error",
                      content=json.dumps(payload, ensure_ascii=False, separators=(",", ":")))


class ToolRegistry:
    def __init__(self, session: ToolSession, tools: tuple[Tool, ...] = DATA_TOOLS):
        self.session = session
        self._tools = {t.name: t for t in tools}

    def specs(self) -> list[ToolSpec]:
        return tool_specs(tuple(self._tools.values()))

    def execute(self, call: ToolCall) -> ToolResult:
        """Run one tool call. Mistakes in the request become error results; outages are raised."""
        try:
            payload = self._run(call)
        except (ToolRequestError, ResearchLimitError) as exc:   # both carry a kind and a detail
            return error_result(call, exc.kind, exc.detail)
        content = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        return ToolResult(call_id=call.id, name=call.name, status="ok", content=content)

    def _run(self, call: ToolCall) -> dict[str, Any]:
        tool = self._tools.get(call.name)
        if tool is None:
            raise ToolRequestError("unknown_tool", f"No tool named {call.name!r}. Available: {', '.join(self._tools)}.")
        args = parse_arguments(tool.args_model, call.arguments)

        key = call.name + json.dumps(args.model_dump(), sort_keys=True)   # after validation, so defaults compare equal
        if key in self.session.seen_calls:
            raise ToolRequestError("duplicate_call", "This exact call was already made in this run. "
                                                     "Use the result you already have.")
        payload = tool.handler(args, self.session, call.id)
        self.session.seen_calls.add(key)   # only calls that ran: a rejected request may be corrected and retried
        return payload
