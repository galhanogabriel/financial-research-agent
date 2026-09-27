"""Data structures that cross the boundaries of the workflow.

- `ResearchPlan`: what the planner LLM must return. Metric and formula names are closed
  vocabularies (Literal types), so pydantic rejects anything the model invents.
- `ResearchData`: what the execute step (pure Python) produces.
- `WrittenReport`: what the writer LLM must return — prose only, citing source IDs.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from fra.analysis.formulas import FORMULAS, FormulaSeries
from fra.data.provider import METRICS, Company, CompanyResolution, MetricSeries, SourceRecord

MetricName = Literal[tuple(METRICS)]      # type: ignore[valid-type]
FormulaName = Literal[tuple(FORMULAS)]    # type: ignore[valid-type]

MAX_COMPANIES = 3
MAX_YEARS = 10


class ResearchPlan(BaseModel):
    """The planner's interpretation of the question."""

    interpretation: str = Field(description="One sentence restating what the user wants to know.")
    companies: list[str] = Field(
        max_length=MAX_COMPANIES,
        description="Companies as named in the question (name or ticker). Empty if none.",
    )
    metrics: list[MetricName] = Field(description="Reported figures to show.")
    formulas: list[FormulaName] = Field(description="Indicators to calculate.")
    num_years: int = Field(ge=1, le=MAX_YEARS, description="How many recent fiscal years to cover.")
    fiscal_years: list[int] = Field(
        default_factory=list,
        description="Specific fiscal years named in the question, if any; otherwise empty.",
    )
    is_advice_request: bool = Field(description="True if the user asks whether to buy/sell/hold or for a recommendation.")
    out_of_scope_parts: list[str] = Field(
        default_factory=list,
        description="Parts of the question that annual financial-statement data cannot answer.",
    )


class CompanyData(BaseModel):
    company: Company
    fiscal_years: list[int]
    metrics: dict[str, MetricSeries]
    formulas: dict[str, FormulaSeries]


class ResearchData(BaseModel):
    resolutions: list[CompanyResolution]
    companies: list[CompanyData]
    sources: dict[str, SourceRecord]          # "S1" -> the filing it refers to
    source_facts: dict[str, list[str]]        # "S1" -> ["us-gaap:Revenues FY2024", ...]
    limitations: list[str]

    def source_id_for(self, accession: str) -> str | None:
        for sid, src in self.sources.items():
            if src.accession == accession:
                return sid
        return None


class Finding(BaseModel):
    text: str = Field(description="One finding, 1-3 sentences. Copy numbers exactly from the data's 'display' values.")
    source_ids: list[str] = Field(description="IDs of the sources supporting this finding, e.g. [\"S1\", \"S3\"].")


class WrittenReport(BaseModel):
    title: str = Field(description="A short, neutral title without numbers.")
    summary: str = Field(description="2-4 sentences answering the question, in the requested language.")
    findings: list[Finding] = Field(description="3-8 findings, each with sources.")
