# Number checker: dates read as financial figures

*Status: implemented and verified (ADR-0007). Decided 2026-10-05: the owner chose option B. Implemented in commit `b2981cc` (`src/fra/agent/validate.py` only); 39 targeted and 106 full-suite tests passed; an offline re-score of baseline v1 changed exactly the 3 known date false positives (fail → pass) and nothing else. Baseline v2 recorded 2026-10-06 on evaluator 2 (`docs/baselines/PHASE-1-BASELINE-V2.md`). The design below is kept as written before implementation.*

## 1. The bug

In the Phase 1 baseline v1 (22/24; `docs/baselines/PHASE-1-BASELINE.md`), three of the four failures were not number errors. The number checker (`src/fra/agent/validate.py`) flagged pieces of **dates** as unmatched financial figures:

| Run | Text in the final report | Flagged as unmatched |
|---|---|---|
| q2 (2026-09-30) | "…fiscal year ended on 2026-06-30, while Alphabet's latest fiscal year ended on 2025-12-31" | `30`, `12`, `31` |
| q2 (2026-10-01) | same pattern | `30`, `12`, `31` |
| q3 (2026-09-30) | "…for the period ending 2025-01-26" | `26` |

Every financial figure in those reports (17.79%, 15.09%, 46.78%, 32.03%, 0.07x, 0.11x, 4.44x, 91.87%, $60.85 billion …) matched the data. The model made no grounding error; the checker was wrong.

## 2. Root cause

Four parts of Phase 1 combine to produce it:

1. **The writer is given dates.** `writer_payload()` in `workflow.py` (line 304) sends every value's `period_end` as an ISO date, e.g. `"period_end": "2026-06-30"`.
2. **The writer is told to use them.** `writer.md` rule 4 asks the model to mention that fiscal years end on different dates when companies are compared.
3. **The number finder splits dates into numbers.** In `validate.py`, `_pattern()` (lines 46–51) only rejects a match preceded by a letter, digit, dot or comma: `(?<![A-Za-z\d.,])`. A hyphen, slash or space is allowed, so `2026-06-30` yields three numbers: `2026`, `06`, `30`.
4. **The skip rule was built for other cases.** `parse_numbers()` (lines 77–79) skips unit-less integers that look like years (1990–2100) or small counts (≤ 10). That removes `2026`, `06` and `01`. It does not remove a day or month above 10.

The surviving pieces reach `check_text()` (lines 125–131). There they are compared with the pool of computed values (full-dollar amounts and ratios such as 0.07x), nothing is within ±0.5 of 30, and they are reported as "Number not found in source data".

**It is not specific to ISO dates.** In the current code, `June 30, 2025`, `Jun. 30, 2025`, `30 de junho de 2025`, `30/06/2025` and `06/30/2025` all produce a flagged `30`.

**Why the failures were intermittent.** The model only sometimes writes the dates. When the first draft is flagged, the corrective call passes only if the model *deletes* the dates. All 6 q2 first drafts in the baseline were flagged, and the passing q2 reports are the ones where the correction removed information the prompt asked for. Only companies whose fiscal year ends on a day or month above 10 are affected: Microsoft (June 30), Alphabet (December 31), NVIDIA (late January).

## 3. What the checker guarantees today

For the title, summary and every finding:

- Every number is matched to a value the code computed, within the rounding the text implies. Excluded are years 1990–2100 and unit-less integers ≤ 10.
  - A percentage is matched against indicators displayed as percentages.
  - Anything else is matched against reported figures and the other indicators.
- Every finding that contains a number cites at least one source, and every cited ID exists.

It does **not** guarantee:
- correct attribution (the value only has to exist *somewhere* in the data);
- signs (values are compared as absolute numbers);
- qualitative claims;
- numbers written in words.

It does not check dates at all: a wrong date currently fails only by accident.

## 4. Alternatives considered

| | Approach | Why not chosen / chosen |
|---|---|---|
| **A** | Recognise dates and remove them before extracting numbers | Fixes the false positives, but makes dates a **blind spot**: a wrong fiscal year end would pass, where today it fails by accident. |
| **B** | **A, plus validate each recognised date against dates in the source data** | **Chosen.** See §5. |
| **C** | Skip every unit-less integer from 11 to 31 | One-line change, but it lets real errors through ("a ratio of 26", "26x") and hides the cause instead of handling it. |
| **D** | Stop the model writing dates (change writer rule 4, or have code fill in dates) | Changes the writer prompt and the model's behaviour, not the evaluator. That breaks comparability with baseline v1, and it is outside the scope of this fix. It is also not deterministic: a model that writes a date anyway fails as before. |

## 5. Decision: option B, and why

**Dates are recognised as dates and checked deterministically against the dates present in the source data; everything else goes through the existing number checker unchanged.**

- **It fixes the cause.** Dates are a different kind of fact from financial figures and get their own handling.
- **It keeps the guarantee instead of weakening it.** Option A would silently stop checking dates; B checks them properly, consistent with the project's rule that every factual detail in the prose must trace to the data.
- **It is deterministic and contained.** Regular expressions plus Python's calendar validation, all inside `validate.py`. No change to prompts, workflow, renderer, data layer or LLM layer.
- **It fails safe** (§6.3).
- **It is explainable in one sentence:** numbers are matched to computed values; dates are matched to the dates in the filings data.

## 6. Requirements for the implementation

### 6.1 Deterministic validation against source data

- A recognised date is accepted only if it equals a date in the run's `ResearchData`:
  - a value's `period_end`;
  - a value's `period_start`;
  - a source's filing date (`filed`).
