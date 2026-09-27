"""Resolve a company name or ticker to a CIK using the SEC's official ticker file.

Source: https://www.sec.gov/files/company_tickers.json, shaped like
    {"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}, ...}

Why not let the LLM supply CIKs? Models misremember identifiers. The LLM proposes a
name or ticker; this deterministic lookup confirms it, and the report shows the
resolved legal name and CIK so the user can see exactly which company was used.
"""

from __future__ import annotations

import re
from typing import Any

from fra.data.provider import Company, CompanyResolution

SOURCE = "sec_edgar"
_SUFFIXES = {
    "inc", "incorporated", "corp", "corporation", "co", "company", "ltd", "limited", "plc",
    "the", "sa", "nv", "ag", "llc", "lp", "class", "a", "b", "c", "de", "del",
}
MAX_CANDIDATES = 5


def normalize_name(name: str) -> str:
    words = re.sub(r"[^a-z0-9 ]", " ", name.lower().replace("&", " and ")).split()
    return " ".join(w for w in words if w not in _SUFFIXES)


def _companies_by_cik(tickers_json: dict[str, Any]) -> dict[int, Company]:
    """Group the ticker file by CIK: one company can have several tickers (GOOGL, GOOG)."""
    companies: dict[int, Company] = {}
    for row in tickers_json.values():
        cik = int(row["cik_str"])
        if cik not in companies:
            companies[cik] = Company(
                source=SOURCE, source_company_id=f"{cik:010d}", name=row["title"], tickers=[]
            )
        companies[cik].tickers.append(row["ticker"])
    return companies


def resolve(query: str, tickers_json: dict[str, Any]) -> CompanyResolution:
    """Match in order of confidence: exact ticker → exact normalised name → all words contained."""
    companies = _companies_by_cik(tickers_json)
    q = query.strip()

    # 1. Exact ticker (BRK.B and BRK-B are treated as the same)
    q_ticker = q.upper().replace(".", "-")
    hits = [c for c in companies.values() if q_ticker in {t.upper() for t in c.tickers}]

    # 2. Exact normalised name ("apple" == normalize("Apple Inc."))
    if not hits:
        q_norm = normalize_name(q)
        if q_norm:
            hits = [c for c in companies.values() if normalize_name(c.name) == q_norm]

    # 3. Every word of the query appears in the name ("berkshire hathaway")
    if not hits:
        q_words = set(normalize_name(q).split())
        if q_words:
            hits = [c for c in companies.values() if q_words <= set(normalize_name(c.name).split())]

    if len(hits) == 1:
        return CompanyResolution(query=query, status="found", company=hits[0])
    if len(hits) > 1:
        return CompanyResolution(query=query, status="ambiguous", candidates=hits[:MAX_CANDIDATES])
    return CompanyResolution(query=query, status="not_found")
