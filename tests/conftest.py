"""Shared test fixtures.

`example_companyfacts` is a SYNTHETIC company shaped exactly like EDGAR's companyfacts
JSON. It is built by code (rather than stored as a large file) so each trap it contains
is visible and named:

- revenue changes tag between years (SalesRevenueNet → RevenueFromContract...)
- the same fiscal year appears in several 10-Ks (duplicates)
- FY2023 revenue is RESTATED in the FY2024 10-K (1,500 → 1,450)
- quarterly facts (10-Q and a Q4 inside a 10-K) that must be excluded
- a balance at a non-year-end date (acquisition date) that must be excluded
- gross profit is never reported (→ "not_reported")

Fiscal years end on 30 June, like Microsoft's, so FY labels differ from calendar years.
"""

from __future__ import annotations

import pytest

M = 1_000_000
CIK = 1234567
ACCN = {
    2020: "0001234567-20-000010",
    2021: "0001234567-21-000010",
    2022: "0001234567-22-000010",
    2023: "0001234567-23-000010",
    2024: "0001234567-24-000010",
}
FILED = {2020: "2020-08-14", 2021: "2021-08-13", 2022: "2022-08-15", 2023: "2023-08-14", 2024: "2024-08-13"}


def fy_period(fy: int) -> tuple[str, str]:
    return f"{fy - 1}-07-01", f"{fy}-06-30"


def duration_fact(value_m: float, fy: int, filing_fy: int, form: str = "10-K", start=None, end=None, fp="FY"):
    s, e = fy_period(fy)
    return {
        "start": start or s, "end": end or e, "val": value_m * M, "accn": ACCN[filing_fy], "fy": filing_fy,
        "fp": fp, "form": form, "filed": FILED[filing_fy],
    }


def instant_fact(value_m: float, end: str, filing_fy: int, fp="FY", form="10-K"):
    return {"end": end, "val": value_m * M, "accn": ACCN[filing_fy], "fy": filing_fy, "fp": fp, "form": form,
            "filed": FILED[filing_fy]}


def usd(*rows):
    return {"units": {"USD": list(rows)}}


def build_example_companyfacts() -> dict:
    revenue_new = usd(
        # FY2022 10-K reports FY2022, FY2021 (FY2020 stays on the old tag)
        duration_fact(1200, 2022, 2022), duration_fact(1000, 2021, 2022),
        # FY2023 10-K repeats FY2022 and FY2021
        duration_fact(1500, 2023, 2023), duration_fact(1200, 2022, 2023), duration_fact(1000, 2021, 2023),
        # FY2024 10-K restates FY2023 (1,450) and repeats FY2022
        duration_fact(1800, 2024, 2024), duration_fact(1450, 2023, 2024), duration_fact(1200, 2022, 2024),
        # Quarterly facts that must be ignored
        duration_fact(400, 2024, 2024, form="10-Q", start="2023-07-01", end="2023-09-30", fp="Q1"),
        duration_fact(500, 2024, 2024, start="2024-04-01", end="2024-06-30", fp="FY"),  # Q4 inside the 10-K
    )
    revenue_old = usd(
        duration_fact(900, 2020, 2020), duration_fact(800, 2019, 2020, start="2018-07-01", end="2019-06-30"),
        duration_fact(1000, 2021, 2021), duration_fact(900, 2020, 2021),
    )
    net_income = usd(
        duration_fact(100, 2021, 2022), duration_fact(150, 2022, 2022),
        duration_fact(180, 2023, 2023), duration_fact(150, 2022, 2023),
        duration_fact(270, 2024, 2024), duration_fact(180, 2023, 2024),
    )
    operating_income = usd(
        duration_fact(200, 2022, 2022), duration_fact(240, 2023, 2023), duration_fact(360, 2024, 2024),
    )
    assets = usd(
        instant_fact(5000, "2022-06-30", 2022), instant_fact(5500, "2023-06-30", 2023),
        instant_fact(6000, "2024-06-30", 2024), instant_fact(5500, "2023-06-30", 2024),
        instant_fact(5200, "2023-02-15", 2023),  # acquisition-date balance: not a year end
        instant_fact(5800, "2024-03-31", 2024, fp="Q3", form="10-Q"),
    )
    equity = usd(instant_fact(2000, "2023-06-30", 2023), instant_fact(2500, "2024-06-30", 2024),
                 instant_fact(2000, "2023-06-30", 2024))
    return {
        "cik": CIK,
        "entityName": "Example Corp",
        "facts": {
            "dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": [
                {"end": "2024-08-01", "val": 1e9, "accn": ACCN[2024], "fy": 2024, "fp": "FY", "form": "10-K",
                 "filed": FILED[2024]}]}}},
            "us-gaap": {
                "RevenueFromContractWithCustomerExcludingAssessedTax": revenue_new,
                "SalesRevenueNet": revenue_old,
                "NetIncomeLoss": net_income,
                "OperatingIncomeLoss": operating_income,
                "Assets": assets,
                "StockholdersEquity": equity,
                "AssetsCurrent": usd(instant_fact(3000, "2024-06-30", 2024)),
                "LiabilitiesCurrent": usd(instant_fact(1500, "2024-06-30", 2024)),
                "LongTermDebtNoncurrent": usd(instant_fact(1000, "2024-06-30", 2024)),
                "NetCashProvidedByUsedInOperatingActivities": usd(duration_fact(400, 2024, 2024)),
                "PaymentsToAcquirePropertyPlantAndEquipment": usd(duration_fact(100, 2024, 2024)),
            },
        },
    }


TICKERS_JSON = {
    "0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."},
    "1": {"cik_str": 1652044, "ticker": "GOOGL", "title": "Alphabet Inc."},
    "2": {"cik_str": 1652044, "ticker": "GOOG", "title": "Alphabet Inc."},
    "3": {"cik_str": 1418121, "ticker": "APLE", "title": "Apple Hospitality REIT, Inc."},
    "4": {"cik_str": CIK, "ticker": "EXMP", "title": "Example Corp"},
    "5": {"cik_str": 111, "ticker": "ACU", "title": "Acme United Corp"},
    "6": {"cik_str": 222, "ticker": "ACMX", "title": "Acme Widgets Holdings Inc"},
    "7": {"cik_str": 1067983, "ticker": "BRK-B", "title": "Berkshire Hathaway Inc"},
}


@pytest.fixture
def example_companyfacts() -> dict:
    return build_example_companyfacts()


@pytest.fixture
def tickers_json() -> dict:
    return TICKERS_JSON
