# Financial Research Agent

A command-line research assistant that answers questions about US public companies' financials with **numbers you can trace to SEC filings**. Figures come from SEC EDGAR, ratios are computed by code, and the numbers and dates in the AI-written narrative are checked against the source data before the report is saved. The checks have known blind spots, listed [below](#limitations).

> **Status.** The product is complete: Phases 1, 2 and 2.5 are merged (tag `phase2.5-complete`), with 1,088 offline tests passing. The validation milestone is not complete: its financial-correctness pilot collected reference data for nine companies but was **not scored**, so no accuracy result exists. See [`docs/PROJECT-STATUS.md`](docs/PROJECT-STATUS.md). This is a learning and portfolio project, not production software.

## What it does

```text
uv run fra ask "How did Apple's revenue and net margin evolve over the last 5 fiscal years?"
```

Each run writes a Markdown report to `runs/<timestamp>-…/`:

- a summary and key findings written by the LLM, each finding citing its sources;
- data tables with period-end dates, and indicators with their exact formulas;
- data limitations and the result of the automatic checks;
- links to the SEC filings used;
- the run's tokens and estimated cost, and a disclaimer.

Five recorded runs (workflow in English and Portuguese, an advice request, an agent clarification and a chat follow-up) are in [`examples/`](examples/), with an [offline demo](examples/DEMO.md) that needs no API key or network.

Reports can be written in English (default) or Portuguese (`--lang pt`). Questions asking for investment advice get a notice that the tool does not give advice, never a buy, sell or hold recommendation.

### Three ways to ask

| Command | How it researches | When to use it |
|---|---|---|
| `fra ask "…"` | **Workflow** (default): one LLM call turns the question into a structured plan, code fetches the data, one LLM call writes the narrative | Cheapest and most predictable |
| `fra ask "…" --mode agent` | **Agent**: the LLM calls three data tools (`resolve_company`, `get_financials`, `calculate_indicators`) until it has enough, or asks a clarifying question | When a name is ambiguous ("Johnson"); about twice the cost |
| `fra chat` | The agent, over several turns: follow-ups ("And its net margin?", "Compare it with Microsoft") and answers to clarifying questions | Exploring one company or a comparison step by step |

### What it covers

- **Companies:** SEC filers that report US-GAAP XBRL financial statements in USD; up to 3 per question.
- **Periods:** annual (fiscal-year) values, up to 10 years.
- **13 metrics:** revenue, gross profit, operating income, net income, operating cash flow, capital expenditure, total assets, total liabilities, stockholders' equity, current assets, current liabilities, long-term debt, cash.
- **10 indicators,** computed by code from a fixed formula registry: gross, operating and net margin; revenue and net income growth (year on year); ROE; ROA; current ratio; debt-to-equity; free cash flow.

Not covered: quarterly or trailing-twelve-month figures, segments, per-share data, share prices or valuation, forecasts, filing text (such as risk factors), IFRS/20-F filers, non-USD reporting, Brazilian (CVM) companies.

## How it works

The design principle: **the LLM handles language, code handles facts.** The model interprets the question and writes the explanation; Python does everything that has a correct answer.

```text
                       ┌─ workflow (default): [PLAN · LLM] → [EXECUTE · code]
question ──► research ─┤
                       └─ agent (--mode agent, fra chat): LLM ⇄ tools (code) until it finishes or asks
                │
                ▼  the same structured data in both modes
          [WRITE · LLM] → [VALIDATE · code] → [RENDER · code] → report.md / report.json / trace.jsonl
                              │
                              └─ unmatched number or date → one correction call, then re-validate
```

