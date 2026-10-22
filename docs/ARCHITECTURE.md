# Architecture

*Living document. Current as of Phase 2.5, merged into `master` at `157dc8a` (tag `phase2.5-complete`). `fra ask`: the default run is the Phase 1 workflow, `--mode agent` runs the agent (ADR-0008); `fra chat`: multi-turn sessions over the agent (ADR-0009). The full Phase 0 analysis (alternatives, costs, roadmap) is in the project's design notes; decisions are recorded in `docs/decisions/`.*

## One-paragraph summary

A command-line tool answers a research question about SEC-registered companies. The LLM is called at two fixed points: to turn the question into a structured **plan**, and to **write** the narrative. Everything with a correct answer is deterministic Python: resolving the company, fetching annual XBRL facts from SEC EDGAR, choosing tags, deduplicating, computing indicators from a fixed formula registry, checking every number and every date in the LLM's prose against the data, and rendering tables, sources and the disclaimer. Each run leaves a trace with tokens and estimated cost.

## Data flow of one run

```
question ──► [1 PLAN · LLM]  ResearchPlan (JSON, closed vocabularies, validated by pydantic)
                │
                ▼
          [2 EXECUTE · code]
            resolve_company ─► SEC ticker file (cached 7 days)
            get_annual_metrics ─► EDGAR companyfacts (cached 1 day)
                                    tag fallback · annual filter · dedupe (latest filed) · FY labels
            formulas.compute ─► ratios with recorded inputs
            assign source IDs (S1, S2 … one per filing)
                │   ResearchData
                ▼
          [3 WRITE · LLM]   receives compact "display" strings + source IDs only
                │   WrittenReport (title, summary, findings + source_ids)
                ▼
          [4 VALIDATE · code]  numbers grounded? dates in the data? citations real?
                │   └─ if not: one corrective LLM call with the exact problems, then re-validate
                ▼
          [5 RENDER · code]  summary/findings (LLM) + tables, limitations, checks, sources,
                              run cost, disclaimer (all code) ──► report.md / report.json
```

## Modules

