"""Option B of docs/design/NUMBER-CHECKER-DATES.md: dates are recognised, checked against
the dates in the source data, and kept out of the financial-number check.

Written BEFORE the fix. Tests marked "(spec)" describe the new behaviour and are
expected to fail on the pre-fix checker; tests marked "(guard)" describe behaviour that
must stay true and already pass. All tests use only the public `validate()` result:
`ok`, `issues()`, `numbers_checked` and (new) `dates_checked`.

Source data used here (minimal, built to match the real baseline failures):
- Microsoft: fiscal year ending 2026-06-30, revenue $281.72 billion, operating margin 46.78%
- Alphabet:  fiscal year ending 2025-12-31, revenue $402.84 billion
- NVIDIA:    fiscal year ending 2025-01-26, revenue $130.50 billion
- Filing dates: 2026-07-30, 2026-02-04, 2025-02-26
None of the figures lies within rounding distance of 12, 13, 26, 29, 30, 31 or 45, so a
date fragment can never be "grounded" by accident.
"""

from datetime import date

import pytest

from fra.agent.schemas import CompanyData, Finding, ResearchData, WrittenReport
from fra.agent.validate import validate
from fra.analysis.formulas import FormulaSeries, FormulaValue
from fra.data.provider import Company, MetricSeries, MetricValue, SourceRecord

DATE_ISSUE = "Date not found in source data"
NUMBER_ISSUE = "Number not found in source data"


def _company(cik, name, fy_end, filed, revenue, margin=None, fy=2026):
    src = SourceRecord(provider="sec_edgar", company_id=cik, company_name=name, form="10-K",
                       accession=f"{cik}-00-000001", filed=filed, url="https://www.sec.gov/x")
    value = MetricValue(fiscal_year=fy, period_start=None, period_end=fy_end, value=revenue,
                        currency="USD", concept="us-gaap:Revenues", source=src)
    formulas = {}
    if margin is not None:
        formulas["operating_margin"] = FormulaSeries(
            formula="operating_margin", definition="", display="percent",
            values=[FormulaValue(fiscal_year=fy, status="ok", value=margin)])
    company = CompanyData(company=Company(source="sec_edgar", source_company_id=cik, name=name),
                          fiscal_years=[fy], metrics={"revenue": MetricSeries(metric="revenue", status="ok",
                                                                              values=[value])},
                          formulas=formulas)
    return company, src


@pytest.fixture
def data():
    msft, s1 = _company("0000789019", "Microsoft", date(2026, 6, 30), date(2026, 7, 30), 281_720_000_000, 0.4678)
    goog, s2 = _company("0001652044", "Alphabet", date(2025, 12, 31), date(2026, 2, 4), 402_840_000_000, fy=2025)
    nvda, s3 = _company("0001045810", "NVIDIA", date(2025, 1, 26), date(2025, 2, 26), 130_500_000_000, fy=2025)
    return ResearchData(resolutions=[], companies=[msft, goog, nvda],
                        sources={"S1": s1, "S2": s2, "S3": s3}, source_facts={}, limitations=[])


@pytest.fixture
def data_without_june_30():
    """Only December and January year ends: no source date falls on June 30."""
    goog, s2 = _company("0001652044", "Alphabet", date(2025, 12, 31), date(2026, 2, 4), 402_840_000_000, fy=2025)
    nvda, s3 = _company("0001045810", "NVIDIA", date(2025, 1, 26), date(2025, 2, 26), 130_500_000_000, fy=2025)
    return ResearchData(resolutions=[], companies=[goog, nvda], sources={"S2": s2, "S3": s3},
                        source_facts={}, limitations=[])


def check(text, data, lang="en", where="finding"):
    if where == "summary":
        r = WrittenReport(title="Report", summary=text, findings=[Finding(text="No figures.", source_ids=["S1"])])
    else:
        r = WrittenReport(title="Report", summary="No figures.",
                          findings=[Finding(text=text, source_ids=list(data.sources)[:1])])
    return validate(r, data, lang)


def number_issues(result):
    return [i for i in result.issues() if i.startswith(NUMBER_ISSUE)]


def date_issues(result):
    return [i for i in result.issues() if i.startswith(DATE_ISSUE)]


# --- 1. The exact real failures from Phase 1 baseline v1 (spec) ----------------------------

@pytest.mark.parametrize("text", [
    "Microsoft's fiscal year ended on 2026-06-30, while Alphabet's latest fiscal year ended on 2025-12-31.",
    "Microsoft achieved an operating margin of 46.78% for its fiscal year ending 2026-06-30.",
    "These metrics cover NVIDIA's liquidity and cash generation for the period ending 2025-01-26.",
])
def test_real_baseline_failures_now_pass(text, data):
    result = check(text, data, where="summary")
    assert result.ok, result.issues()


