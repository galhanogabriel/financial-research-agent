from datetime import date

import pytest

from fra.agent.schemas import CompanyData, Finding, ResearchData, WrittenReport
from fra.agent.validate import parse_numbers, validate
from fra.analysis.formulas import FormulaSeries, FormulaValue
from fra.data.provider import Company, MetricSeries, MetricValue, SourceRecord

SRC = SourceRecord(provider="sec_edgar", company_id="0000320193", company_name="Apple Inc.", form="10-K",
                   accession="0000320193-24-000123", filed=date(2024, 11, 1), url="https://www.sec.gov/x")


@pytest.fixture
def data():
    revenue = MetricSeries(metric="revenue", status="ok", values=[
        MetricValue(fiscal_year=2024, period_start=date(2023, 10, 1), period_end=date(2024, 9, 28),
                    value=391_035_000_000, currency="USD", concept="us-gaap:X", source=SRC)])
    margin = FormulaSeries(formula="net_margin", definition="", display="percent",
                           values=[FormulaValue(fiscal_year=2024, status="ok", value=0.23971)])
    company = Company(source="sec_edgar", source_company_id="0000320193", name="Apple Inc.")
    return ResearchData(resolutions=[], companies=[CompanyData(company=company, fiscal_years=[2024],
                        metrics={"revenue": revenue}, formulas={"net_margin": margin})],
                        sources={"S1": SRC}, source_facts={}, limitations=[])


def report(*findings, summary="Summary without figures."):
    return WrittenReport(title="Apple overview", summary=summary, findings=list(findings))


def test_grounded_numbers_pass_in_english(data):
    r = report(Finding(text="Revenue was $391.04 billion in FY2024, with a net margin of 23.97% [S1].",
                       source_ids=["S1"]))
    result = validate(r, data, "en")
    assert result.ok, result.issues()
    assert result.numbers_checked == 2


def test_grounded_numbers_pass_in_portuguese(data):
    r = report(Finding(text="A receita foi de US$ 391,04 bilhões no ano fiscal de 2024, com margem líquida de 23,97%.",
                       source_ids=["S1"]))
    assert validate(r, data, "pt").ok


def test_rounded_mentions_are_accepted(data):
    r = report(Finding(text="Revenue was about $391 billion and net margin about 24%.", source_ids=["S1"]))
    assert validate(r, data, "en").ok


def test_invented_number_is_flagged(data):
    r = report(Finding(text="Revenue grew by $12.5 billion.", source_ids=["S1"]))
    result = validate(r, data, "en")
    assert not result.ok
    assert "12.5 billion" in result.ungrounded[0]


def test_miscopied_percentage_is_flagged(data):
    r = report(Finding(text="Net margin was 25.97%.", source_ids=["S1"]))
    assert not validate(r, data, "en").ok


def test_unknown_citation_is_flagged(data):
    r = report(Finding(text="Revenue was $391.04 billion.", source_ids=["S9"]))
    result = validate(r, data, "en")
    assert any("S9" in e for e in result.citation_errors)


def test_number_without_citation_is_flagged(data):
    r = report(Finding(text="Revenue was $391.04 billion.", source_ids=[]))
    assert any("cites no source" in e for e in validate(r, data, "en").citation_errors)


def test_numbers_in_summary_are_checked(data):
    r = report(Finding(text="No numbers here.", source_ids=["S1"]), summary="Revenue reached $400 billion.")
    assert not validate(r, data, "en").ok


def test_years_counts_and_labels_are_ignored():
    assert parse_numbers("In FY2024 and 2023, over 5 years, Q4, [S3]", "en") == []


def test_portuguese_thousands_separator():
    (m,) = parse_numbers("US$ 391.035.000.000", "pt")
    assert m.value == 391_035_000_000


def test_unknown_source_cited_in_the_summary_is_flagged(data):
    # Findings and the summary are checked by separate loops; this covers the summary one.
    result = validate(report(Finding(text="Revenue grew.", source_ids=["S1"]), summary="See [S9]."), data, "en")
    assert result.citation_errors == ["Summary cites unknown source: S9"]
    assert not result.ok
