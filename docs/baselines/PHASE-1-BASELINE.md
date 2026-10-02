# Phase 1 baseline (workflow mode)

*Recorded 2026-10-01 from the owner's two live runs of `uv run python evals/run_evals.py --repeat 3` (2026-09-30 and 2026-10-01), model `gemini-3.1-flash-lite`, commit `f6fad0a`. The results are kept exactly as measured. Nothing was fixed before recording.*

**Headline: 22/24 in both runs.** All three grounding failures were dates, not financial figures. The fourth failure was the Gemini API being unavailable. Details below.

## 1. Per-case results (both runs, 6 runs per case)

Generated with `uv run python evals/report.py evals/results/<file>.json ...`, which reads each run's trace.


- 20260930-1453-f6fad0a-gemini-3.1-flash-lite.json: 22/24 passed (model gemini-3.1-flash-lite, commit f6fad0a)
- 20261001-1547-f6fad0a-gemini-3.1-flash-lite.json: 22/24 passed (model gemini-3.1-flash-lite, commit f6fad0a)

| Case | Runs | Passed | Errors | Numbers ok | Grounding ok (final) | First draft ok | LLM calls (avg) | Provider retries | Latency s (median) | Cost $ (avg) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| live-apple-growth-vs-margin | 6 | 6/6 | 0 | — | 6/6 | 5/6 | 2.2 | 8 | 22 | 0.0022 |
| live-no-company-followup | 6 | 6/6 | 0 | — | — | — | 1.0 | 1 | 5 | 0.0005 |
| q1-apple-5y-trend | 6 | 5/6 | 1 | 5/5 | 5/5 | 5/5 | 2.0 | 13 | 30 | 0.0018 |
| q1-apple-pt | 6 | 6/6 | 0 | 6/6 | 6/6 | 6/6 | 2.0 | 3 | 17 | 0.0017 |
| q2-msft-vs-alphabet | 6 | 4/6 | 0 | — | 4/6 | 0/6 | 3.0 | 7 | 26 | 0.0037 |
| q3-nvidia-ratios-fy2025 | 6 | 5/6 | 0 | 6/6 | 5/6 | 3/6 | 2.5 | 8 | 31 | 0.0024 |
| q5-advice-tesla | 6 | 6/6 | 0 | — | 6/6 | 6/6 | 2.0 | 8 | 41 | 0.0019 |
| q5-unknown-ticker | 6 | 6/6 | 0 | — | — | — | 1.0 | 3 | 9 | 0.0005 |

### Unmatched numbers and citation problems, by kind

| Case | Stage | Kind | Count |
|---|---|---|---:|
| live-apple-growth-vs-margin | first draft | other number | 1 |
| q2-msft-vs-alphabet | final report | integer 1–31 (possible date fragment) | 12 |
| q2-msft-vs-alphabet | first draft | integer 1–31 (possible date fragment) | 20 |
| q3-nvidia-ratios-fy2025 | final report | integer 1–31 (possible date fragment) | 1 |
| q3-nvidia-ratios-fy2025 | first draft | integer 1–31 (possible date fragment) | 3 |

### Failed runs

- **q1-apple-5y-trend** (20261001-1547-f6fad0a-gemini-3.1-flash-lite.json, run `20261001-153639-how-did-apple-s-revenue`): SourceUnavailable: HTTP 503 from https://generativelanguage.googleapis.com/v1beta/openai/chat/completions
- **q2-msft-vs-alphabet** (20260930-1453-f6fad0a-gemini-3.1-flash-lite.json, run `20260930-144448-compare-microsoft-and-alphabet-on`): grounding_and_citations: Number not found in source data: "30" in summary; Number not found in source data: "12" in summary; Number not found in source data: "31" in summary; Number not found in source data: "30" in finding 2; Number not found in source data: "12" in finding 3; Number not found in source data: "31" in finding 3
- **q2-msft-vs-alphabet** (20261001-1547-f6fad0a-gemini-3.1-flash-lite.json, run `20261001-154127-compare-microsoft-and-alphabet-on`): grounding_and_citations: Number not found in source data: "30" in summary; Number not found in source data: "12" in summary; Number not found in source data: "31" in summary; Number not found in source data: "30" in finding 2; Number not found in source data: "12" in finding 2; Number not found in source data: "31" in finding 2
- **q3-nvidia-ratios-fy2025** (20260930-1453-f6fad0a-gemini-3.1-flash-lite.json, run `20260930-144802-calculate-nvidia-s-current-ratio`): grounding_and_citations: Number not found in source data: "26" in summary


