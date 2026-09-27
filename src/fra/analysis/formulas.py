"""The formula registry: every calculation the system can perform, by name.

Why a registry instead of letting the LLM write a formula:
- LLMs make arithmetic mistakes; Python doesn't.
- Many ratios have several accepted definitions (ROE on average or year-end equity?).
  Fixing ONE definition per name, and printing it in the report, makes results
  reproducible and explicit.
- The LLM can only choose names from this closed list, so nothing it writes is ever
  executed as code (no `eval`).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel

from fra.data.provider import MetricSeries


@dataclass(frozen=True)
class Formula:
    name: str
    label_en: str
    label_pt: str
    definition_en: str
    definition_pt: str
    unit: Literal["ratio", "currency"]   # ratios are displayed as percentages or multiples
    display: Literal["percent", "multiple", "currency"]
    inputs: tuple[str, ...]             # metric names used
    uses_prior_year: bool = False
    positive_denominator: bool = False  # e.g. ROE with negative equity is not meaningful
    compute: Callable[..., float] = lambda *a: 0.0


def _div(a: float, b: float) -> float:
    return a / b


FORMULAS: dict[str, Formula] = {
    f.name: f
    for f in [
        Formula("gross_margin", "Gross margin", "Margem bruta",
                "gross_profit / revenue", "lucro bruto / receita",
                "ratio", "percent", ("gross_profit", "revenue"), compute=_div),
        Formula("operating_margin", "Operating margin", "Margem operacional",
                "operating_income / revenue", "lucro operacional / receita",
                "ratio", "percent", ("operating_income", "revenue"), compute=_div),
        Formula("net_margin", "Net margin", "Margem líquida",
                "net_income / revenue", "lucro líquido / receita",
                "ratio", "percent", ("net_income", "revenue"), compute=_div),
        Formula("revenue_growth_yoy", "Revenue growth (YoY)", "Crescimento da receita (a/a)",
                "revenue(year) / revenue(previous year) − 1", "receita(ano) / receita(ano anterior) − 1",
                "ratio", "percent", ("revenue",), uses_prior_year=True, positive_denominator=True,
                compute=lambda cur, prev: cur / prev - 1),
        Formula("net_income_growth_yoy", "Net income growth (YoY)", "Crescimento do lucro líquido (a/a)",
                "net_income(year) / net_income(previous year) − 1",
                "lucro líquido(ano) / lucro líquido(ano anterior) − 1",
                "ratio", "percent", ("net_income",), uses_prior_year=True, positive_denominator=True,
                compute=lambda cur, prev: cur / prev - 1),
        Formula("current_ratio", "Current ratio", "Liquidez corrente",
                "current_assets / current_liabilities", "ativo circulante / passivo circulante",
                "ratio", "multiple", ("current_assets", "current_liabilities"), positive_denominator=True,
                compute=_div),
        Formula("debt_to_equity", "Debt to equity", "Dívida / patrimônio líquido",
                "long_term_debt (non-current) / stockholders_equity, both at year end",
                "dívida de longo prazo (não circulante) / patrimônio líquido, ambos no fim do ano",
                "ratio", "multiple", ("long_term_debt", "stockholders_equity"), positive_denominator=True,
                compute=_div),
        Formula("roe", "Return on equity (ROE)", "Retorno sobre o patrimônio (ROE)",
                "net_income / stockholders_equity at year end (not average equity)",
                "lucro líquido / patrimônio líquido no fim do ano (não a média)",
                "ratio", "percent", ("net_income", "stockholders_equity"), positive_denominator=True,
                compute=_div),
        Formula("roa", "Return on assets (ROA)", "Retorno sobre os ativos (ROA)",
                "net_income / total_assets at year end", "lucro líquido / ativo total no fim do ano",
                "ratio", "percent", ("net_income", "total_assets"), positive_denominator=True, compute=_div),
        Formula("free_cash_flow", "Free cash flow", "Fluxo de caixa livre",
                "operating_cash_flow − capex", "fluxo de caixa operacional − capex",
                "currency", "currency", ("operating_cash_flow", "capex"),
                compute=lambda ocf, capex: ocf - capex),
    ]
}


class FormulaInput(BaseModel):
    metric: str
    fiscal_year: int
    value: float
    accession: str


class FormulaValue(BaseModel):
    fiscal_year: int
    status: Literal["ok", "not_meaningful", "missing_input"]
    value: float | None = None
    inputs: list[FormulaInput] = []
    note: str | None = None


class FormulaSeries(BaseModel):
    formula: str
    definition: str
    display: str
    values: list[FormulaValue]


def required_metrics(formula_names: list[str]) -> set[str]:
    return {m for name in formula_names for m in FORMULAS[name].inputs}


def compute(formula_name: str, metrics: dict[str, MetricSeries], fiscal_years: list[int]) -> FormulaSeries:
    """Compute one formula for each requested fiscal year, recording the exact inputs used."""
    f = FORMULAS[formula_name]
    lookup = {
        name: {v.fiscal_year: v for v in series.values}
        for name, series in metrics.items()
    }
    results: list[FormulaValue] = []

    for fy in fiscal_years:
        if f.uses_prior_year:
            (metric,) = f.inputs
            needed = [(metric, fy), (metric, fy - 1)]
        else:
            needed = [(m, fy) for m in f.inputs]

        found = [lookup.get(m, {}).get(year) for m, year in needed]
        missing = [f"{m} FY{year}" for (m, year), v in zip(needed, found, strict=True) if v is None]
        if missing:
            results.append(FormulaValue(fiscal_year=fy, status="missing_input", note="missing: " + ", ".join(missing)))
            continue

        inputs = [
            FormulaInput(metric=m, fiscal_year=year, value=v.value, accession=v.source.accession)
            for (m, year), v in zip(needed, found, strict=True)
        ]
        args = [v.value for v in found]
        denominator = args[-1]
        if denominator == 0 or (f.positive_denominator and denominator < 0):
            results.append(FormulaValue(
                fiscal_year=fy, status="not_meaningful", inputs=inputs,
                note="denominator is zero or negative; the ratio would be misleading",
            ))
            continue
        results.append(FormulaValue(fiscal_year=fy, status="ok", value=f.compute(*args), inputs=inputs))

    return FormulaSeries(formula=formula_name, definition=f.definition_en, display=f.display, values=results)
