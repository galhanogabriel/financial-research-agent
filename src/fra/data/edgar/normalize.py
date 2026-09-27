"""Turn EDGAR's `companyfacts` JSON into clean annual values. Pure functions, no I/O.

What `companyfacts` looks like (simplified):

    {"cik": 320193, "entityName": "Apple Inc.",
     "facts": {"us-gaap": {"Revenues": {"units": {"USD": [
         {"start": "2023-10-01", "end": "2024-09-28", "val": 391035000000,
          "accn": "0000320193-24-000123", "fy": 2024, "fp": "FY",
          "form": "10-K", "filed": "2024-11-01", "frame": "CY2024"}, ...]}}}}}

Traps this module handles, each covered by a unit test:

1. **Repeated facts.** A 10-K also reports the two previous years, so the same period
   appears in several filings. We keep one value per period: the most recently filed
   (which also picks up restatements).
2. **Mixed periods.** 10-Ks contain quarterly facts too. For flows (revenue) we keep
   only ~1-year periods; for balances (assets) only fiscal-year-end instants.
3. **`fy` is the fiscal year of the FILING, not of the value.** A FY2024 10-K reports
   FY2022 revenue with `fy: 2024`. We label each value by matching its period end to
   the period end of the filing that primarily reported it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from fra.errors import SourceFormatError

ANNUAL_FORMS = {"10-K", "10-K/A", "10-KT", "20-F", "20-F/A", "40-F", "40-F/A"}
MIN_ANNUAL_DAYS = 350  # 52/53-week fiscal years are 364 or 371 days
MAX_ANNUAL_DAYS = 380
FYE_MATCH_TOLERANCE = timedelta(days=7)


@dataclass(frozen=True)
class Fact:
    taxonomy: str
    tag: str
    unit: str
    start: date | None
    end: date
    value: float
    accession: str
    fy: int | None
    fp: str | None
    form: str
    filed: date

    @property
    def concept(self) -> str:
        return f"{self.taxonomy}:{self.tag}"

    @property
    def duration_days(self) -> int | None:
        return None if self.start is None else (self.end - self.start).days


def _date(value: str) -> date:
    return date.fromisoformat(value)


def parse_facts(companyfacts: dict[str, Any], taxonomy: str, tag: str, unit: str) -> list[Fact]:
    """Extract all facts for one concept and unit. Returns [] if the company never reported it."""
    try:
        facts_root = companyfacts["facts"]
    except (KeyError, TypeError) as exc:
        raise SourceFormatError("companyfacts JSON has no 'facts' object") from exc

    concept = facts_root.get(taxonomy, {}).get(tag)
    if concept is None:
        return []
    rows = concept.get("units", {}).get(unit, [])

    result: list[Fact] = []
    for row in rows:
        try:
            result.append(
                Fact(
                    taxonomy=taxonomy,
                    tag=tag,
                    unit=unit,
                    start=_date(row["start"]) if row.get("start") else None,
                    end=_date(row["end"]),
                    value=float(row["val"]),
                    accession=row["accn"],
                    fy=row.get("fy"),
                    fp=row.get("fp"),
                    form=row["form"],
                    filed=_date(row["filed"]),
                )
            )
        except (KeyError, ValueError, TypeError) as exc:
            raise SourceFormatError(f"Unexpected fact shape in {taxonomy}:{tag}: {row!r}") from exc
    return result


def is_annual(fact: Fact, kind: str) -> bool:
    """Keep only full-year flows (kind='duration') or fiscal-year-end balances (kind='instant')."""
    if fact.form not in ANNUAL_FORMS:
        return False
    if kind == "duration":
        days = fact.duration_days
        return days is not None and MIN_ANNUAL_DAYS <= days <= MAX_ANNUAL_DAYS
    # instant: no start date, reported in a full-year filing
    return fact.start is None and fact.fp == "FY"


def dedupe_latest_filed(facts: list[Fact]) -> list[Fact]:
    """One fact per (start, end) period: the most recently filed one wins."""
    best: dict[tuple[date | None, date], Fact] = {}
    for fact in facts:
        key = (fact.start, fact.end)
        current = best.get(key)
        if current is None or (fact.filed, fact.accession) > (current.filed, current.accession):
            best[key] = fact
    return sorted(best.values(), key=lambda f: f.end)


def fiscal_year_end_labels(companyfacts: dict[str, Any]) -> dict[date, int]:
    """Map each fiscal-year-end date to its fiscal-year label, using the filings themselves.

    For every annual filing (accession), its own reporting period is the LATEST period
    end among its full-year facts, and its `fy` field labels that period. Example: the
    FY2024 10-K's latest period ends 2024-09-28 → {2024-09-28: 2024}.
    """
    latest_end: dict[str, tuple[date, int | None]] = {}
    for taxonomy in ("us-gaap", "ifrs-full"):
        for tag_data in companyfacts.get("facts", {}).get(taxonomy, {}).values():
            for rows in tag_data.get("units", {}).values():
                for row in rows:
                    if row.get("form") not in ANNUAL_FORMS or not row.get("start") or row.get("fp") != "FY":
                        continue
                    try:
                        start, end = _date(row["start"]), _date(row["end"])
                    except (KeyError, ValueError):
                        continue
                    if not (MIN_ANNUAL_DAYS <= (end - start).days <= MAX_ANNUAL_DAYS):
                        continue
                    accn = row.get("accn")
                    if accn and (accn not in latest_end or end > latest_end[accn][0]):
                        latest_end[accn] = (end, row.get("fy"))
    labels: dict[date, int] = {}
    for end, fy in latest_end.values():
        if isinstance(fy, int):
            labels[end] = fy
    return labels


def is_fiscal_year_end(period_end: date, labels: dict[date, int]) -> bool:
    """True if a balance-sheet date is one of the company's fiscal-year ends.

    10-Ks occasionally contain balances at other dates (e.g. at an acquisition date);
    those are not year-end balances and must not be labelled as a fiscal year.
    """
    if not labels:
        return True  # nothing to compare with; accept rather than drop everything
    return any(abs(end - period_end) <= FYE_MATCH_TOLERANCE for end in labels)


def fiscal_year_for(period_end: date, labels: dict[date, int]) -> int:
    """Fiscal-year label for a period end: exact/near match with a filing, else the calendar year."""
    if period_end in labels:
        return labels[period_end]
    for end, fy in labels.items():
        if abs(end - period_end) <= FYE_MATCH_TOLERANCE:
            return fy
    return period_end.year


def accession_url(cik: int | str, accession: str) -> str:
    """Link to the filing's index page on sec.gov."""
    cik_int = int(cik)
    return (
        f"https://www.sec.gov/Archives/edgar/data/{cik_int}/"
        f"{accession.replace('-', '')}/{accession}-index.htm"
    )