- **Data:** SEC EDGAR `companyfacts` and the ticker list, through one HTTP client with an allowlist, a rate limit, retries and a SQLite cache.
- **The LLM never supplies a figure.** Tool arguments cannot carry a financial value, a company id is accepted only after it was resolved in the current run, and every value in a report comes from the data with its source filing.
- **Validation:** numbers and dates in the report's title, summary and findings must match the data; citations must exist. One correction call is allowed. Not all model-written text is checked (see [Limitations](#limitations)).
- **Rendering:** tables, source lists and the disclaimer are produced by code, never by the model.
- **Chat:** each turn is a fresh agent run. Code adds a labelled context block (companies, metric names, fiscal years; no figures) instead of replaying earlier messages, and a small state machine handles answers to clarifying questions ([ADR-0009](docs/decisions/ADR-0009-chat-structured-context.md)).
- **Tracing:** every run records its HTTP requests, LLM calls, tokens, estimated cost and validation result (`fra trace`).

The workflow stayed the default after the agent was evaluated: the agent was as accurate, at about twice the cost, and its measured advantage was asking which company an ambiguous name meant ([ADR-0008](docs/decisions/ADR-0008-agent-design-and-default-mode.md)).

Details: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) (modules, data flow, operational behaviour) and the decision records in [`docs/decisions/`](docs/decisions/).

| | Choice | Why |
|---|---|---|
| Data | SEC EDGAR XBRL APIs | Official, free, no key, citable |
| LLM | Gemini (`gemini-3.1-flash-lite`, free tier) through an OpenAI-compatible adapter | $0 to develop; provider and model come from configuration |
| Stack | Python 3.12, `httpx`, `pydantic`, `python-dotenv`; `pytest` for tests | Small and explainable; no agent frameworks ([ADR-0003](docs/decisions/ADR-0003-no-frameworks-dependency-policy.md)) |

## Evidence: what has been verified

All figures below are from recorded live evaluations with `gemini-3.1-flash-lite`; costs are estimates at list prices (development used the free tier).

| Evaluation | Result |
|---|---|
| Phase 1 workflow, baseline v2 (8 cases × 3) | 23/24; the one failure was a provider outage (HTTP 503). 0 number, date or citation failures. About $0.0013 per question ([baseline](docs/baselines/PHASE-1-BASELINE-V2.md)) |
| Phase 2 agent vs workflow campaign (2026-10-16) | Acceptance gate passed: agent 24/24 against the workflow's 23/23, no grounding failures, 1.95× the cost. On an ambiguous "Johnson", the agent asked which company 3/3 times; the workflow assumed J&J 3/3 times |
| Phase 2.5 chat evaluation (2026-10-20) | 18/18 completed conversations passed (40/40 turns on every check). 5 of 23 conversations could not complete because of provider outages; 32 reports, all grounded on the first draft |

Offline: 1,088 tests (unit, integration with fakes, golden replays of hand-checked runs, page snapshots, checks on the recorded examples, the pilot tools); no test touches the network. Last full run: 1,088 passed, 0 skipped, 0 failed (2026-12-10).

