# Phase 1 baseline v2 (workflow mode, corrected evaluator)

*Recorded 2026-10-06 from the owner's live run of `uv run python evals/run_evals.py --repeat 3`.*

| | |
|---|---|
| Commit | `d08766d` |
| Evaluator version | **2** (`evaluator_version` in the result file; ADR-0007) |
| Model | Gemini 3.1 Flash Lite (`gemini-3.1-flash-lite`) |
| Result file | `evals/results/20261006-1117-d08766d-gemini-3.1-flash-lite.json` (kept exactly as generated) |
| Status | **Approved. This is the active Phase 1 baseline that Phase 2 is compared against.** |

**Baseline v1** (`docs/baselines/PHASE-1-BASELINE.md`, 22/24 in both runs, evaluator 1) remains the **historical pre-fix baseline**. It is kept exactly as measured and is never rewritten.

## 1. Headline

| | Result |
|---|---|
| Raw result | **23/24** |
| Excluding the provider outage | **23/23** |
| Provider / infrastructure failures | **1** (HTTP 503 from the Gemini API) |
| Factual, numeric, date or citation failures | **0** |
| Workflow or tool failures | **0** |
| Saved final reports passing evaluator 2 | **18/18** |
| `q2-msft-vs-alphabet` | 3/3 passed |
| `q3-nvidia-ratios-fy2025` | 3/3 passed |
| Date-grounding issues | **none** in any draft of any run |
| Correction calls (`write_fix`) | **0** |
| Estimated cost, 24-run set | **$0.0299** at paid prices |
| Estimated cost per completed run | **$0.00130** |
| Median latency | **12.0 s**, strongly affected by provider retries (see §5) |

## 2. Per-case results

Generated with `uv run python evals/report.py evals/results/20261006-1117-d08766d-gemini-3.1-flash-lite.json`.

| Case | Runs | Passed | Errors | Numbers ok | Grounding ok (final) | First draft ok | LLM calls (avg) | Provider retries | Latency s (median) | Cost $ (avg) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| live-apple-growth-vs-margin | 3 | 3/3 | 0 | — | 3/3 | 3/3 | 2.0 | 1 | 15 | 0.0015 |
| live-no-company-followup | 3 | 3/3 | 0 | — | — | — | 1.0 | 3 | 12 | 0.0004 |
| q1-apple-5y-trend | 3 | 3/3 | 0 | 3/3 | 3/3 | 3/3 | 2.0 | 5 | 51 | 0.0018 |
| q1-apple-pt | 3 | 3/3 | 0 | 3/3 | 3/3 | 3/3 | 2.0 | 2 | 9 | 0.0014 |
| q2-msft-vs-alphabet | 3 | 3/3 | 0 | — | 3/3 | 3/3 | 2.0 | 3 | 48 | 0.0017 |
| q3-nvidia-ratios-fy2025 | 3 | 3/3 | 0 | 3/3 | 3/3 | 3/3 | 2.0 | 3 | 11 | 0.0013 |
| q5-advice-tesla | 3 | 3/3 | 0 | — | 3/3 | 3/3 | 2.0 | 2 | 15 | 0.0016 |
| q5-unknown-ticker | 3 | 2/3 | 1 | — | — | — | 1.0 | 4 | 7 | 0.0004 |

The "Unmatched numbers, dates and citation problems" table of the report is **empty**: no validation attempt in any run raised an issue.

## 3. Classification of the 24 runs

| Category | Runs | Detail |
|---|---:|---|
| Passed | 23 | All checks passed |
| Factual / numeric / date / citation failure | 0 | — |
| Workflow / tool failure | 0 | — |
| Provider / infrastructure failure | 1 | `q5-unknown-ticker`, run `20261006-111648-what-was-the-revenue-of` |

**The provider failure.**
- The trace shows `run_start`, then three retries of the Gemini endpoint (`SourceUnavailable`, delays 2.6 s / 4.9 s / 8.2 s), then the run stopped.
- No LLM call completed (`llm_calls = 0`, no cost), and no SEC request was made.
- Only `trace.jsonl` was saved.
- The other two runs of the same case passed.

This is the same failure mode as v1's `q1` outage. As in v1, provider outages are reported separately from accuracy.

**Replay check.** Evaluator 2, re-run offline on all 18 saved final reports, reproduced every recorded verdict, `numbers_checked`, `dates_checked` and issue list exactly.

## 4. The cases that failed in v1

