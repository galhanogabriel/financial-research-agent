"""SEC EDGAR implementation of `FinancialDataProvider`.

Network access goes through `HttpClient` (rate limit, cache, retries); the parsing
rules live in `normalize.py` and `tickers.py` as pure functions so they can be tested
without the network.
"""

from __future__ import annotations

from typing import Any

from fra.data.edgar import normalize, tickers
from fra.data.edgar.concepts import US_GAAP_CANDIDATES
from fra.data.http import HttpClient
from fra.data.provider import (
    METRICS,
    Company,
    CompanyResolution,
    MetricSeries,
    MetricValue,
    SourceRecord,
)

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
COMPANYFACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"

ALLOWED_HOSTS = {"www.sec.gov", "data.sec.gov"}
# The SEC allows 10 requests/second; we stay at half that as a safety margin.
REQUESTS_PER_SECOND = {"www.sec.gov": 5.0, "data.sec.gov": 5.0}

DAY = 24 * 3600
TICKERS_TTL = 7 * DAY        # the ticker list changes slowly
COMPANYFACTS_TTL = 1 * DAY   # new filings appear continuously; a day is fresh enough for annual data

CURRENCY_UNIT = "USD"        # Phase 1: US-GAAP in USD only (ADR-0002)


class EdgarProvider:
    name = "sec_edgar"

    def __init__(self, http: HttpClient):
        self.http = http
        self._tickers_json: dict[str, Any] | None = None

    # -- company resolution -------------------------------------------------------------

    def _tickers(self) -> dict[str, Any]:
        if self._tickers_json is None:
            self._tickers_json = self.http.get_json(TICKERS_URL, ttl_seconds=TICKERS_TTL)
        return self._tickers_json

    def resolve_company(self, query: str) -> CompanyResolution:
        return tickers.resolve(query, self._tickers())

    # -- financial data -----------------------------------------------------------------

    def companyfacts(self, company: Company) -> dict[str, Any]:
        url = COMPANYFACTS_URL.format(cik=company.source_company_id)
        return self.http.get_json(url, ttl_seconds=COMPANYFACTS_TTL)

    def get_annual_metrics(self, company: Company, metrics: list[str]) -> dict[str, MetricSeries]:
        facts_json = self.companyfacts(company)
        return extract_annual_metrics(facts_json, company, metrics)


def extract_annual_metrics(
    facts_json: dict[str, Any], company: Company, metrics: list[str]
) -> dict[str, MetricSeries]:
    """The core of the EDGAR provider, separated from I/O so it can be unit-tested."""
    labels = normalize.fiscal_year_end_labels(facts_json)
    result: dict[str, MetricSeries] = {}

    for metric in metrics:
        definition = METRICS[metric]
        candidates = US_GAAP_CANDIDATES[metric]
        by_year: dict[int, MetricValue] = {}

        # Walk candidate tags in priority order; the first tag with a value for a year wins.
        for tag in candidates:
            facts = normalize.parse_facts(facts_json, "us-gaap", tag, CURRENCY_UNIT)
            annual = [f for f in facts if normalize.is_annual(f, definition.kind)]
            if definition.kind == "instant":
                annual = [f for f in annual if normalize.is_fiscal_year_end(f.end, labels)]
            for fact in normalize.dedupe_latest_filed(annual):
                fy = normalize.fiscal_year_for(fact.end, labels)
                if fy in by_year:
                    continue
                by_year[fy] = MetricValue(
                    fiscal_year=fy,
                    period_start=fact.start,
                    period_end=fact.end,
                    value=fact.value,
                    currency=CURRENCY_UNIT,
                    concept=fact.concept,
                    source=SourceRecord(
                        provider=EdgarProvider.name,
                        company_id=company.source_company_id,
                        company_name=company.name,
                        form=fact.form,
                        accession=fact.accession,
                        filed=fact.filed,
                        url=normalize.accession_url(company.source_company_id, fact.accession),
                    ),
                )

        tried = [f"us-gaap:{t}" for t in candidates]
        if by_year:
            values = [by_year[y] for y in sorted(by_year)]
            result[metric] = MetricSeries(metric=metric, status="ok", values=values, concepts_tried=tried)
        else:
            result[metric] = MetricSeries(
                metric=metric,
                status="not_reported",
                concepts_tried=tried,
                detail=f"No annual {CURRENCY_UNIT} value found under any of the candidate tags.",
            )
    return result
