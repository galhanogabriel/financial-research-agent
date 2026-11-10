from datetime import date

import pytest

from fra.data.edgar import normalize
from fra.data.edgar.provider import extract_annual_metrics
from fra.data.provider import Company
from fra.errors import SourceFormatError
from tests.conftest import ACCN, M, duration_fact, usd

COMPANY = Company(source="sec_edgar", source_company_id="0001234567", name="Example Corp", tickers=["EXMP"])


def values(series):
    return {v.fiscal_year: v.value / M for v in series.values}


def test_revenue_uses_tag_fallback_across_years(example_companyfacts):
    result = extract_annual_metrics(example_companyfacts, COMPANY, ["revenue"])["revenue"]
    assert result.status == "ok"
    # FY2019–2020 only exist under the old tag; FY2021+ under the new one
    assert values(result) == {2019: 800, 2020: 900, 2021: 1000, 2022: 1200, 2023: 1450, 2024: 1800}
    concepts = {v.fiscal_year: v.concept for v in result.values}
    assert concepts[2020] == "us-gaap:SalesRevenueNet"
    assert concepts[2024] == "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax"


def test_restated_value_from_latest_filing_wins(example_companyfacts):
    result = extract_annual_metrics(example_companyfacts, COMPANY, ["revenue"])["revenue"]
    fy2023 = next(v for v in result.values if v.fiscal_year == 2023)
    assert fy2023.value == 1450 * M
    assert fy2023.source.accession == ACCN[2024]  # the restating filing is cited


def test_quarterly_facts_are_excluded(example_companyfacts):
    result = extract_annual_metrics(example_companyfacts, COMPANY, ["revenue"])["revenue"]
    assert 400 * M not in [v.value for v in result.values]
    assert 500 * M not in [v.value for v in result.values]


def test_fiscal_year_label_comes_from_period_not_filing(example_companyfacts):
    # FY2022 revenue appears in the FY2022, FY2023 and FY2024 10-Ks with fy=2022/2023/2024
    result = extract_annual_metrics(example_companyfacts, COMPANY, ["revenue"])["revenue"]
    fy2022 = next(v for v in result.values if v.fiscal_year == 2022)
    assert fy2022.period_end == date(2022, 6, 30)


def test_instant_values_only_at_fiscal_year_end(example_companyfacts):
    result = extract_annual_metrics(example_companyfacts, COMPANY, ["total_assets"])["total_assets"]
    assert values(result) == {2022: 5000, 2023: 5500, 2024: 6000}
    assert all(v.period_start is None for v in result.values)


def test_missing_metric_is_reported_not_guessed(example_companyfacts):
    result = extract_annual_metrics(example_companyfacts, COMPANY, ["gross_profit"])["gross_profit"]
    assert result.status == "not_reported"
    assert result.values == []
    assert "us-gaap:GrossProfit" in result.concepts_tried


def test_source_url_points_to_filing_index(example_companyfacts):
    result = extract_annual_metrics(example_companyfacts, COMPANY, ["net_income"])["net_income"]
    src = result.values[-1].source
    assert src.url == "https://www.sec.gov/Archives/edgar/data/1234567/000123456724000010/0001234567-24-000010-index.htm"
    assert src.form == "10-K"


def test_dedupe_keeps_latest_filed():
    older = normalize.Fact("us-gaap", "X", "USD", date(2022, 7, 1), date(2023, 6, 30), 1.0, "a", 2023, "FY", "10-K",
                           date(2023, 8, 1))
    newer = normalize.Fact("us-gaap", "X", "USD", date(2022, 7, 1), date(2023, 6, 30), 2.0, "b", 2024, "FY", "10-K",
                           date(2024, 8, 1))
    assert normalize.dedupe_latest_filed([newer, older]) == [newer]


def test_fiscal_year_fallback_is_calendar_year():
    assert normalize.fiscal_year_for(date(2021, 12, 31), {}) == 2021


# --- S2 WS3: malformed companyfacts and fiscal-year matching ---------------------------

def test_companyfacts_without_facts_object_is_a_format_error():
    with pytest.raises(SourceFormatError, match="no 'facts' object"):
        normalize.parse_facts({"cik": 1234567, "entityName": "Example Corp"}, "us-gaap", "Revenues", "USD")


def test_malformed_fact_row_is_a_format_error_naming_the_tag():
    row = duration_fact(1000, 2023, 2023)
    del row["val"]
    facts = {"facts": {"us-gaap": {"Revenues": usd(row)}}}
    with pytest.raises(SourceFormatError, match="us-gaap:Revenues"):
        normalize.parse_facts(facts, "us-gaap", "Revenues", "USD")


def test_row_with_malformed_date_is_skipped_when_labelling_fiscal_years():
    bad = duration_fact(999, 2022, 2022, end="2022-13-45")
    good = duration_fact(1000, 2023, 2023)
    labels = normalize.fiscal_year_end_labels({"facts": {"us-gaap": {"Revenues": usd(bad, good)}}})
    assert labels == {date(2023, 6, 30): 2023}


def test_without_fiscal_year_labels_every_balance_date_is_accepted():
    # Documented fallback: with nothing to compare against, keep the balance rather than drop all.
    assert normalize.is_fiscal_year_end(date(2023, 3, 15), {}) is True


def test_period_end_near_a_fiscal_year_end_takes_that_years_label():
    # 52/53-week years: a period ending 2025-01-01 belongs to the fiscal year that ended
    # 2024-12-29 (label 2024), not to calendar year 2025.
    assert normalize.fiscal_year_for(date(2025, 1, 1), {date(2024, 12, 29): 2024}) == 2024
