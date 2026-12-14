# Project status

Final status of the Financial Research Agent (FRA), 2026-12-10; final audit and closure recorded 2026-12-13 (section 9). It is a portfolio and learning project, not production software. Its history and every decision are in [`PROGRESS.md`](PROGRESS.md) and [`decisions/`](decisions/).

**In one sentence:** the product is complete and tested offline. Its figures have been checked live only for a few large companies, and the planned financial-correctness pilot (S3) collected its reference data but was **not scored**. There is no measured accuracy result.

## 1. What FRA is

A command-line research assistant. You ask a question about the financials of US public companies, for example "How did Apple's revenue and net margin evolve over the last 5 fiscal years?". FRA answers with a report whose numbers come from SEC filings and link to them.

It is for people who want a quick, traceable overview of a company's annual financial statements. It covers 13 annual metrics and 10 indicators of US-GAAP filers that report in USD. It does not give investment advice, prices, forecasts or quarterly data ([README, What it covers](../README.md#what-it-covers)).

## 2. How it works

The rule behind the design: **the LLM handles language, code handles facts.**

1. **Understand the question (LLM).** The model turns the question into a structured plan: which companies, metrics and years. In agent mode it instead calls three data tools step by step, and asks back when a name is ambiguous.
2. **Get the data (code).** Python reads the official SEC EDGAR data (XBRL "companyfacts") through one controlled HTTP client: an allowlist, a rate limit, retries and a cache.
3. **Calculate (code).** Indicators such as net margin or growth are computed by Python from a fixed list of formulas. The model never does arithmetic and never chooses a formula's text.
4. **Write (LLM).** The model writes a summary and key findings from the data it was given, citing sources.
5. **Check (code).** Every number and date in the report's title, summary and findings must match the data, and every citation must exist (other model-written text is not checked; see section 7). If something does not match, the model gets one chance to correct it; a report that still fails is marked as failed.
6. **Render (code).** Tables, formulas, the source list and the disclaimer are produced by code, never by the model.

Every run saves the report, the data, the model's text and a trace of every request, cost estimate and check (`fra trace`). Details: [`ARCHITECTURE.md`](ARCHITECTURE.md).

### Who does what

| Python (deterministic) | LLM (`gemini-3.1-flash-lite`, free tier) |
|---|---|
| Finds the company, fetches SEC data, picks the right values per fiscal year | Interprets the question; in agent mode, decides which tool to call next |
| Computes every indicator from a fixed formula registry | Writes the summary and findings in English or Portuguese |
| Checks numbers, dates and citations in the model's text | Rewrites once if the check fails |
| Renders tables, sources and the disclaimer; refuses advice requests with a fixed notice | — |

**Safeguards against invented figures:** the model cannot pass a financial value into a tool; every figure in a table comes from the data with its source filing; numbers and dates in the prose are checked against the data. The limits of that check are in section 7.

## 3. What was delivered

| Stage | Delivered |
|---|---|
| Phase 1 | The workflow (`fra ask`): plan, fetch, compute, write, check, render. Validated live; baseline v2: 23/24 runs, the one failure a provider outage, 0 number, date or citation failures |
| Phase 2 | The tool-calling agent (`fra ask --mode agent`), compared with the workflow on the same evaluation: as accurate, about twice the cost, better on ambiguous names. The workflow stays the default (ADR-0008) |
| Phase 2.5 | `fra chat`: follow-up questions and clarifications over several turns. Live evaluation: 18/18 completed conversations passed |
| Milestone V | Validation and portfolio readiness: see section 5 |

## 4. Tests and reproducibility

**Fresh offline run, 2026-12-10, at commit `170cc91`** (Windows, Python 3.12.5), with the same command and network guard as CI:

```text
uv run --no-sync python -m pytest -p no:cacheprovider -rsxX
1088 passed in 51.92s   (0 failed, 0 skipped; exit code 0)
```

The tests cover pure logic, the whole workflow and agent with fake providers, replays of three hand-checked real runs, page snapshots, the recorded examples and the S3 tools. No test touches the network or an LLM. CI runs the same suite on GitHub Actions on every push ([`.github/workflows/tests.yml`](../.github/workflows/tests.yml)).

