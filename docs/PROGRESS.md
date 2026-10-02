# Progress log

Update at the end of every working session: what was done, what's next, open issues.

---

## 2026-10-01 — Phase 1 baseline recorded; ready to start Phase 2

### Done
- Owner recorded the three golden runs (`apple_revenue`, `apple_growth_comparison`, `largest_year`) and two eval baselines (`--repeat 3` on 2026-09-30 and 2026-10-01). Both: **22/24**.
- Golden replays verified: 75 offline tests passed with the golden fixtures, now 77 with the eval-report tests.
- Baseline analysed and documented in `docs/baselines/PHASE-1-BASELINE.md`, with every failure classified:
  - **3 date false positives:** the checker reads the digits of ISO dates as figures. Prompt rule 4 and the checker contradict each other.
  - **1 provider outage:** Gemini HTTP 503 persisted after 3 retries.
  - **0 real grounding failures in final reports;** 1 genuine first-draft slip ("23%" for 23.97%) was caught and corrected.
- New `evals/report.py`: a per-case breakdown (numbers, final grounding, first-draft pass, unmatched-number kinds, LLM calls, provider retries, latency, cost). Phase 2 will use it to compare the two modes.
- `q2-msft-vs-alphabet` relabelled as a structural case: it has no expected values to hand-verify.
- Docs: the test command is `uv run python -m pytest` (the owner found plain `uv run pytest` doesn't work on their Windows setup).
- Answered open questions: Test 2's third call was `write_fix` ("23%"); all `SourceUnavailable` retries were Gemini 503s, never sec.gov.

### Owner actions still open
- Hand-check five numbers against the 10-Ks (`docs/baselines/PHASE-1-BASELINE.md` §4), then set `verified = true` in the q1 and q3 case files.
- Decide whether to fix the checker's date handling, and when (§5 of the baseline doc). It is deliberately not fixed yet.

### Next
- Phase 2, step 1: tool-calling types and adapter support (`docs/design/PHASE-2.md` §8).

---

## 2026-09-29 — Phase 1 validated live; Phase 2 designed (not built)

### Phase 1 validation evidence (owner, live SEC data + Gemini)
| Test | Question | Result | Numbers checked | LLM calls | Est. cost |
|---|---|---|---|---|---|
| 1 | How did Apple's revenue and net margin evolve over the last 5 fiscal years? | PASS | 13, 0 issues | 2 | $0.0017 |
| 2 | Compare Apple's revenue growth with net margin over the last five years. | PASS | 14, 0 issues | 3 | $0.0034 |
| 3 | Which year had the largest decline in revenue? (no company) | PASS: no company guessed, no data fetched | — | 1 | $0.0005 |

Apple FY2021–FY2025 values and the derived margins/growth rates were independently recomputed and match. Verdict: Phase 1 complete (see `docs/design/PHASE-2.md` §1).

### Done this session
- ADR-0006 (value vintage: "as most recently reported"); every report now states the policy (en/pt).
- Regression protection:
  - `fra golden record` freezes a validated live run (trimmed real SEC data + the real LLM outputs) into `tests/fixtures/golden/<name>/`; `tests/regression/test_golden_runs.py` replays it offline and requires identical companies, values, indicators, sources, validation result and call count.
  - The machinery is itself tested on synthetic data.
  - Live questions 2 and 3 added as eval cases.
- Phase 2 design written: `docs/design/PHASE-2.md`.

### Owner actions before Phase 2 code (all done 2026-09-30 / 2026-10-01; kept for history)
1. **Freeze the three validated runs as golden tests** (use your actual run folder names):
   ```
   uv run fra golden record runs/<test-1-folder> --name apple_revenue_margin_5y
   uv run fra golden record runs/<test-2-folder> --name apple_growth_vs_margin_5y
   uv run fra golden record runs/<test-3-folder> --name no_company_followup
   uv run pytest
   git add tests/fixtures/golden && git commit -m "Golden runs from Phase 1 live validation"
   ```
2. **Record the Phase 1 eval baseline** (also runs Q2, Q3 and the advice case live for the first time):
   ```
   uv run python evals/run_evals.py --repeat 3
   ```
   Commit the file it writes in `evals/results/`.
3. In the Test 2 trace, check whether the third LLM call was `plan_repair` or `write_fix`, and note it here. Check whether the `SourceUnavailable` retries were for sec.gov or the LLM endpoint.
4. Decide the three questions in `docs/design/PHASE-2.md` §9.

---

## 2026-09-27 — Phase 1 built (offline-verified)

### Done
- Decisions recorded as ADR-0001 … ADR-0005 (LLM provider, data source and CVM path, no-frameworks policy, workflow-before-agent, report language).
- Data layer: `HttpClient` (allowlist, rate limit, retries, SQLite cache), `FinancialDataProvider` interface, EDGAR provider (tag fallback, annual filter, dedupe by latest filing, fiscal-year labelling), ticker resolution.
- Formula registry (10 indicators, one fixed definition each).
- LLM layer: provider-neutral types, OpenAI-compatible adapter over `httpx`, structured output with one repair attempt, price table.
- Workflow: plan → execute → write → validate (one corrective retry) → render; bilingual output; budget limit; JSONL trace.
- CLI: `ask`, `trace`, `cache clear`.
- Evals: checker + runner + 6 cases (Q1 en/pt, Q2, Q3, Q5 advice, Q5 unknown ticker).
- 68 offline tests passing (unit, integration with fakes, full stack with mock transports).

### Not yet verified — needs the first live run on the owner's machine
The build environment could not reach sec.gov or Google's API, so:
1. **No live run has happened yet.** The first `uv run fra ask …` is the real integration test.
2. **Gemini's compatibility endpoint** has not yet been confirmed to accept our `json_schema` requests and `reasoning_effort`. Automatic fallbacks exist (they are logged in the trace as `llm_fallback`).
3. **Eval expected values are unverified** (`verified = false` in the case files). They came from memory of published results and must be checked against the actual 10-Ks before they count.

### Next (in order)
1. First live run: `uv run fra ask "How did Apple's revenue and net margin evolve over the last 5 fiscal years?"`, then `uv run fra trace runs/<folder>`. Check the numbers against Apple's 10-K.
2. If the model ID or endpoint fails, fix `.env` (the model ID may have changed) and record what happened here.
3. Verify eval expected values against the filings; set `verified = true`; add values for Q2 and Q3 (latest fiscal years).
4. Run the eval suite 3 times, record the pass rate and cost here.
5. Then start Phase 2 (tool-calling agent), beginning with an explanation of tool calling before any code.

### Open issues / ideas
- The validator skips written-out numbers ("three billion"); consider a check if the evals show the model using them.
- Consider caching LLM responses for evals (deterministic re-runs at zero cost) if eval runs start hitting free-tier limits.