| Module | Responsibility | Knows about |
|---|---|---|
| `fra.cli` | Parse commands; **wire concrete implementations together** (the only place that does). `fra ask --mode workflow\|agent` (default `workflow`) chooses `ResearchWorkflow` or `AgentResearch`. `fra chat` runs an input loop and its commands; each turn is built by the same `build_workflow(mode="agent")` with the session's per-turn limit, and its clients are closed after it | everything |
| `fra.config` | Load settings and secrets from `.env` / environment | — |
| `fra.errors` | Typed errors (retryable vs. not, missing vs. broken) | — |
| `fra.agent.workflow` | The 3-step orchestration, budget checks, the correction loop. `run()` is `research()` (plan + execute) then `report()` (write, validate, render, save) | interfaces only |
| `fra.agent.loop` | Phase 2 agent loop: the model calls tools until it ends the research or a limit stops it. Owns the two control tools (`finish_research`, `ask_clarification`), the judgement about the question and its fallback call, and the coverage notes. `AgentResearch` replaces `research()` only. Selected with `fra ask --mode agent`. Overrides `loop_summary()` and `writes_report()`: a clarification ending calls no writer | tools, state, validator, workflow, `fra.llm` types |
| `fra.agent.chat` | Phase 2.5 (ADR-0009): `ChatSession` (context, pending and parked clarification, turn and cost limits); `turn_context` and `compose` (the labelled context block, no figures except fiscal years, no earlier question text); `context_usage` and the precedence flag; the clarification state machine (`classify_answer`, `is_independent_request`); `run_turn`, which calls `research(composed)` and `report(display_question, …)` and updates the session only after a turn that raised nothing | `AgentResearch`, schemas, metric and formula vocabularies |
| `fra.agent.schemas` | `ResearchPlan`, `ResearchData`, `WrittenReport` | — |
| `fra.agent.tools` | Phase 2 tool registry and the three data tools (`resolve_company`, `get_financials`, `calculate_indicators`): argument validation, recoverable errors, duplicate detection. Handlers only call the provider, the formula registry and the formatters. Used by the agent loop | provider interface, formulas, formatters, `fra.llm` types |
| `fra.agent.state` | Phase 2 `ResearchState`: resolutions, fetched series with their sources, and a log of successful data calls. Enforces the limits (3 companies, 10 visible years per company). `adapt` turns it into the Phase 1 `(ResearchPlan, ResearchData)` pair. Used by the agent loop | schemas, assembly, formulas |
| `fra.agent.assembly` | Per-company assembly shared by `workflow.execute` and `state.adapt`: `fx.compute`, prior-year retention, limitations, source IDs. Pure functions | schemas, formulas, provider types |
| `fra.analysis.years` | `select_years`: which fiscal years a request covers; one rule for the workflow and the tools | provider types |
| `fra.agent.validate` | Numeric grounding, date grounding (ADR-0007) and citation checks; en/pt number and date parsing | schemas |
| `fra.agent.prompts/*.md` | Planner and writer prompts (versioned text) | — |
| `fra.analysis.formulas` | Formula registry and computation | provider types |
| `fra.data.provider` | `FinancialDataProvider` interface + source-neutral types + metric vocabulary | — |
| `fra.data.edgar.*` | EDGAR implementation: tag mapping, normalisation, ticker resolution | HTTP layer |
| `fra.data.http` | Allowlist, per-host rate limit, timeouts, retry policy, SQLite cache | httpx |
| `fra.llm.types` | `Message`, `Usage`, `LLMResponse`, `LLMClient` interface; tool-calling types `ToolSpec` and `ToolCall` (Phase 2, step 1) | — |
| `fra.llm.openai_compat` | The only code that knows the provider's wire format, including tool calls. It translates them; it never parses arguments or runs a tool | httpx, retry policy |
| `fra.llm.structured` | JSON output → pydantic object, one repair attempt | LLM interface |
| `fra.llm.pricing` | Price table → estimated cost per call | — |
| `fra.report.*` | Markdown rendering, number formatting, all fixed text in en/pt. `LoopSummary` carries an agent run's ending to the renderer (clarification page, incomplete-research banner, mode line); workflow pages are pinned by snapshots | schemas |
| `fra.trace` | JSONL event log and run artifacts; `fra trace` formatting, with readable lines for the agent's events. `run_start` records `mode` | — |
| `fra.evaluation` + `evals/` | Eval cases (TOML, with `[expect.agent]` overrides), checks, runner, per-case report; `EVALUATOR_VERSION` (3) is recorded in every result file | workflow |
| `fra.campaign` | Evaluation campaigns: runs cases in both modes, classifies every attempt (completed, failure, outage, stopped), enforces the evaluation's own cost limits with `CostGuard`, writes one file as it goes; `rescore_file` re-scores saved runs offline | evaluation, workflow types |
| `fra.chat_eval` + `evals/run_chat_eval.py`, `evals/chat_report.py` | The chat evaluation (ADR-0009 Decision 7): loads the frozen `evals/chat_cases.toml`; judges each turn on four separate axes (plumbing, grounding, behaviour, environment); runs conversations over the production `run_turn` with `CostGuard` from `fra.campaign`; records one result file atomically per turn; recomputes every verdict offline from the run folders and renders the report | chat, campaign, trace artifacts |
| `fra.golden` + `tests/regression/` | Record hand-checked live runs; replay them offline as regression tests | workflow, EDGAR normalisation |

**Dependency direction:** `cli` → `workflow` → interfaces (`FinancialDataProvider`, `LLMClient`) ← implementations (`EdgarProvider`, `OpenAICompatClient`). The workflow never imports EDGAR or httpx; that is what makes the provider and the LLM replaceable and lets tests use fakes.

## Where the extension points are

