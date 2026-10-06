# ADR-0007 — Dates in the prose are validated as dates, not as financial numbers

- Status: accepted and implemented (commit `b2981cc`)
- Date: 2026-10-06
- Full analysis: `docs/design/NUMBER-CHECKER-DATES.md`

## Context

In the Phase 1 baseline v1 (22/24 in both runs; `docs/baselines/PHASE-1-BASELINE.md`), three of the four failures were not number errors. The grounding checker (`src/fra/agent/validate.py`) read the digits of ISO dates as financial figures:

- "2026-06-30" and "2025-12-31" (q2, two runs) were flagged as the numbers `30`, `12` and `31`;
- "2025-01-26" (q3, one run) was flagged as `26`.

Every financial figure in those reports matched the data.

**Root cause.** Four Phase 1 behaviours combine:

1. The writer receives `period_end` dates.
2. Writer rule 4 asks it to mention them when fiscal years differ.
3. The number finder splits `2026-06-30` into `2026`, `06` and `30`.
4. The skip rule (years 1990–2100 and integers ≤ 10) removes the year and small pieces, but not a day or month above 10.

The more faithfully the model follows the prompt, the likelier it fails. Only companies with non-December fiscal years are affected. The checker also did not check dates at all: a wrong date failed only by accident.

## Decision

**Option B.** Recognise dates as dates, check each one deterministically against the dates in the run's data, and keep them out of the financial-number check. Everything else goes through the existing number checker unchanged.

- **Formats.**
  - Both languages: ISO `YYYY-MM-DD`.
  - English: `June 30, 2026`, `Jun. 30, 2026`, `June 30`, `30 June 2026`, `MM/DD/YYYY`.
  - Portuguese: `30 de junho de 2026`, `30 de junho`, `DD/MM/YYYY`.
  - Slash dates are read in the report language's order, never guessed.
- **Calendar check.** Each candidate must be a real date (Python `datetime`). "June 31" and `2025-13-01` are not dates.
- **What a date must match.** A value's `period_end` or `period_start`, or a source's filing date (`filed`). A date without a year must match one of them by month and day. A recognised date that matches none is reported as **"Date not found in source data"**.
- **Fail safe.** Anything not recognised as a valid date stays in the text and goes to the number checker exactly as before. A gap in date recognition can only cause a false positive, never let an error through.
- **Counting.**
  - `numbers_checked` counts financial figures only.
  - A new `dates_checked` counts recognised dates.
- **Unchanged.** Number extraction, the skip rule (no blanket skip of 11–31) and the citation rules. A finding still needs a citation when it contains a financial number; dates do not add a citation requirement.

## Alternatives not chosen

| | Approach | Why not |
|---|---|---|
| A | Recognise dates and drop them | Fixes the false positives but makes dates a blind spot: a wrong fiscal year end would pass |
| C | Skip every unit-less integer from 11 to 31 | Lets real errors through ("a ratio of 26") and hides the cause |
| D | Stop the writer mentioning dates | Changes the prompt and the model's behaviour, breaks comparability with baseline v1, and still fails whenever the model writes a date anyway |

## Consequences

- **Verification at `b2981cc`.**
  - `tests/unit/test_validate_dates.py` + `tests/unit/test_validate.py`: 39 passed.
  - Full suite: 106 passed, including the three golden replays with unchanged expected values.
- **Offline re-score of baseline v1** (saved artifacts only, no API calls):
  - 35 final reports re-scored; exactly 3 changed, all fail → pass, all the known date false positives.
  - No passing report became a failure, and no non-date result changed.
  - 13 of the 48 baseline results have no report text: 12 by design (no company, or an unknown ticker) and 1 HTTP 503 error.
  - With the corrected checker, each baseline run would score 24/24.
- **Evaluator version.** Eval result files now record `evaluator_version` (`fra.evaluation.EVALUATOR_VERSION`).
  - Version 2 is this checker.
  - Files without the field, which are the baseline v1 files, were scored by version 1.
  - `evals/report.py` shows the version per file and has a "date not in source data" category.
- **Baselines.**
  - Baseline v1 stays the historical pre-fix record and is never rewritten.
  - Baseline v2 was recorded live with this checker on 2026-10-06 (`docs/baselines/PHASE-1-BASELINE-V2.md`): 23/24, the one failure an HTTP 503 from the provider.
  - Baseline v2 and all Phase 2 comparisons use evaluator 2 only.
- **New failure category, intended.** A correct date that is not in the data (a quarter end, say) is flagged, because the writer only receives period ends and filing dates.
- **Known limitations.**
  - Attribution is not checked: a date matching *any* source date passes, the same limitation the number checker has.
  - Formats not listed stay false positives (e.g. "6/30/25", "30.06.2026", "the 30th of June", "fiscal 2025-26").
  - Month names are only recognised in the report's own language.
