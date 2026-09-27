# Progress log

Update at the end of every working session: what was done, what's next, open issues.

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