| Future need | Where it goes | What should NOT change |
|---|---|---|
| Another LLM provider with an OpenAI-compatible API | `.env` only (+ a price row in `pricing.py`) | everything else |
| A provider with a different format (e.g. Anthropic) | new adapter implementing `LLMClient` | workflow, prompts |
| Brazilian companies (CVM) | `fra.data.cvm` implementing `FinancialDataProvider`; its own concept mapping | workflow, formulas, validator, renderer |
| IFRS / 20-F filers | `ifrs-full` candidates + non-USD handling in the EDGAR provider | workflow |
| Tool-calling agent (Phase 2) | Tool types in `fra.llm.types` and the registry in `fra.agent.tools`, `ResearchState` and its adapter in `fra.agent.state` (done); `fra.agent.loop`, `--mode`, rendering of agent outcomes (done); per-mode evals and campaigns (done); default stays the workflow (ADR-0008) | data layer, formulas, validator, renderer |
| Multi-turn follow-ups (Phase 2.5) | `fra.agent.chat` and `fra chat` (done): context composed by code, no replayed messages (ADR-0009) | `fra ask`, loop, tools, state, prompts, writer, validator, renderer |
| RAG over filing text (Phase 4) | new retrieval module + a tool | structured-data path |

## Operational behaviour

- **SEC fair access:** declared User-Agent (required setting), 5 requests/second per host (limit is 10).
- **Retries:** 429/5xx/timeouts/network errors, up to 3 times with `Retry-After` or exponential backoff + jitter. Never 400/401/403/404. A 429 that names a daily quota is not retried.
- **Cache:** SQLite at `.cache/http_cache.sqlite3`; ticker file 7 days, companyfacts 1 day; `--no-cache` and `fra cache clear`.
- **Budget:** the run stops before an LLM call once estimated cost reaches `MAX_COST_PER_RUN_USD`.
- **Graceful degradation (logged in the trace as `llm_fallback`).** Each fallback retries once; if the retry fails, that error is raised.
  - **`reasoning_effort`:** dropped, for the rest of the run, only when the provider clearly rejects that parameter (`rejects_reasoning_effort` in `fra.llm.openai_compat`):
    - HTTP 400 with a JSON error object;
    - and either `error.param` is `reasoning_effort`, or `error.message` names `reasoning_effort` as a whole word together with a rejection phrase ("unsupported", "unknown", "cannot find field", ...) while `error.param` blames nothing else.
    - Any other 400 is raised and the request is not changed. A provider that rejects the parameter in other words fails loudly; the remedy is to unset `LLM_REASONING_EFFORT`.
    - The retry differs from the first request only by the missing `reasoning_effort` key: tools, messages, tool-call IDs and `provider_extra` are identical.
  - **`json_schema`:** on any HTTP 400 while a schema is requested, the adapter switches to `json_object`. Known risk: this match is broad (it does not read the error). It cannot fire on tool calls, because tools and `json_schema` are never combined, but it can on the plan and write calls.
  - `evals/probe_reasoning_effort.py` checks the first one live. Run on 2026-10-12 (`tests/fixtures/llm/reasoning_effort_probe.json`): `gemini-3.1-flash-lite` **accepted** `reasoning_effort="low"` on a plain request and on a tool request, one HTTP attempt each, no fallback. The rejection path has therefore still never been observed live; it rests on documented error formats.
  - Accepted is not the same as cheaper. A controlled pair (`evals/probe_reasoning_ab.py`, 2026-10-12, `tests/fixtures/llm/reasoning_effort_ab.json`) sent the same one-line request without and with `reasoning_effort="low"`:
    - **observed:** without it, 8 in / 1 out; with it, 8 in / 124 out. The provider's `usage` shows `completion_tokens: 1` in both and `total_tokens` of 9 and 132. It reports no reasoning-token count.
    - **interpretation, not confirmed:** on this model `low` switches hidden thinking on rather than capping it. One sample of each.
    - **unknown:** whether it changes answer quality, and how the extra scales with larger requests.
    - The adapter counts `total − prompt` as billed output, so these tokens are included in every cost estimate.
  - **Default:** `reasoning_effort` is not sent unless `LLM_REASONING_EFFORT` is set (`Settings` default `None`; `.env.example` leaves it empty).
- **No silent data fallback:** if EDGAR fails, the run fails with a clear error.
- **Agent loop (`fra.agent.loop`, `fra ask --mode agent`):**
  - at most 8 model calls in the loop; two consecutive turns without a successful tool call end it;
  - the runtime budget is checked before every model call, including the classification and the writer;
  - a request the model got wrong is returned to it as an error result; an outage is raised and ends the run;
  - plain text from the model ends the loop and is discarded;
  - if the loop ends without `finish_research`, one classification call supplies the judgement about the question. If that fails, the run fails without a report;
  - an early ending, and any company identified without data, are written as the first limitations;
  - `evals/probe_agent_loop.py` checks the loop live; its recording is replayed offline by `tests/unit/test_agent_loop_contract.py`.
