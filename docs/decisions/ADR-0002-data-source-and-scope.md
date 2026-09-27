# ADR-0002 — Data source and scope: SEC EDGAR first, a clear path to CVM

- Status: accepted
- Date: 2026-09-27

## Context

The MVP must answer questions about company financials with verifiable sources, at no cost. The owner wants US SEC coverage in the MVP and Brazilian CVM data on the roadmap from the start, without implementing CVM now.

## Decision

- **SEC EDGAR's official XBRL JSON APIs** (`data.sec.gov`) are the only data source in the MVP: official, free, no key, updated in near real time. Required: a declared `User-Agent` with a contact email, and at most 10 requests/second (we use 5 as a safety margin).
- **Annual figures only** (10-K, 20-F, 40-F full-year periods). Quarterly data is out of MVP scope.
- **US-GAAP facts in USD only** in Phase 1. IFRS (20-F filers) and other currencies are Phase 3.
- Data access sits behind an interface, **`FinancialDataProvider`** (`fra.data.provider`), with source-neutral types: `Company` (with `source` and `source_company_id`), `MetricSeries`, `SourceRecord`. EDGAR implements it (`fra.data.edgar`). The workflow depends only on the interface.
- The metric vocabulary (`revenue`, `net_income`, …) is **source-neutral**; each provider maps it to its own concepts (EDGAR: US-GAAP XBRL tags in `fra.data.edgar.concepts`).

## The CVM path (not implemented)

A future `fra.data.cvm` module would implement the same interface using CVM's open-data portal (`dados.cvm.gov.br`, DFP/ITR bulk CSV files), with its own concept mapping from CVM account codes to the same metric names. Differences it must handle: BRL currency, bulk files instead of a per-company API, consolidated vs. individual statements, and CVM company codes instead of CIKs. Workflow, formulas, validator and renderer should not need to change — that is the test of this ADR.

## Alternatives considered

- **yfinance** for fundamentals — unofficial, personal-use terms, frequent breakage and IP blocking. Rejected for the core path.
- **Building a multi-provider router now** — premature; one interface plus one implementation is enough to keep the door open.

## Consequences

- Only companies filing XBRL with the SEC are covered in the MVP (roughly 2009 onwards).
- The EDGAR User-Agent is a required setting; the app refuses to start without it.
