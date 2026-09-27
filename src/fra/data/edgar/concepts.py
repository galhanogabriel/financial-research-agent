"""Mapping from our metric names to candidate US-GAAP XBRL tags.

Why a list per metric: companies choose among several standard tags for the same
idea, and some switched tags over time (many moved from `Revenues` or `SalesRevenueNet`
to `RevenueFromContractWithCustomerExcludingAssessedTax` after the ASC 606 revenue
standard, around 2018). For each fiscal year we use the FIRST tag in this list that has
a value, and we record which tag was used, so every number stays auditable.

Known trade-off: mixing tags across years can join slightly different definitions.
The tag used is shown per value in report.json; eval cases catch surprises.
"""

from fra.data.provider import METRICS

US_GAAP_CANDIDATES: dict[str, list[str]] = {
    # `Revenues` first: when a company reports it, it is the entity-wide total, while
    # `RevenueFromContract...` can exclude items such as lease or interest income.
    "revenue": [
        "Revenues",
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
        "SalesRevenueNet",
        "SalesRevenueGoodsNet",
    ],
    "gross_profit": ["GrossProfit"],
    "operating_income": ["OperatingIncomeLoss"],
    "net_income": ["NetIncomeLoss", "ProfitLoss"],
    "operating_cash_flow": [
        "NetCashProvidedByUsedInOperatingActivities",
        "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
    ],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"],
    "total_assets": ["Assets"],
    "total_liabilities": ["Liabilities"],
    "stockholders_equity": [
        "StockholdersEquity",
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
    ],
    "current_assets": ["AssetsCurrent"],
    "current_liabilities": ["LiabilitiesCurrent"],
    "long_term_debt": ["LongTermDebtNoncurrent", "LongTermDebt"],
    "cash": ["CashAndCashEquivalentsAtCarryingValue"],
}

# Guard: every shared metric must have a mapping (a test also checks this).
_missing = set(METRICS) - set(US_GAAP_CANDIDATES)
if _missing:  # pragma: no cover
    raise RuntimeError(f"EDGAR concept mapping missing for metrics: {sorted(_missing)}")