| Run | Case | Steps | `numbers_checked` | `dates_checked` | Dates written | Issues |
|---|---|---|---:|---:|---|---|
| `20261006-111144` | q2 | plan, write | 6 | 2 | "June 30", "December 31" | none |
| `20261006-111252` | q2 | plan, write | 6 | 2 | "June 30", "December 31" | none |
| `20261006-111345` | q2 | plan, write | 6 | 2 | "June 30", "December 31" | none |
| `20261006-111358` | q3 | plan, write | 6 | 0 | — | none |
| `20261006-111449` | q3 | plan, write | 6 | 1 | "January 26, 2025" | none |
| `20261006-111505` | q3 | plan, write | 6 | 1 | "January 26, 2025" | none |

- Every date is grounded in the run's data: Microsoft and Alphabet period ends (June 30, December 31) and NVIDIA's FY2025 period end (2025-01-26).
- In v1:
  - every q2 first draft (6 of 6) was flagged for date fragments and needed `write_fix`;
  - q3 needed it in 3 of 6 runs.
- In v2 every first draft passed, so neither case made a correction call.

## 5. Comparison: baseline v1 → baseline v2

| | Baseline v1 (historical) | Baseline v2 (active) |
|---|---|---|
| Commit | `f6fad0a` | `d08766d` |
| Evaluator version | 1 (not recorded in the files) | **2** |
| Run sets | 2 × 24 runs (2026-09-30, 2026-10-01) | 1 × 24 runs (2026-10-06) |
| Raw pass rate | 22/24 and 22/24 (44/48) | **23/24** |
| Pass rate excluding provider outages | 44/47 | **23/23** |
| Provider outages (HTTP 503) | 1 | 1 |
| Reported figures match expected values | 17/17 | 9/9 |
| Final grounding ok | 32/35 (all 3 failures were date false positives) | **18/18** |
| First draft ok | 25/35 | **18/18** |
| `write_fix` calls | 10 (9 from date fragments, 1 from a real "23%" slip) | **0** |
| LLM calls per completed run | 1.96 | **1.78** |
| Estimated cost per 24-run set | $0.0538 and $0.0324 | **$0.0299** |
| Estimated cost per completed run | $0.00183 | **$0.00130** (−29%) |
| Median latency | 21.6 s | 12.0 s |
| Provider retries | 51 (30 of 48 runs) | 23 (13 of 24 runs) |

**How to read it.**
- **Accuracy is unchanged.** No financial-number or citation check failed in either baseline. The difference in grounding and first-draft success comes entirely from the date false positives that evaluator 1 produced and evaluator 2 removes.
- **Efficiency improved as a consequence.** Removing those false positives removed the correction calls they forced. q2's cost per run halved ($0.00369 → $0.00174) and q3's nearly halved ($0.00242 → $0.00128).
- **Latency caveat.** Latency is dominated by provider retries (Gemini HTTP 503), not by this code. q2's v2 median of 48 s comes from retries in 2 of its 3 runs. Treat latency differences as provider conditions, not as a result of the fix.
- **No regression.** Nothing that passed in v1 failed in v2 except the provider outage, and no number or citation result got worse.

**Sample-size caveat.** v2 has **one** 24-run set; v1 has **two**. Per-case figures in v2 rest on 3 runs, so small differences (for example 2.17 → 2.0 LLM calls for `live-apple-growth-vs-margin`) are within normal model variation.

## 6. Offline re-score of baseline v1 under evaluator 2

Before v2 was recorded, the saved v1 reports were re-scored offline with evaluator 2, from saved artifacts only and with no API calls (details in ADR-0007 and `docs/PROGRESS.md`, 2026-10-06).

- **35** historical final reports were re-scored. The other 13 of the 48 results had no report text: 12 by design (no company, or an unknown ticker) and 1 HTTP 503 error.
- **Exactly 3** changed, all **fail → pass**, all the known date-fragment false positives:
  - q2 `20260930-144448`;
  - q2 `20261001-154127`;
  - q3 `20260930-144802`.
- No previously passing report became a failure, and no non-date number or citation result changed.
- Under evaluator 2, the historical v1 runs would have scored **24/24** where reports were evaluable (both run sets). This re-score does not replace baseline v1; it shows that the fix is isolated.

## 7. What this baseline is for

- **Baseline v2 is the Phase 1 comparison baseline for Phase 2.** The tool-calling agent will be measured with evaluator 2 on the same eval cases, and compared against this file with `evals/report.py`.
- **Baseline v1 stays the historical pre-fix record.** Neither its files nor its numbers are rewritten.
- Run folders (`runs/`) are not in git. Re-generating the per-case report needs the local `runs/` folder, as for v1.