Attribution in the published examples was checked offline (2026-12-10): all 55 numbers in their prose match the company, fiscal year, metric and cited source ([project status, S4](docs/PROJECT-STATUS.md#s4-attribution-check-of-the-published-examples)).

**What this evidence does not show:**

- **Breadth.** Live runs retrieved data for seven large companies only: Apple, Microsoft, Alphabet, NVIDIA, Tesla, Johnson & Johnson and Pfizer. Banks, insurers, REITs, utilities and small companies have **not** been tested; some metrics (gross profit, current assets) do not apply to them. A pilot on nine such companies collected a 144-cell reference from their filings but was not scored ([project status, S3](docs/PROJECT-STATUS.md#s3-financial-correctness-pilot)).
- **Reliability.** One model, on the free tier, where HTTP 503 outages and retries are frequent: the chat evaluation needed 103 retries for 150 calls. Runs typically take from about ten seconds to over a minute, mostly waiting on retries.
- **Scale.** Samples are small (two or three runs per scenario): evidence that the design works, not a reliability estimate.

## Limitations

- **Validation blind spots:**
  - Numbers and dates are not checked for *attribution*, so a correct value attributed to the wrong company or year would pass.
  - Signs are not checked: the checker compares absolute values, so a loss of −$2.1 billion described in the text as a profit of $2.1 billion would pass. The data tables, which code renders, show the correct sign.
  - Years, small counts (≤ 10) and written-out numbers are not checked. A number is accepted within the rounding the text itself uses, so a coarsely rounded figure passes if it is close to some value in the data.
  - Only the report's title, summary and findings are checked. Other model-written text is shown without a number check: the "Not covered by this version" lines under Data limitations (the model's list of what the data cannot answer), and the page title when no report is written (the model's restatement of the question).
  - If problems remain after the correction attempt, the summary and findings still appear first; the list of problems ("Automatic checks") comes after the data tables, and `fra ask` exits with code 2.
- **Data:** values are "as most recently reported" ([ADR-0006](docs/decisions/ADR-0006-value-vintage.md)); different XBRL tags may be joined across years for one metric (the tag is recorded per value).
- **Historical fiscal-year labels:** recent fiscal years, including the usual 5- and 10-year windows, are labelled from the filings that report them. Older periods for which no XBRL filing reports the period as its main fiscal year fall back to the calendar year in which the period ends. If a company's fiscal-year number differs from that calendar year (for example, a retailer whose year ends in January and is named after the year it began), two periods can get the same label. The earlier period's value is then shown under that label and the intended year's value is left out, with no warning. The period-end row of the data table shows the actual dates.
- **Scope:** reports may show more than was asked (all requested metrics for every year shown, formula inputs, the prior year for growth rates).
- **Chat:** only the context of one earlier turn is carried, and nothing is kept after the process ends; the precedence of a newly named company over earlier context is instructed to the model and flagged, not enforced; clarification paths T3i, T5, T6b and T8 and the `/cancel`, `/resume` and `/reset` commands are covered by offline tests only.
- **Costs** are estimates at list prices, not a bill.

## Setup

Windows (PowerShell); macOS and Linux use the same steps with `curl -LsSf https://astral.sh/uv/install.sh | sh` and `cp .env.example .env`.

1. **Install uv** (manages Python and dependencies):
   ```powershell
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
   ```
2. **Install and run the offline tests** (no keys or network needed):
   ```powershell
   cd financial-research-agent
   uv sync
   uv run python -m pytest
   ```
3. **Configure** (`Copy-Item .env.example .env`, then edit `.env`):
   - `SEC_USER_AGENT`: your name and email. The SEC requires every automated request to identify itself.
   - `LLM_API_KEY`: a Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey).
   - **What is sent to Gemini:** the text of your question, word for word, and the public SEC financial data the run uses (company names and tickers, formatted figures, indicator values and filing descriptions). In `fra chat`, each turn also sends the companies, metric names and fiscal years carried over from the previous turn. How Google uses or keeps this data is set by its terms for your account and tier, not by this project; on the free tier it may be used to improve Google's products. **Do not put personal, confidential or otherwise sensitive information in your questions.**
   - Optional: `MAX_COST_PER_RUN_USD` (default 0.10), `REPORT_LANGUAGE` (`en` or `pt`); see `.env.example` for the rest.
4. **Ask:**
   ```powershell
   uv run fra ask "Compare Microsoft and Alphabet on revenue growth and operating margin for their latest fiscal year."
   uv run fra ask "Como evoluiu a margem líquida da NVIDIA nos últimos 3 anos?" --lang pt
   uv run fra chat
   ```

## Commands

| Command | What it does |
|---|---|
| `uv run fra ask "<question>" [--lang en\|pt] [--mode workflow\|agent] [--no-cache]` | Research one question; saves the run in `runs/` |
| `uv run fra chat [--lang en\|pt] [--no-cache]` | A multi-turn session (agent). Commands: `/context`, `/cancel`, `/resume`, `/reset`, `/exit`. Limits: 20 turns and $0.10 of estimated cost per session |
| `uv run fra trace runs/<run-folder>` | A readable timeline of a run: HTTP requests, cache hits, LLM calls, tokens, cost, validation |
| `uv run fra cache clear` | Delete cached SEC responses |
| `uv run python -m pytest` | Offline test suite |
| `uv run python evals/run_evals.py [--mode workflow\|agent\|both] [--repeat N]` | Live evaluation of single questions (uses the LLM API) |
| `uv run python evals/run_chat_eval.py --dry-run` | Check the chat evaluation cases and print their scope; makes no calls |
| `uv run python evals/report.py evals/results/<file>.json` | Per-case breakdown of a recorded evaluation (offline) |
| `uv run python evals/rescore.py evals/results/<file>.json` | Re-score a recorded evaluation from its saved runs (offline; needs the run folders) |

Each run folder contains `report.md`, `report.json`, `plan.json`, `data.json`, `written.json` and `trace.jsonl`; chat turns add `context.json`. The full command list, including the live probes, is in [`CLAUDE.md`](CLAUDE.md).

### Another LLM provider

Any OpenAI-compatible endpoint can be configured in `.env` (`LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY`) without code changes, and the model needs a price in `src/fra/llm/pricing.py` for cost limits to work. **Only Gemini has been tested.** Before relying on another model, run the evaluation suite on both and compare.

## How this project was built

I built this project with AI coding assistants, directing the work as its owner.

- **What I did:** defined the problem and the requirements, and set the priorities of each phase. I compared architectural options with several AI models, made the decisions and recorded them as ADRs, including the rules every change must follow ([`CLAUDE.md`](CLAUDE.md)). I defined the evaluation criteria and acceptance gates before each comparison, reviewed every plan and result, and approved, adjusted or rejected each change.
- **What the AI did:** most of the implementation (code, tests and documentation) was generated by AI coding assistants, mainly Claude Code, under those decisions and rules. Most commits carry a `Co-Authored-By` trailer naming the assistant; it was not added consistently in the early phases.
- **How I am using it to learn:** [`docs/LEARNING_NOTES.md`](docs/LEARNING_NOTES.md) explains each component, the alternatives that were rejected and the trade-offs, with self-check questions. In the current milestone I am working through the architecture hands-on: reading run traces, interpreting the financial data and diagnosing common failures.

## Roadmap

| Stage | Goal | Status |
|---|---|---|
| Phase 0 | Architecture and decisions | ✅ |
| Phase 1 | Fixed workflow over SEC EDGAR, validated live; baseline v2 | ✅ |
| Phase 2 | Tool-calling agent, compared with the workflow on the same evaluations | ✅ merged; the workflow stays the default |
| Phase 2.5 | `fra chat`: follow-ups and clarifications | ✅ merged (`phase2.5-complete`) |
| **Milestone V** | **Validation and Portfolio Readiness:** this README and a security review; offline CI; example reports; a stratified financial-correctness pilot; an attribution check; a results write-up | not complete: S0–S2 done; S3 reference collected, not scored; S4 reduced to a check of the examples; S5 is [`docs/PROJECT-STATUS.md`](docs/PROJECT-STATUS.md) |
| Later | Not planned. Directions considered earlier: more financial data (quarterly figures, per-share data, IFRS filers), RAG over filing text, a user interface, Brazilian CVM data | not started |

## Documentation

- [`docs/PROJECT-STATUS.md`](docs/PROJECT-STATUS.md): final project status, test results, validation coverage and limitations
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md): modules, data flow, operational behaviour, extension points
- [`docs/decisions/`](docs/decisions/): architecture decision records (ADR-0001 to ADR-0010)
- [`docs/LEARNING_NOTES.md`](docs/LEARNING_NOTES.md): the concepts behind each part, with self-check questions
- [`docs/PROGRESS.md`](docs/PROGRESS.md): what was done, when, and what's next
- [`docs/baselines/`](docs/baselines/) and [`evals/results/`](evals/results/): recorded evaluations
- [`docs/design/PHASE-2.md`](docs/design/PHASE-2.md): the Phase 2 design
- [`CLAUDE.md`](CLAUDE.md): standing rules for AI-assisted development sessions

## Disclaimer

This project is for informational and educational purposes only. It does not provide investment, financial, legal or tax advice. Data comes from public SEC filings and may be amended or restated; the software may contain errors. Verify figures against the cited filings before relying on them.

## License

MIT License, copyright (c) 2026 Gabriel Galhano. See [`LICENSE`](LICENSE).