# --- 2. Recognised formats are accepted when the date is in the data (spec) ---------------

@pytest.mark.parametrize("text", [
    "Microsoft's fiscal year ended on 2026-06-30.",
    "Microsoft's fiscal year ended on June 30, 2026.",
    "Microsoft's fiscal year ended on Jun. 30, 2026.",
    "Microsoft's fiscal year ends on June 30.",
    "Microsoft's fiscal year ended on 30 June 2026.",
    "Microsoft's fiscal year ended on 06/30/2026.",
])
def test_english_date_formats(text, data):
    result = check(text, data)
    assert result.ok, result.issues()


@pytest.mark.parametrize("text", [
    "O exercício fiscal da Microsoft terminou em 30 de junho de 2026.",
    "O exercício fiscal da Microsoft termina em 30 de junho.",
    "O exercício fiscal da Microsoft terminou em 30/06/2026.",
    "O exercício fiscal da Microsoft terminou em 2026-06-30.",
])
def test_portuguese_date_formats(text, data):
    result = check(text, data, lang="pt")
    assert result.ok, result.issues()


# --- 3. Financial numbers next to dates are still checked ----------------------------------

def test_wrong_figure_after_a_date_still_fails(data):  # guard
    result = check("On 2026-06-30, revenue was $250.00 billion.", data)
    assert not result.ok
    assert any("250.00 billion" in i for i in number_issues(result))


def test_wrong_percentage_attached_to_a_date_fails(data):  # guard
    result = check("2026-06-30: 47.78%", data)
    assert not result.ok
    assert any("47.78%" in i for i in number_issues(result))


def test_correct_percentage_attached_to_a_date_passes(data):  # spec
    result = check("2026-06-30: 46.78%", data)
    assert result.ok, result.issues()


def test_correct_figure_after_a_date_passes(data):  # spec
    result = check("On 2026-06-30, revenue was $281.72 billion.", data)
    assert result.ok, result.issues()


@pytest.mark.parametrize("text, flagged", [
    ("Revenue was $31 billion.", "31 billion"),  # the checker quotes the number without "$"
    ("Operating margin was 30%.", "30%"),
    ("The ratio was 12.5.", "12.5"),
    ("Debt to equity was a ratio of 26.", "26"),
])
def test_day_sized_numbers_are_still_checked_as_numbers(text, flagged, data):  # guard
    result = check(text, data)
    assert not result.ok
    assert any(f'"{flagged}"' in i for i in number_issues(result)), result.issues()


# --- 4. Dates are grounded against the source data (spec) ---------------------------------

def test_valid_date_absent_from_data_is_a_date_issue(data):
    result = check("Microsoft's fiscal year ended on 2026-06-29.", data)
    assert not result.ok
    assert any("2026-06-29" in i for i in date_issues(result)), result.issues()
    assert number_issues(result) == []  # reported as a date, not as stray numbers


def test_day_and_month_without_year_must_match_a_source_date(data_without_june_30):
    result = check("Alphabet's fiscal year ends on June 30.", data_without_june_30)
    assert not result.ok
    assert any("June 30" in i for i in date_issues(result)), result.issues()


# --- 5. Fail safe: invalid or unrecognised "dates" are never silently accepted (guard) ------

@pytest.mark.parametrize("text", [
    "The fiscal year ended on June 31, 2026.",   # not a real calendar date
    "The fiscal year ended on 2025-13-01.",      # month 13
    "Results for fiscal 2025-26 are shown.",     # a year range, not a date
    "The split was 30/45.",                      # not a date in any supported format
])
def test_invalid_or_unrecognised_dates_are_not_accepted(text, data):
    result = check(text, data)
    assert not result.ok, f"silently accepted: {text!r}"
    assert date_issues(result) == []             # they fall through to the number checker
    assert number_issues(result)


# --- 6. Counting (spec) -------------------------------------------------------------------

def test_dates_do_not_count_as_numbers(data):
    result = check("Microsoft's fiscal year ended on 2026-06-30, with an operating margin of 46.78%.", data)
    assert result.ok, result.issues()
    assert result.numbers_checked == 1
    assert getattr(result, "dates_checked", None) == 1


def test_dates_are_counted_separately(data):
    result = check("Microsoft's fiscal year ended on 2026-06-30, while Alphabet's ended on 2025-12-31.", data)
    assert result.numbers_checked == 0
    assert getattr(result, "dates_checked", None) == 2
