# ADR-0006 — Which filing a historical value comes from ("value vintage")

- Status: accepted (documents Phase 1 behaviour observed in the live validation; revision flagging planned)
- Date: 2026-09-29

## Context

The same fiscal year's figure appears in several filings. A 10-K reports the current year plus, for the income and cash-flow statements, the two previous years. For each (concept, period), the EDGAR normalisation keeps the value from the **most recently filed** filing.

The live validation made the consequence visible. Apple FY2021 revenue was cited to the FY2023 10-K, FY2022 to the FY2024 10-K, and FY2023–FY2025 to the FY2025 10-K.

That is one of two legitimate definitions of "the value for FY2021":

| Definition | Meaning | Good for | Risk |
|---|---|---|---|
| **As most recently reported** (current behaviour) | The latest value the company has published for that period | Trend analysis: later filings present prior years on the same accounting basis as the current year (after restatements, reclassifications, discontinued operations, new standards) | Differs from what investors saw at the time; a cited filing is not the "original" one for that year |
| **As originally reported** (point-in-time) | The value in the first annual filing for that period | Reproducing what was known at the time; avoiding look-ahead bias in backtests; auditing a specific filing | Mixes accounting bases across years, so a trend can show jumps that are only reclassifications |

Values change between filings more often than "restatement" suggests. Besides error corrections (restatements, often via 10-K/A), there are routine **recasts**: a sold business moved to discontinued operations, segment or line-item reclassifications, the retrospective adoption of a new accounting standard. Each can change prior-year revenue or net income in the next 10-K without any error having occurred.

## Decision

1. **Keep "as most recently reported" as the default.** The target questions are trend and comparison questions, where a consistent basis matters most.
2. **Say so in every report.** The renderer adds a fixed methodology note under "Data" (both languages), so a reader never mistakes a cited later filing for the original.
3. **Every value keeps its exact provenance** (accession number, form, filing date, XBRL tag), so either definition can be checked by hand.
4. **Planned (Phase 3, data-quality work):** detect when the original and latest values differ and flag the value as "revised in a later filing", with both values available. This is cheap because all facts are already downloaded, and it needs no LLM.
5. **Out of scope unless a use case appears:** an "as originally reported" mode (`--vintage original`). The normalisation is isolated in `dedupe_latest_filed`, so adding it later would be a local change.

## Consequences

- Reports are internally consistent for trends, and honest about their method.
- A regression test fixes this behaviour (the restated FY2023 value in the synthetic fixture must come from the later filing), so any change to it is deliberate.
- The source list may show fewer, later filings than a reader expects; the methodology note explains why.