- **Tool calling:** `complete(..., tools=[...])` may return `tool_calls`.
  - Whatever the provider attaches to a call is kept in `ToolCall.provider_extra` and sent back unchanged; Gemini rejects the follow-up request without it.
  - `evals/probe_tool_calling.py` checks this live; its recording is replayed offline by `tests/unit/test_llm_tool_contract.py`.
- **`fra chat` (`fra.agent.chat`; the design and its reasons are in ADR-0009):**
  - each turn is an ordinary agent run. The loop and the classification call get the composed text (context block + input); the writer, page and `report.json` get the user's words, or the original research question on a clarification-answer turn. No earlier assistant or tool message is ever resent, so no provider data has to survive between turns;
  - **limits:** 20 turns; a session budget of $0.10 of *estimated* cost (list prices, every response received, failed and interrupted turns included); a turn needs $0.005 left to start; each run's limit is `min(MAX_COST_PER_RUN_USD, what is left)`. The existing check before every model call enforces it, so a session can end above the budget by the cost of one call. A call interrupted in flight returns no usage and is not counted. It is an estimate, not a bill. A model without a list price cannot start a chat;
  - **the context** is replaced only after a turn that ended with `finish_research` and a validated report, and cleared after a finished turn with no company data. Clarifications, early endings, reports with warnings and failed turns leave it unchanged. `/reset` clears context and clarifications, never the limits;
  - **clarifications:** states `IDLE` and `AWAITING`, plus one parked slot; the transition is decided by code from company ids, resolution records and the reply text (T1–T8, ADR-0009 Decision 4). T5 writes no page and ends the trace with `run_end` `"ended": "clarification_needed"`. Pending and parked questions are printed at exit and not saved;
  - **precedence** of a newly named company over carried context is instructed in the context block, not enforced. The `chat_turn` event and the CLI flag a turn with carried and new companies and no comparison wording: an observation for review, not a correction;
  - the chat evaluation's $0.15 guard (`CostGuard`) applies to `evals/run_chat_eval.py` only, never to `fra chat`;
  - **recorded results are frozen.** `evals/chat_report.py <file>-chat.json` makes no call, but it always writes `<file>-chat.report.md` beside the result, overwriting a recorded report. Run it on a recorded evaluation only when regenerating that report is explicitly authorised; if it is run only to check a recorded result, restore the report afterwards (`git checkout -- <file>-chat.report.md`) and confirm `git status` is clean.

## Known limitations (Phase 1)

- US-GAAP facts in USD only; annual periods only.
- Fiscal-year labels for the oldest years (not the primary period of any filing) fall back to the calendar year of the period end.
- Tag fallback can join slightly different definitions across years (the tag used is recorded per value).
- Values are "as most recently reported" (ADR-0006): a prior year may be cited to a later filing, and revisions are not yet flagged.
- The grounding validator skips years, small counts (≤ 10) and written-out numbers, and compares signs by absolute value.
- Dates (ADR-0007):
  - Dates are recognised in a fixed set of formats (ISO in both languages; English and Portuguese month-name and slash formats) and must equal a period start, period end or filing date in the data.
  - Unrecognised date formats (e.g. "6/30/25", "30.06.2026", "fiscal 2025-26") still go through the number checker and can be flagged as numbers. This fails safe: a false positive, never a missed error.
  - Neither numbers nor dates are checked for attribution: a value or date that exists *anywhere* in the data passes.
- Up to 3 companies per question. `fra ask` has no conversation memory; `fra chat` carries only the structured context of the last turn that ended with a validated report, within one process (ADR-0009).
- The report covers more than was literally asked for, in both modes: every requested metric and indicator is shown for every visible year of its company, formula inputs are included, and the year before is kept (and cited) for growth indicators. In agent mode `fra.agent.state.requested_cells` gives the narrower requested set.