- A date written without a year (e.g. "June 30") is accepted only if its month and day match one of those dates.
- A recognised date that matches nothing is reported with its own message, **"Date not found in source data"**, separate from "Number not found in source data".
- No LLM call, no fuzzy matching, no "nearby date" tolerance: same inputs, same verdict.

### 6.2 Recognised formats (strict, calendar-validated)

| Language | Formats |
|---|---|
| Both | ISO `YYYY-MM-DD` |
| English | `June 30, 2026`, `Jun. 30, 2026`, `June 30` (no year), `30 June 2026`, `06/30/2026` (month first) |
| Portuguese | `30 de junho de 2026`, `30 de junho`, `30/06/2026` (day first) |

- Each candidate must be a real calendar date, checked with Python's `datetime`. "June 31" or `2025-13-01` are not dates.
- Slash dates are read in the report language's order. They are not guessed from context.
- A month name followed by a number is not a date if a `%`, a scale word (billion, bilhões …) or a decimal follows it.

### 6.3 Fail safe

- **Anything not recognised as a valid date falls through to the existing number checker, exactly as today.** That covers unknown formats ("6/30/25", "30.06.2026", "the 30th of June"), invalid dates and partial patterns.
- The consequence of a gap in date recognition is therefore a false positive (a run flagged that should pass), never a false negative (an error that slips through).

### 6.4 Counting

- `numbers_checked` keeps its meaning: financial figures only. Dates no longer count toward it.
- A new counter, `dates_checked`, counts recognised dates.
- The golden runs' expected `numbers_checked` values (13 and 14) remain valid, because their reports contain no dates.

## 7. Expected behaviour after the fix

- The three baseline-v1 failures above pass: their dates (2026-06-30, 2025-12-31, 2025-01-26) are period ends in the data.
- A wrong date ("Alphabet's fiscal year ended 2025-06-30") fails, as a *date* issue.
- Every financial-number check behaves exactly as before, including numbers written right next to a date ("On 2026-06-30, revenue was $250.00 billion" still fails if $250.00 billion is not in the data).
- First drafts mentioning correct dates pass, so the correction call should no longer be triggered by dates. That lowers LLM calls, cost and latency for cases with non-December year-ends. The corrected baseline must measure this rather than assume it.

## 8. Risks and known limitations

| Risk / limitation | Mitigation or status |
|---|---|
| **Over-matching:** a date pattern that is too loose could hide a real financial number | Strict patterns, calendar validation, and the exclusion rule in §6.2; tests in §9 group 3 prove numbers next to dates are still checked |
| **Under-matching:** formats not listed stay false positives | Accepted; fails safe by design (§6.3) |
| **Attribution gap:** a date matching *any* allowed date passes, even if attributed to the wrong company | Same limitation the number checker already has; documented, not addressed here |
| **New failure category:** a correct date not present in the data (e.g. a quarter end) is flagged | Intended: the writer only receives period ends and filing dates, so any other date is not grounded |
| **Day/month order** in slash dates (06/07/2026) | Read strictly in the report language's order |
| **"fiscal 2025-26"** style year ranges are not dates and remain a false positive | Known, out of scope |
| **Scope creep** | This change touches only `validate.py`, its tests and the documentation listed in §10 |

## 9. Tests to write before the implementation

1. **Reproduction:** the exact sentences from the three failing baseline reports, with minimal data containing the matching period ends. They must fail on today's code and pass after the fix.
2. **Formats:** each format in §6.2, in English and Portuguese, accepted when the date is in the data.
3. **Financial errors still caught:**
   - a wrong figure after a date ("On 2026-06-30, revenue was $250.00 billion");
   - "2026-06-30: 47.78%" fails while "2026-06-30: 46.78%" passes;
   - "$31 billion", "30%", "12.5" and "a ratio of 26" are still checked as numbers.
4. **Date grounding:**
   - a valid date not in the data (`2026-06-29`) is reported as a date issue;
   - "June 30" fails when no date in the data falls on June 30.
5. **Fail safe:** "June 31, 2026", "2025-13-01", "fiscal 2025-26" and "30/45" are not treated as dates and behave as they do today.
6. **Counting:** dates are excluded from `numbers_checked` and counted in `dates_checked`; existing count assertions still hold.
7. **Regression:** the full suite, including the three golden replays, passes with **no change to golden expected values**.

## 10. What must not change

- **Golden expected financial values** and any other golden expectations.
- **Eval case expectations.**
- **Writer and planner prompts, workflow, renderer, data and LLM layers.**
- **Phase 1 baseline v1:** `docs/baselines/PHASE-1-BASELINE.md` and the two results files in `evals/results/` (2026-09-30 and 2026-10-01). These remain the historical pre-fix record.

The documentation to update with the fix: an ADR recording this decision; `docs/ARCHITECTURE.md` (known limitations); `docs/LEARNING_NOTES.md`; `docs/PROGRESS.md`; and a "date not found" category in `evals/report.py`.

## 11. Baselines: v1 stays, v2 is recorded after the fix

1. **Freeze v1** before the fix commit: `git tag phase1-baseline-v1`. Baseline v1 (22/24, both runs) remains the historical pre-fix baseline and is never rewritten.
2. **Commit the fix separately,** with its tests, the ADR and the documentation updates.
3. **Re-score v1 offline.** Run the new checker over the 48 saved v1 reports, with no API calls. Expected: exactly the 3 date failures flip to pass and nothing else changes. Any other difference is a bug in the fix.
4. **Record baseline v2 live** with `--repeat 3` on the fixed commit, then write the v2 report (`evals/report.py`) with a v1 → v2 comparison by dimension. Results files must record which checker version produced them.
5. **Tag `phase1-baseline-v2`.** The Phase 1 vs Phase 2 comparison uses v2 only.
