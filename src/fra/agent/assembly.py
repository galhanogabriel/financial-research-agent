"""Turning fetched series into the final data of one company. Shared by both modes.

The workflow (`ResearchWorkflow.execute`) and the agent (`fra.agent.state.adapt`) differ in
how they decide WHAT to show: a plan written up front, or a log of tool calls. Once the
metrics, formulas and fiscal years are known, what happens next is the same, and it lives
here so that it cannot drift apart:

- indicators are computed by the formula registry (`fx.compute`), the only calculation path;
- the year before each visible year is kept when a growth formula used it, so that input
  keeps its value and its filing is cited;
- gaps become limitations, never estimates;
- filings get their citation IDs (S1, S2, …) once, at the end.

Everything here is a pure function: no provider, no LLM, no trace.
"""

from __future__ import annotations

from collections.abc import Sequence

from fra.agent.schemas import CompanyData
from fra.analysis import formulas as fx
from fra.data.provider import Company, CompanyResolution, MetricSeries, SourceRecord


def assemble_company(company: Company, series: dict[str, MetricSeries], *, metrics: Sequence[str],
                     formulas: Sequence[str], years: list[int]) -> tuple[CompanyData, list[str]]:
    """One company's final data and its limitations.

    `series` holds the full series of every metric needed (those asked for and the formula
    inputs). `years` are the visible fiscal years: the table columns.
    """
    computed = {name: fx.compute(name, series, years) for name in formulas}
    # Keep the previous year too when a growth formula used it, so its source is cited.
    keep = set(years)
    if any(fx.FORMULAS[n].uses_prior_year for n in formulas):
        keep |= {y - 1 for y in years}
    data = CompanyData(
        company=company,
        fiscal_years=years,
        metrics={name: _only_years(s, keep) for name, s in series.items()},
        formulas=computed,
    )
    return data, _limitations_for(company.name, metrics, series, computed, years)


def _only_years(series: MetricSeries, years: set[int]) -> MetricSeries:
    return series.model_copy(update={"values": [v for v in series.values if v.fiscal_year in years]})


def _limitations_for(name: str, metrics: Sequence[str], series: dict[str, MetricSeries],
                     computed: dict[str, fx.FormulaSeries], years: list[int]) -> list[str]:
    notes = []
    for metric, s in series.items():
        if s.status == "not_reported":
            notes.append(f"{name}: {metric} not found in SEC data (tags tried: {', '.join(s.concepts_tried)}).")
        else:
            missing = [y for y in years if y not in {v.fiscal_year for v in s.values}]
            if missing and metric in metrics:
                notes.append(f"{name}: {metric} not available for FY{', FY'.join(map(str, missing))}.")
    for fname, fs in computed.items():
        for fv in fs.values:
            if fv.status != "ok":
                notes.append(f"{name}: {fname} FY{fv.fiscal_year} not calculated ({fv.note}).")
    return notes


def assign_sources(companies: list[CompanyData]) -> tuple[dict[str, SourceRecord], dict[str, list[str]]]:
    """Give each filing used a short ID (S1, S2, …): per company, oldest filing first."""
    records: dict[str, SourceRecord] = {}
    facts: dict[str, list[str]] = {}
    order: list[str] = []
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


# --- limitations that are not about one company's figures (one wording for both modes) ----

def out_of_scope_limitation(part: str) -> str:
    return f"Not covered by this version: {part}"


def ambiguous_limitation(resolution: CompanyResolution) -> str:
    names = "; ".join(f"{c.name} ({', '.join(c.tickers)})" for c in resolution.candidates)
    return f'"{resolution.query}" matches several companies ({names}). Ask again using the ticker.'


def not_found_limitation(query: str) -> str:
    return f'"{query}" was not found among SEC-registered companies.'


def no_data_limitation(company: Company) -> str:
    return f"{company.name}: no XBRL financial data is available from the SEC."