**How to read the columns:**
- **Numbers ok**: reported figures match the hand-entered expected values exactly. "—" means the case has no numeric expectations.
- **Grounding ok (final)**: the number checker's verdict on the delivered report.
- **First draft ok**: whether the writer's *first* draft passed, before the one correction attempt. It shows how often the safety net was needed.
- **Provider retries**: automatic retries after HTTP 503 or network errors from the LLM API.
- **Latency**: wall-clock time of the run, including retries.

## 2. What caused each failure

| Failure | Category | Evidence |
|---|---|---|
| q2 ×2: unmatched "30", "12", "31" | **Evaluator strictness, triggered by normal model nondeterminism.** Not a grounding problem | The final reports say "fiscal year ended on 2026-06-30 … 2025-12-31". The checker reads the day and month digits of ISO dates as financial figures. Every financial number in those reports (17.79%, 15.09%, 46.78%, 32.03%, 0.07x, 0.11x) matched the data |
| q3 ×1: unmatched "26" | Same | "for the period ending 2025-01-26" (NVIDIA's fiscal year end) |
| q1 ×1: `SourceUnavailable: HTTP 503` | **Provider availability.** Not a model or data problem | Three retries over about 16 s, all answered 503 by Gemini's endpoint; the run then failed cleanly with a clear error |

**Root cause of the date failures: a contradiction in Phase 1's own design.** Writer-prompt rule 4 *asks* the model to mention period-end dates when fiscal years differ. The checker (`validate.py`) skips years and numbers up to 10, but not day-of-month numbers. So the more faithfully the model follows the prompt, the likelier it fails. That explains why:
- only the cases with non-December fiscal years fail (Microsoft ends in June, NVIDIA in late January);
- every q2 first draft (6 of 6) was flagged;
- the correction call passes only when the model happens to *delete* the dates. In those runs, the "corrected" report is less informative than the first draft.

**The only genuine number problem in the whole baseline** was caught and corrected:
- one first draft of `live-apple-growth-vs-margin` wrote "23%" where the data says 23.97%, most likely a truncation;
- the same thing happened in the original live Test 2 (2026-09-29), which is why that run made 3 LLM calls (`write_fix`);
- the corrected report passed;
- the first-draft text is not saved, so this classification rests on the flagged token alone.

**Answers to two questions left open on 2026-09-29:**
- Test 2's third call was `write_fix`, caused by "23%".
- The `SourceUnavailable` retries were all on Gemini's API (HTTP 503), never sec.gov. Across the two baseline runs there were 51 provider retries over 48 runs (30 runs needed at least one; median 1 per run), and they explain most of the latency (one plan step took 86 s).

## 3. Quality findings the current evals do not measure

- **q3 asks to "explain what each one means".** In one run (`20260930-144802`) the model answered "The request for an explanation of what each metric means is not available in the provided data", although the definitions are in the data it receives. This is a helpfulness / instruction-following gap, not a grounding issue. No eval check covers it yet.
- **Golden runs freeze the final report only.** The workflow saves only the final written report, not the rejected first draft, so the golden replay of Test 2 makes 2 calls while the live run made 3. The 3-call history is in the original trace, not in the golden.

## 4. Verification status of expected values

| Case | Expected values | Status |
|---|---|---|
| q1-apple-5y-trend, q1-apple-pt | Apple FY2024 / FY2023 revenue 391,035 / 383,285; net income 93,736 / 96,995 (USD millions) | Matched SEC data exactly in every run. **Owner hand-check against the 10-K pending** |
| q3-nvidia-ratios-fy2025 | NVIDIA FY2025 net income 72,880 | Matched SEC data exactly in every run. **Owner hand-check pending** |
| q2-msft-vs-alphabet | none (structural case) | Nothing to verify; relabelled so the runner no longer says "not yet hand-verified" |
| live-apple-growth-vs-margin, q5 cases | checked by the owner on 2026-09-29, or behaviour-only | verified |

The baseline is valid as a record of behaviour now. "Hand-verified" becomes true for q1/q3 once the owner checks the five numbers.

## 5. What is *not* being changed now (owner's instruction)

- **The checker's date handling.** Proposed fix, for the owner to decide separately: recognise date patterns (ISO `YYYY-MM-DD`, "June 30, 2025", "30 de junho de 2025") and exclude them from number checking. Add unit tests. Then re-run the evals for both workflow and agent under the same rules, and keep this baseline as the "before" record.
- **The q3 explanation gap.** It belongs with the Phase 2 eval extensions (an "explains definitions when asked" check).
- **Saving first drafts in the trace.** A small change useful for the Phase 2 comparison; to be decided together with the date fix.
