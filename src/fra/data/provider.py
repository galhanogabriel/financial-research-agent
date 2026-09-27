"""The data-provider interface and its source-neutral types (ADR-0002).

The workflow only talks to `FinancialDataProvider`. EDGAR is the only implementation
in the MVP; a CVM provider for Brazilian companies would be a second implementation
of the same interface, returning the same types.

Design note: the *metric vocabulary* ("revenue", "net_income", …) is shared by all
providers. Each provider owns the mapping from that vocabulary to its own concepts
(XBRL tags for EDGAR, account codes for CVM).
"""

from __future__ import annotations

from datetime import date
from typing import Literal, Protocol

from pydantic import BaseModel


class MetricDefinition(BaseModel):
    name: str
    label_en: str
    label_pt: str
    kind: Literal["duration", "instant"]  # flow over a period (revenue) vs. balance at a date (assets)
    unit: Literal["currency"]
    description: str


# The shared vocabulary. Adding a metric here means every provider must map it.
METRICS: dict[str, MetricDefinition] = {
    m.name: m
    for m in [
        MetricDefinition(name="revenue", label_en="Revenue", label_pt="Receita", kind="duration", unit="currency",
                         description="Total revenue / net sales for the fiscal year."),
        MetricDefinition(name="gross_profit", label_en="Gross profit", label_pt="Lucro bruto", kind="duration",
                         unit="currency", description="Revenue minus cost of revenue."),
        MetricDefinition(name="operating_income", label_en="Operating income", label_pt="Lucro operacional",
                         kind="duration", unit="currency", description="Income from operations (EBIT-like)."),
        MetricDefinition(name="net_income", label_en="Net income", label_pt="Lucro líquido", kind="duration",
                         unit="currency", description="Net income attributable to the parent company."),
        MetricDefinition(name="operating_cash_flow", label_en="Operating cash flow",
                         label_pt="Fluxo de caixa operacional", kind="duration", unit="currency",
                         description="Net cash provided by operating activities."),
        MetricDefinition(name="capex", label_en="Capital expenditures", label_pt="Investimentos (capex)",
                         kind="duration", unit="currency",
                         description="Cash paid for property, plant and equipment."),
        MetricDefinition(name="total_assets", label_en="Total assets", label_pt="Ativo total", kind="instant",
                         unit="currency", description="Total assets at fiscal year end."),
        MetricDefinition(name="total_liabilities", label_en="Total liabilities", label_pt="Passivo total",
                         kind="instant", unit="currency", description="Total liabilities at fiscal year end."),
        MetricDefinition(name="stockholders_equity", label_en="Stockholders' equity",
                         label_pt="Patrimônio líquido", kind="instant", unit="currency",
                         description="Equity attributable to the parent at fiscal year end."),
        MetricDefinition(name="current_assets", label_en="Current assets", label_pt="Ativo circulante",
                         kind="instant", unit="currency", description="Current assets at fiscal year end."),
        MetricDefinition(name="current_liabilities", label_en="Current liabilities", label_pt="Passivo circulante",
                         kind="instant", unit="currency", description="Current liabilities at fiscal year end."),
        MetricDefinition(name="long_term_debt", label_en="Long-term debt", label_pt="Dívida de longo prazo",
                         kind="instant", unit="currency", description="Long-term debt, non-current portion."),
        MetricDefinition(name="cash", label_en="Cash and equivalents", label_pt="Caixa e equivalentes",
                         kind="instant", unit="currency", description="Cash and cash equivalents at year end."),
    ]
}


class Company(BaseModel):
    source: str               # which provider identified it, e.g. "sec_edgar"
    source_company_id: str    # CIK for EDGAR (10 digits), CVM code for a future CVM provider
    name: str
    tickers: list[str] = []


class CompanyResolution(BaseModel):
    query: str
    status: Literal["found", "ambiguous", "not_found"]
    company: Company | None = None
    candidates: list[Company] = []


class SourceRecord(BaseModel):
    """Where a value came from: enough to find and check it in the original filing."""

    provider: str
    company_id: str
    company_name: str
    form: str            # e.g. "10-K"
    accession: str       # the SEC's unique filing ID, e.g. "0000320193-24-000123"
    filed: date
    url: str             # link to the filing index page


class MetricValue(BaseModel):
    fiscal_year: int
    period_start: date | None  # None for instant (balance-sheet) values
    period_end: date
    value: float
    currency: str
    concept: str          # provider concept used, e.g. "us-gaap:Revenues"
    source: SourceRecord


class MetricSeries(BaseModel):
    metric: str
    status: Literal["ok", "not_reported"]
    values: list[MetricValue] = []
    concepts_tried: list[str] = []
    detail: str | None = None


class FinancialDataProvider(Protocol):
    """What the workflow needs from any financial data source."""

    name: str

    def resolve_company(self, query: str) -> CompanyResolution:
        """Turn a company name or ticker into an identified company (or say why not)."""
        ...

    def get_annual_metrics(self, company: Company, metrics: list[str]) -> dict[str, MetricSeries]:
        """Return all available annual values for each requested metric, with sources."""
        ...