**Try it without keys:** [`examples/DEMO.md`](../examples/DEMO.md) walks through five recorded runs offline. **Run it live:** [README, Setup](../README.md#setup); it needs a free Gemini API key and an SEC User-Agent string.

## 5. Milestone V: what was done and what was not

| Stage | Status |
|---|---|
| S0 README and public-readiness review | Done |
| S1 Offline CI | Done |
| S2 Examples, offline demo, reliability profile, targeted tests | Done |
| S3 Financial-correctness pilot | **Collected, not scored** (below) |
| S4 Attribution | Reduced to a check of the published examples (below) |
| S5 Results write-up | This document |

**Milestone V is not complete**: S3's scoring and its planned adjudication were not done.

### S3: financial-correctness pilot

The pilot was designed to measure, against an independent reference, whether FRA's figures match the filings for companies unlike those tested before: a bank, an insurer, a REIT, a utility, a retailer, an energy company, an industrial, an aerospace company and an early-stage company.

- **Done:** the frozen pilot definition; a sealed, verified collection of the SEC data FRA reads for these companies and of FRA's extraction from it (run `d7a-20261125T130252Z`, encrypted and not opened); an offline scoring tool with tests; and a manual reference ("ground truth") of **144 cells for 9 companies**, collected blind by the owner from the filings: 113 values and 31 "not presented".
- **Not done:** freezing the reference in git, unsealing FRA's data, scoring, the owner's judgements on concept differences, the recheck of disagreements, adjudication and results. These need a separate owner authorisation, and the procedure requires an external offline backup of the sealed evidence before they start. The two reference files are kept outside git.
- **Recorded limitations of the reference:**
  - **DEV-Q3:** the figures were assembled with an AI assistant and compared by the owner against the filings' Inline XBRL, rather than typed by hand as the procedure required. This is an owner-approved deviation for all 144 cells, not compliance.
  - **DIM-LIM:** for two cells the XBRL dimensions were not confirmed; the owner accepted the residual uncertainty.
- **Result: none.** No accuracy figure exists for FRA on these companies, and nothing in this repository should be read as one.

### S4: attribution check of the published examples

FRA's checker confirms that each number in the prose exists in the data. It does not confirm that the number is attributed to the right company, year or metric. S4 was reduced to the question that matters for the portfolio: are the published examples correct on this point?

All 55 numbers in the prose of the four examples that contain figures (01, 02, 03 and both turns of 05) were compared offline with their recorded data and the formulas recomputed. Every value matches the company, fiscal year and metric it is attributed to, and every cited source contains it. Example 04 contains no figures.

One wording issue the checker cannot catch: example 01 says Apple's revenue "reached a low point" of $383.29 billion in fiscal year 2023. The number is right, but within the five years shown, fiscal 2021 ($365.82 billion) was lower: 2023 was a dip, not the low. The example is a recorded output and was not edited.

## 6. Evidence at a glance

| Evidence | Covers |
|---|---|
| Phase 1 baseline v2; Phase 2 campaign; Phase 2.5 chat evaluation | Live runs on seven large companies with one model on the free tier |
| 1,088 offline tests, CI | Logic, both modes, chat, rendering, the checker, the S3 tools |
| S4 example check | The five published examples |
| S3 ground truth | Collected; not compared with FRA |

## 7. Known limitations

- **Attribution is not checked automatically.** A correct number attributed to the wrong company or year would pass the checker; years, small counts and written-out numbers are not checked; comparative words ("highest", "low point") are not checked.
- **Signs are not checked.** The checker compares absolute values, so a loss described in the text as a profit of the same size would pass. The data tables, rendered by code, show the correct sign.
- **Not all model-written text is checked.** Only the title, summary and findings go through the number check, and a number is accepted within the rounding the text itself uses. The "Not covered by this version" lines under Data limitations and the page title of a run that writes no report are model text shown without a number check.
- **Failed checks are reported below the text.** If problems remain after the correction attempt, the summary and findings still appear first; the list of problems comes after the data tables, and `fra ask` exits with code 2.
- **Narrow live evidence.** Live data was retrieved for seven large companies only. Banks, insurers, REITs, utilities and small companies were collected for S3 but not scored; some metrics (gross profit, current assets) do not apply to them.
- **One model on a free tier.** Outages and retries are frequent; samples are small.
- **Data conventions.** Values are "as most recently reported"; different XBRL tags may be joined across years for one metric.
- **Historical fiscal-year labels.** Recent fiscal years, including the usual 5- and 10-year windows, are labelled from the filings that report them. Older periods for which no XBRL filing reports the period as its main fiscal year fall back to the calendar year in which the period ends. Where a company's fiscal-year number differs from that calendar year, two periods can get the same label: the earlier period's value is shown under it and the intended year's value is left out, with no warning. The period-end row of the data table shows the actual dates.
- **Chat** keeps the context of one earlier turn only, and nothing after the process ends.
- **Costs** are estimates at list prices.

## 8. Final status

| | Status |
|---|---|
| Product (Phases 1, 2, 2.5) | **Complete**, working and reproducible |
| Offline tests and CI | **Complete**: 1,088 passed |
| Documentation and examples | **Complete** |
| Live validation | **Partial**: seven large companies |
| S3 financial-correctness pilot | **Incomplete**: ground truth collected, not scored |
| Milestone V | **Not complete** while S3 is unscored |
| Final audit (at `b3b8c52`) | **Done**: ready for portfolio with documented limitations (section 9) |
| Planned development | **Closed** (2026-12-13); no further phase |
| Public release | **Pending owner decision**: the history rewrite, the GitHub migration and the public-release readiness audit are complete (2026-12-14); the repository is still private |

The repository is currently private; making it public requires a separate, explicit owner decision. Its development rules are in [`CLAUDE.md`](../CLAUDE.md), and what the owner learned is in [`LEARNING_NOTES.md`](LEARNING_NOTES.md).

## 9. Final audit and closure

A final read-only audit of `master` at `b3b8c52` (2026-12-11/12) covered security, financial reliability, code quality, tests and CI, documentation and licensing. The owner accepted its verdict and closed the project on 2026-12-13.

- **Verdict:** ready for portfolio with documented limitations. No Critical, High or Medium finding; no blocking issue.
- **Security:** no credential in the code or its history; `.env` is git-ignored; the agent has only read-only data tools with closed vocabularies; network access is limited to two SEC hosts; CI has read-only permissions and pinned actions. **Not verified:** current vulnerability advisories for the locked dependencies (no network access during the audit) and GitHub's repository security settings.
- **Financial reliability:** figures come from SEC data and a fixed formula registry, never from the model; missing data and invalid denominators are reported, not estimated. The limits are in section 7.
- **Code quality:** clear module boundaries, typed errors and validated data at module boundaries; only minor findings, none affecting results.
- **Tests:** CI run `48849512058` on `b3b8c52`: 1,088 passed, 0 failed. The audit did not re-run the suite locally.
- **Accepted limitations** (from the 2026-12-11 audit, documented in section 7 and the README, not fixed):
  - **F1**, signs are not checked in the prose;
  - **F2**, historical fiscal-year labels can clash;
  - **F3**, a report whose check failed lists the problems after the tables, not at the top.
- **S3** remains collected and not scored; there is no measured accuracy result.
- **License:** MIT, copyright (c) 2026 Gabriel Galhano ([`LICENSE`](../LICENSE)).
- **History rewrite (2026-12-14):** the Git history was rewritten to remove a personal email address from commit metadata and an accidentally committed bundle file; every commit hash changed. The old-to-new map is in [`reviews/HISTORY-REWRITE-2026-12.md`](reviews/HISTORY-REWRITE-2026-12.md); commit hashes, CI run IDs and branch names cited elsewhere in these documents refer to the original history.
- **Deferred to a separate public-release review:**
  - the provider's terms for publishing recorded model outputs;
  - GitHub repository security settings;
  - a final secret-scanning and publication review.

  A public-release readiness audit was completed on 2026-12-14. Completing the audit does not publish the repository: it remains private, and publication requires a separate, explicit owner decision.
