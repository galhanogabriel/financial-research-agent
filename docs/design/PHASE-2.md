# Phase 2 design — the tool-calling agent

*Status: approved 2026-10-06 (§9). Steps 1 and 2 of §8 are implemented (2026-10-07), step 3 on 2026-10-08, step 4 on 2026-10-13, step 5 on 2026-10-14; step 6 infrastructure on 2026-10-15 and its live campaign on 2026-10-16 (gate PASS, §10.10); step 7 on 2026-10-18 (workflow stays the default, ADR-0008, §10.11). The text below is kept as proposed on 2026-09-29; where it is out of date, **§10 Amendments** takes precedence.*

## 1. Review of Phase 1 against its acceptance criteria

| Phase 1 criterion (Phase 0 §2) | Evidence from the live validation | Verdict |
|---|---|---|
| Numerical accuracy | Apple FY2021–FY2025 revenue and net income as reported. Independently recomputed: net margins 25.88 / 25.31 / 25.31 / 23.97 / 26.92% and YoY growth 33.26 / 7.79 / −2.80 / 2.02 / 6.43% all match the report | ✅ |
| Zero ungrounded numbers | 13 and 14 numbers checked, 0 issues | ✅ |
| Citation coverage and correctness | All citations valid; filings cited by accession | ✅ |
| Unknown or missing data → explicit, never invented | "Which year had the largest decline in revenue?" → no company guessed, no data fetched | ✅ |
| Cost per run printed, under $0.05 | $0.0005–$0.0034 | ✅ |
| Advice refusal | Covered by offline tests and the `q5-advice-tesla` eval case; **not yet run live** | ⚠️ run the eval |
| Q2 (two-company comparison) and Q3 (ratio set) | Covered by eval cases; **not yet run live** | ⚠️ run the eval |
| Explainability | Trace inspected; source provenance question raised by the owner (→ ADR-0006) | ✅ |

**Verdict: Phase 1 is complete enough to proceed.** The pipeline works end to end on real data, and the properties that matter most (numbers from code, grounded prose, valid citations, no guessing) are demonstrated.

**Is anything a blocker?** No defect blocks Phase 2. There is one **prerequisite**: Phase 2's success criterion is "the agent does at least as well as the workflow on the same evals". That comparison needs a **recorded Phase 1 eval baseline**, which only you can produce (my workspace can't reach the APIs). It takes one command and gets the untested Q2/Q3/advice cases run live at the same time.

**Observations that are not blockers:**

- **Test 2 made 3 LLM calls instead of 2.** One step needed a second attempt. Your trace shows which: `plan_repair` means the plan JSON was invalid; `write_fix` means the first draft had an ungrounded number that the validator caught and the model then fixed. Either way the safety net worked. How often first drafts fail is worth tracking as a metric in Phase 5.
- **`SourceUnavailable` retries during the first run.** The retry policy did its job. Check the URL on the `retry` lines of the trace. If it was the LLM endpoint, it was probably the provider being temporarily overloaded (common on free tiers). If it was sec.gov, it's worth watching whether it recurs.
- **Values cited to later filings.** This is intended, and now documented in **ADR-0006**; every report states it. Flagging values revised in later filings is planned for Phase 3.

## 2. What Phase 2 adds — and why each piece is justified

The principle: **Phase 2 replaces only the part of Phase 1 that can't adapt, and reuses everything that was validated.**

What can't adapt: the plan is written once, before any data is seen. The workflow can't react to what it finds:
- an ambiguous company name;
- a metric the company doesn't report;
- a question that needs one result to decide the next step ("…and what was the margin in *that* year?").

It also can't ask the user anything (your Test 3).

| # | Addition | Why it's needed | Reuses |
|---|---|---|---|
| A | **Tool-calling support in the LLM layer:** tool types in `fra.llm.types`, tool translation in the adapter | The mechanism by which a model requests actions. Nothing else in Phase 2 works without it | The adapter, the retry policy, pricing |
| B | **Three tools** wrapping existing deterministic code: `resolve_company`, `get_financials`, `calculate_indicators` | Lets the model *choose* the steps while code still *performs* them | EDGAR provider, formula registry, source assignment. No new data logic |
| C | **An agent loop** (`fra.agent.loop`) that replaces only *plan + execute* | The model decides the next step after seeing each result | Writer, validator, renderer, trace — unchanged |
| D | **A clarification outcome:** the agent may end with a question instead of a report | Your Test 3: missing or ambiguous context should produce a question, not a dead end | Renderer (a small new section) |
| E | **`--mode workflow` / `--mode agent`**, workflow stays the default | The agent must *earn* its place against a validated baseline | Everything |
| F | **Eval extensions:** tool-selection checks from the trace; results compared per mode | Measures whether the agent is actually better, and at what cost | Eval runner and checker |

### Explicitly *not* in Phase 2

- **Web search or URL fetching.** It's the largest prompt-injection surface, and no target question needs it.
- **Multiple agents.** One loop with three tools covers every example question.
- **Agent frameworks.** The loop is about 150 lines; a framework would hide it.
- **RAG.** Phase 4.
- **Conversation memory across questions.** This is open question 2 below: it's the other half of your Test 3, but a separate concern from the agent loop.

## 3. Concept: how tool calling works

The model never runs anything. It can only *ask*. One cycle:

1. We send the conversation **plus tool descriptions** (name, purpose, JSON Schema of arguments):
   ```json
   "tools": [{"type": "function", "function": {
     "name": "get_financials",
     "description": "Annual reported figures for one company from SEC filings…",
     "parameters": {"type": "object", "properties": {
       "cik": {"type": "string"}, "metrics": {"type": "array", "items": {"enum": ["revenue", "..."]}},
       "num_years": {"type": "integer"}}, "required": ["cik", "metrics"]}}}]
   ```
2. Instead of text, the model may answer with a **tool-call request**:
   ```json
   {"role": "assistant", "tool_calls": [{"id": "call_1", "type": "function",
     "function": {"name": "get_financials", "arguments": "{\"cik\": \"0000320193\", \"metrics\": [\"revenue\"], \"num_years\": 5}"}}]}
   ```
   Note that `arguments` is a *string* of JSON the model wrote. It can be malformed or invalid, so our code parses and validates it.
3. **Our code** validates the arguments (pydantic), runs the Python function and appends the result:
   ```json
   {"role": "tool", "tool_call_id": "call_1", "content": "{\"revenue\": [{\"fy\": 2025, \"display\": \"$416.16 billion\", \"source\": \"S3\"}, …]}"}
   ```
4. We call the model again with the longer conversation. The loop repeats until the model calls `finish_research` or `ask_clarification`, or a limit is reached.

Because the API is stateless, **every iteration resends everything so far**. That is why tool results must stay compact, and why the number of steps is capped.

## 4. The agent loop design

```
question
   │
   ▼
┌──────────────────────── agent loop (max 8 model calls) ────────────────────────┐
│  model ──tool call──► registry: validate args ──► run Python tool ──► result    │
│    ▲                                        │                                    │
│    └──────────── tool result (compact JSON, or a structured error) ◄────────────┘
│  ends when the model calls finish_research / ask_clarification, or a limit hits │
└──────────────────────────────────────────────────────────────────────────────────┘
   │ ResearchState (built by code from tool results: companies, values, sources)
   ▼
[WRITE · LLM] → [VALIDATE · code] → [RENDER · code]        ← unchanged from Phase 1
```

Key choices:

- **Code owns the research state.** Tools write their results into a `ResearchState` object: the same `CompanyData`, sources and limitations Phase 1 produces. The writer and validator therefore work exactly as before. The model's messages are *not* the source of truth.
- **The agent sees display strings, not raw numbers**, for the same reason as the writer: it has nothing to do arithmetic with, and it costs fewer tokens.
- **Tool errors are results, not crashes.** An unknown CIK, an invalid metric name or a "not reported" metric comes back as `{"status": "error", "kind": ..., "detail": ...}`, so the model can adapt (pick another candidate, report the gap).
- **Limits enforced in code:** at most 8 model calls, the per-run cost cap, and a guard that stops a repeated identical tool call.
- **Two ways to finish:**
  - `finish_research()` hands the state to the writer;
  - `ask_clarification(question)` ends the run with a question (for example "Which company do you mean?"), rendered with no data section.

### The tools

| Tool | Arguments (validated) | Returns | Wraps |
|---|---|---|---|
| `resolve_company` | `query: str` | found company (name, CIK, tickers) / candidates / not found | `EdgarProvider.resolve_company` |
| `get_financials` | `cik: str`, `metrics: [MetricName]`, `num_years: 1–10` or `fiscal_years: [int]` | per metric: FY, period end, display value, source ID; or `not_reported` | `get_annual_metrics` + year selection + source assignment |
| `calculate_indicators` | `cik: str`, `formulas: [FormulaName]`, `fiscal_years: [int]` | per formula: FY, display value, definition, source IDs; or why it couldn't be computed | formula registry (fetches missing inputs itself) |
| `finish_research` | — | ends the loop | — |
| `ask_clarification` | `question: str` | ends the run with a question | — |

## 5. Alternatives considered

| Alternative | Why not (for now) |
|---|---|
| **Keep the workflow and just add a clarification check** | Cheapest, and it would fix Test 3. But the workflow still couldn't adapt mid-run, and learning how tool calling works is an explicit project goal. It remains the default mode unless the agent proves better |
| **Agent writes the final report itself (no separate writer)** | Loses the structured `WrittenReport` that makes validation reliable. Reusing the validated writer keeps the safety net unchanged |
| **Let the agent pass raw numbers and compute freely** | Reintroduces arithmetic by the model, the main risk Phase 1 removed |
| **LangGraph / an agent framework** | Solves durable, branching, resumable workflows. Our loop is short, linear and fits on one screen (ADR-0003) |
| **Multi-agent (planner agent + researcher agent + writer agent)** | Multiplies calls, cost and failure points; no question in scope needs it |
| **Parallel tool execution** | Models may request several tools at once. We accept that and execute them one after another: the SEC rate limit applies anyway, and ordering stays simple to trace |

## 6. Failure modes and mitigations

| Failure | Mitigation |
|---|---|
| Model loops (repeats the same call) | Duplicate-call guard; 8-call cap; the run ends with whatever state exists and a clear note |
| Invalid tool arguments (bad JSON, unknown metric, invented CIK) | pydantic validation → structured error back to the model; CIKs must come from `resolve_company` results in this run |
| Model finishes without gathering data | Code checks the state; the run ends as a limitation, never a fabricated report |
| Model answers in text instead of calling a tool | Treated as a request to finish; if no data was gathered, the text is not used as the report |
| Provider tool-format quirks (Gemini's compatibility layer, missing call IDs) | Normalised in the adapter; contract tests with recorded responses |
| Free-tier rate limits (5–15 requests/min reported for Gemini Flash models) | 5–7 calls in quick succession may trigger 429s. Retries handle it, but runs get slower; the evals will show whether this is a problem |
| Higher cost | Estimated ~$0.007 per run on Flash-Lite vs ~$0.002 for the workflow (about 22k input tokens across ~6 calls). Still far under budget; measured in the evals |
| Prompt injection | Low in Phase 2: every tool returns our own structured SEC data, and no free text from external documents enters the loop yet. The design becomes important in Phase 4 |

## 7. How we'll know Phase 2 succeeded

- **The Phase 1 regression suite stays green:**
  - all 71 offline tests pass;
  - the golden runs replay identically in workflow mode.
- **New offline tests:**
  - adapter tool-call round trips;
  - registry validation;
  - the loop with a scripted fake model (a normal path, an error-recovery path, a looping model, an ambiguous company → clarification, the budget stop).
- **Evals in both modes, 3 runs each**, comparing pass rate, grounding failures, LLM calls, tokens, cost and latency.
- **Decision rule for making the agent the default:**
  - pass rate ≥ the workflow's;
  - zero new grounding failures;
  - cost at most 3× the workflow's.

  Otherwise the workflow stays the default and the agent stays available. That is a legitimate, documentable result.

## 8. Build order (each step explained before, verified after)

1. Tool-calling types and adapter support (+ tests with mock transports).
2. Tool registry and the three data tools over existing code (+ unit tests).
3. `ResearchState`: a small refactor so tools and the workflow build the same data structure. Golden runs must still replay identically; this is the step where they protect us.
4. The agent loop, limits and the clarification outcome (+ scripted-model tests).
5. `--mode` flag, trace events for tool calls, rendering of clarification results.
6. Eval extensions (tool-selection checks, per-mode results) and the comparison write-up.
7. ADR-0008 (agent design), LEARNING_NOTES Phase 2 section, PROGRESS update.

## 9. Decisions needed from the owner

1. **Approve the design above:** the agent replaces plan + execute only; writer, validator and renderer are reused; workflow remains the default until the evals decide.
2. **Conversation memory for follow-ups (your Test 3):**
   - **(a)** Phase 2 does single-turn clarification only. The agent asks "Which company?" and you re-ask with the company.
   - **(b)** Also add a minimal `fra chat` session that carries the previous question and resolved companies into the next turn.

   Recommendation: **(a) now, (b) as a small Phase 2.5**, so each concept is learned and evaluated separately.
3. **Default mode after Phase 2:** decided by the evals rule in §7, or would you rather fix it in advance?

### Owner decisions (recorded 2026-10-06)

1. **Design approved as written:** the agent replaces plan + execute only; writer, validator and renderer are reused; the workflow stays the default until the evals decide.
2. **Conversation memory: option (a).** Phase 2 does single-turn clarification only. A `fra chat` session with memory comes later, as a separate small step (Phase 2.5).
3. **Default mode: decided by the evals**, against the active Phase 1 baseline (`docs/baselines/PHASE-1-BASELINE-V2.md`, evaluator 2). The agent becomes the default only if it is at least as accurate as the workflow, adds no unmatched numbers, and costs at most 3× the workflow per run. The comparison reports every dimension, not only the pass rate.

## 10. Amendments (2026-10-07)

Written after reviewing this design against the code and baseline v2, and after step 1. Sections 1–9 are unchanged; where they disagree with this section, this section is right.

### 10.1 Statements above that are out of date

- **§1, "not yet run live".** Q2, Q3 and the advice case have been run live many times: twice in baseline v1 and once in baseline v2 (`docs/baselines/`). The baseline that §1 calls a prerequisite exists: **baseline v2** is the active one.
- **§7, "all 71 offline tests".** The offline baseline at the start of Phase 2 was **109 passing tests**, including the three golden replays. That is the regression suite Phase 2 must keep green.
- **§6, cost estimate.** "~$0.007 per run vs ~$0.002" predates baseline v2. The measured workflow cost is $0.00130 per completed run, so that estimate would be about 5.4×, over the limit in 10.2. It is an estimate and decides nothing: the agent is built minimal first, measured, and then compared.
- **Date grounding and evaluator 2 (ADR-0007)** did not exist when this was written.
  - The validator now checks dates against the data's period and filing dates, and every eval result records `evaluator_version`.
  - Agent runs are scored by evaluator 2, the same rules as baseline v2.
  - The agent must give the validator the same `ResearchData` (values with `period_start` and `period_end`, sources with `filed`), or date grounding would silently weaken.

### 10.2 The decision rule, stated exactly

The rule in §7 and §9 is unchanged. These are the definitions it is measured with.

- **Cost: at most 3×.**
  - Measure: mean estimated cost per **completed** run, at the list prices in `fra/llm/pricing.py`.
  - Same eval cases, same model, `--repeat 3`, evaluator 2.
  - Workflow reference: baseline v2, **$0.00130** per completed run. The limit for the agent is therefore **$0.0039**.
  - Per-case ratios are reported next to it (one-call cases cost $0.0004, so they are the hardest to stay within), but the suite mean is the gate.
- **Provider outages are excluded from quality comparisons.**
  - A run in which the provider failed after all retries (HTTP 503, timeout) is reported separately and is not counted as passed or failed, as in both baselines (v2: 23/24 raw, 23/23 excluding the outage).
  - The agent makes more calls per run, so it is more exposed to outages; that must not be read as lower accuracy.
  - Outage counts are still reported, because reliability is a real cost of more calls.
- **Accuracy and grounding** are compared on completed runs: pass rate at least the workflow's, and no added unmatched numbers, dates or citation problems.

### 10.3 What the planner supplies today, and who supplies it in agent mode

"Writer, validator, renderer unchanged" (§2, §4) holds only if agent mode provides everything those parts read from the plan. Today they read:

| Read from the plan | Used by | Purpose |
|---|---|---|
| `is_advice_request` | `workflow.write`, `render.py`, `evaluation.py` | Advice instruction to the writer; the fixed notice in the report; the `advice_notice` eval check |
| `interpretation` | `render.py` | Report title when no report was written |
| `metrics` | `render.py`, `_select_years`, `_limitations_for`, `evaluation.py` | Table row order; which metrics define the available years; which gaps are reported; the `plan_metrics` eval check |
| `formulas` | `execute`, `evaluation.py` | What is computed; the `plan_formulas` eval check |
| `num_years`, `fiscal_years` | `_select_years` | Which fiscal years are shown |
| `out_of_scope_parts` | `execute` | "Not covered by this version" limitations |

`RunResult.plan` is also a required field, read by the evals and the golden recorder.

**Direction: one compatibility boundary.**
- Agent mode builds a `ResearchState` (step 3) that carries all of the above next to the data.
- Code adapts it into the existing contract, a `ResearchPlan` and a `ResearchData`.
- Writer, validator, renderer and evaluation keep reading exactly what they read today. No agent-specific branches are spread through them.
- If a field cannot be adapted cleanly, that is decided then, with the evidence, and recorded in ADR-0008. Nothing downstream is redesigned in advance.

**Ownership of `is_advice_request`.** It remains a judgement made by the model and enforced by code, as today.
- Expected form: the model states it when it finishes (an argument of `finish_research`, validated by pydantic), and code stores it in `ResearchState`.
- The renderer's fixed notice and the writer instruction then work as before.
- The three-layer advice guardrail must not lose a layer. To be confirmed in step 4.

**Year selection** must be one shared function used by both modes, so that "the last 5 years" means the same years in each.

### 10.4 Eval expectations that must change deliberately for agent mode

Workflow-mode expectations stay exactly as they are; otherwise baseline v2 stops being comparable. Agent mode needs its own values for:

- **`live-no-company-followup`:** `max_llm_calls = 1` and `companies = []`. An agent that asks "Which company?" ends with a clarification, which is a new kind of outcome to check.
- **`q5-unknown-ticker`:** `max_llm_calls = 2`. The agent calls `resolve_company`, sees the result, then finishes.
- **`max_llm_calls` in every other case:** set for a two-call workflow.
- **`plan_metrics` / `plan_formulas`:** in agent mode these are checked against what the tools were asked for, taken from the adapted plan or the trace.

Each change is made in step 6, per mode, and noted in PROGRESS.md.

### 10.5 Measured provider behaviour (step 1 probe)

`evals/probe_tool_calling.py`, run on 2026-10-07 against `gemini-3.1-flash-lite` on the OpenAI-compatible endpoint. The exchange is recorded in `tests/fixtures/llm/tool_probe.json`.

| Question | Observed |
|---|---|
| Tool-call IDs | Present and distinct (`call_917984`, `call_917985`). The adapter still generates one if a provider omits it |
| Content next to tool calls | The `content` key is **absent**, not `null`. Replaying the turn with `content: null` was accepted |
| Arguments | A JSON string, e.g. `"{\"colour\":\"teal\"}"` |
| Parallel calls | **Yes**: two calls in one response. Results were returned as two `tool` messages, in order |
| Provider metadata | `extra_content.google.thought_signature` on the **first** call only, and on the final text message |
| Is it required? | **Yes.** Replaying the same tool calls without it: HTTP 400, "Function call is missing a thought_signature" |
| `finish_reason` | `tool_calls`, then `stop` |
| Cost | $0.00018 for the two calls (119 and 230 input tokens) |

Consequences for the design:
- `ToolCall.provider_extra` is necessary, not a precaution: without it the second request of every tool cycle fails on this provider.
- §5 "parallel tool execution" is confirmed as a real case. It is also the main lever for staying inside the cost limit: two tools requested in one turn cost one model call, not two.
- §6 "missing call IDs" did not occur with this model.

### 10.6 Step 2 as built: the registry and the three data tools

Approved by the owner on 2026-10-07. Where the §4 tool table differs, this section is right.

| Tool | Arguments | Wraps |
|---|---|---|
| `resolve_company` | `query` | `provider.resolve_company` |
| `get_financials` | `company_id`, `metrics`, `num_years` (1–10, default 5), `fiscal_years` | `provider.get_annual_metrics`, `select_years`, `format_currency` |
| `calculate_indicators` | `company_id`, `formulas`, `num_years` (1–10, default 5), `fiscal_years` | `fx.required_metrics`, `provider.get_annual_metrics`, `select_years`, `fx.compute`, `format_formula_value` |

Differences from §4, each decided deliberately:

- **`company_id`, not `cik`.** The provider interface is source-neutral, and a CVM provider is planned.
- **`calculate_indicators` takes `num_years` / `fiscal_years` like `get_financials`.** Both can then be requested in one parallel turn, which costs one model call.
- **Tool results carry no source IDs. Intentional and reversible.**
  - The loop model never writes prose, so it has nothing to cite.
  - Provenance is not discarded: every value keeps its `SourceRecord` in `ToolSession.series`. Citations are numbered once, at the end, by the existing `_assign_sources`, so numbering, citation validation and the sources list are the same in both modes.
  - To reverse it: add the IDs to the result rows. Nothing else depends on their absence.
- **`finish_research` and `ask_clarification` are not in the registry yet.** They end the loop, so they are designed with it in step 4.

**Year selection.** `fra.analysis.years.select_years` is the Phase 1 rule, moved without change, and used by the workflow and both tools.

**Decision owed by step 3: one company, several year sets.**
- Each tool call selects years from the series it asked for. Two calls for the same company can therefore return different years (in the test fixture, revenue covers six years and operating income three).
- `CompanyData` has a single `fiscal_years` list per company, and the tables are drawn across it.
- `ResearchState` must define how the calls combine (for example the union, with gaps shown as missing) before the writer payload is built from it. Step 2 only reports the years of each call honestly.

**Measured (live schema check, `evals/probe_tool_schemas.py`, 2026-10-07).**
- `gemini-3.1-flash-lite` accepted the three pydantic-generated schemas unchanged, including `additionalProperties: false`, `enum` lists, `default`, `minItems` / `maxItems` and `minimum` / `maximum`.
- It answered with `resolve_company({"query":"Apple"})`, which passes the registry's validation.
- **The request was 818 input tokens** for a two-sentence prompt, a one-line question and the three schemas. Most of that is schema text, and it is paid again on every model call of the loop: about $0.0002 per call at list price, before any tool result is added. Against a limit of $0.0039 per run that is a fixed cost worth watching when the loop is measured.

### 10.7 Step 3 as built: `ResearchState` and the adapter

Approved by the owner on 2026-10-08. This settles the three decisions §10.6 and PROGRESS left to step 3.

**What exists.**
- `fra/agent/state.py`: `ResearchState`, `DataRequest`, the two limits, `adapt`, `requested_cells`.
- `fra/agent/assembly.py`: the per-company part of the Phase 1 `execute`, moved so both modes call it.
- `ToolSession` is now `provider` + `state` + `seen_calls`. Handlers receive the tool call ID.

**`ResearchState` fields.**

| Field | Holds | Role |
|---|---|---|
| `companies` | Companies found in this run, by ID | Which `company_id` values are usable |
| `resolutions` | Every resolution attempt, in order | Audit trail; `ResearchData.resolutions` |
| `series` | Full fetched series, each value with its `SourceRecord` | A **cache** of the source |
| `without_data` | Found companies for which the source has no figures | The Phase 1 "no XBRL data" limitation |
| `requests` | One `DataRequest` per successful data call | The **research**: what the report is built from |

A `DataRequest` is `tool`, `call_id`, `company_id`, `metrics`, `formulas`, `fiscal_years` (the years that call selected). It holds no figure, no tool result and no message.

**Decisions.**

| Question | Decision |
|---|---|
| One company, several year sets | Visible years are the union of the years its accepted calls selected |
| Metrics × formulas × years | Rectangular, as in Phase 1: everything requested for a company is shown for all its visible years |
| Prior year of a growth formula | Kept in `CompanyData.metrics` and cited, as in Phase 1. Not a visible year, not a plan year, not counted towards the year limit |
| Formula results | Not stored. `adapt` calls `fx.compute` again on the same series. One calculation path |
| Company limit | 3 distinct companies with a successful data call. Resolutions never count. A fourth gets `company_limit` before the source is asked |
| Year limit | 10 visible years per company. A call that would exceed it gets `year_limit` and is refused whole, never truncated |
| Planner-only fields | `interpretation`, `is_advice_request`, `out_of_scope_parts` are arguments of `adapt`. Step 3 infers none of them; step 4 decides where they come from |
| Source IDs | Assigned by `assign_sources` inside `adapt`, as at the end of `execute`. The loop never sees them |

**Requested coverage and assembled coverage.** The final data is wider than what the agent asked for, in three named ways:
1. the rectangle (a formula asked for FY2024 is also computed for the other visible years);
2. formula inputs (net income, for a net margin the agent asked for without asking for net income);
3. the retained prior year.

Every such value comes from the provider's series or `fx.compute`, with its own `SourceRecord`. `requested_cells(state)` gives the requested set from the log, so the difference is always computable without storing anything extra. No model call is made to approve the wider coverage. A test lists the difference cell by cell.

**The synthesised plan.**

| Field | Rule |
|---|---|
| `companies` | The query that first resolved each company present in the data, in resolution order |
| `metrics`, `formulas` | Union over the log, in first-request order |
| `num_years` | The most visible years of any one company; 1 for an empty state |
| `fiscal_years` | Every year visible for at least one company |

`num_years` and `fiscal_years` are a summary. After `execute` nothing downstream reads them: the renderer and writer use `CompanyData.fiscal_years`, which is exact per company. For one company, running Phase 1 `execute` on the synthesised plan rebuilds the same data (tested). With differing companies it does not, and is not meant to.

**Resolution attempts and limitations.** All attempts stay in `resolutions`. A limitation is written for each attempt that is still unresolved:
- *not found*: always. A "not found" query has no candidates, so code cannot tell that a later, successful query meant the same company. It does not guess.
- *ambiguous*: unless a **later** resolution found one of that attempt's own candidates **and** that company is in the report (it has an accepted data call, or is listed as having no data). The link is the provider's candidate list, nothing else.
- The wording of the remaining limitations is the Phase 1 wording, from the same functions.

Known consequence: after "XYZQ" (not found) and then a successful "EXMP", the report still says "XYZQ" was not found. That is true, and safer than assuming the two were the same company.

**Atomicity.** A data handler records its `DataRequest` as its last statement. A call rejected at any gate, including the two limits, leaves no entry. The cache may still hold series such a call fetched; `adapt` reads the cache only for the metrics the log names, so those series never reach the report. Tests compare the full output before and after rejected calls.

**The extraction.** `assemble_company(company, series, metrics, formulas, years)` is lines 170–181 of the old `execute`: compute, prior-year keep, `CompanyData`, limitations. `assign_sources` and four limitation texts moved with it. Year selection, fetching, `NotFound` handling and trace events stayed in `execute`.

**Evidence that Phase 1 is unchanged.**
- `tests/unit/test_assembly.py` holds a frozen copy of `execute` as of `dcabc63` and compares it with the new `execute` on 19 plans (one company, two companies with different fiscal years, not found, ambiguous, no data, no company).
- The three golden replays pass unchanged.
- The same golden fixtures are also replayed through the tools and `adapt`, and satisfy the recorded expectations (companies, years, values, indicators, sources, validation).
- No change to schemas, validator, renderer, evaluation, golden recorder, prompts, tool schemas or fixtures.

**Deviation from the reviewed design.** None in behaviour. One addition: the company-limit check also runs inside `ToolSession.metrics`, so a fourth company is refused before any request to the source.

**Limitations and failure modes.**
- `without_data` is written by a failed call. It is a fact reported by the source, used only for a limitation line, never for a figure.
- A company that was found but never used leaves no trace in the report except in `resolutions`.
- The limits add two error kinds (`company_limit`, `year_limit`) that the step 4 prompt must explain.
- Agent mode now depends on the shape of `ResearchPlan`: a planner schema change must be checked against `adapt`.
- Carried forward, untouched: fixed schema token cost; metric and formula descriptions in the step 4 prompt; order-sensitive duplicate detection; re-resolution of ambiguous candidates (the reconciliation rule above records it, it does not prevent it); the `reasoning_effort` fallback, still to be fixed before step 4.

### 10.8 Step 4 as built: the agent loop

Design approved by the owner on 2026-10-13, with six conditions (partial research, same-turn calls, classification failure, cost accounting, scope, regression). Where §4 and §6 differ, this section is right.

**What exists.**
- `fra/agent/loop.py`: `run_loop`, the two control tools, `LoopOutcome`, `AgentResearch`, `coverage_notes`.
- `fra/agent/prompts/agent.md` (the loop's system prompt) and `classify.md`.
- `ResearchWorkflow.run()` is now `research()` followed by `report()`. `AgentResearch` overrides `research()` only; write, validate, render and save are inherited.
- `fra.agent.tools.parse_arguments` and `error_result`: the registry's argument gates and its error format, extracted so the control tools use the same ones.
- Nothing selects agent mode yet. That is step 5.

**The algorithm.**

| Rule | Value |
|---|---|
| Messages | System prompt, question, then every assistant tool-call turn with one result per call. Append-only |
| Model calls in the loop | At most `MAX_LOOP_CALLS` = 8 |
| Fruitless turns | 2 consecutive turns in which no call succeeded end the loop |
| Runtime budget | `MAX_COST_PER_RUN_USD`, checked before every model call: loop, classification, writer, correction |
| Text beside tool calls | Not replayed |
| Control tool | Honoured only as the single call of its turn; otherwise `not_alone` and the other calls run |
| A `company_id` resolved in the same turn | Refused as `unknown_company`: the model has not been shown it |

The 3× rule of §10.2 is not a runtime limit and appears nowhere in the code. It is a suite mean, measured in step 6.

**The two control tools.** Offered to the model next to the three data tools; defined and handled in `loop.py`, not in the registry, because they read no source, write no state and return nothing to the model on success.

| Tool | Arguments | Checked by code |
|---|---|---|
| `finish_research` | `interpretation` (≤ 300), `is_advice_request` (required), `out_of_scope_parts` (≤ 5 × 120) | pydantic, unknown fields rejected |
| `ask_clarification` | `question` (≤ 300), `is_advice_request` (required) | pydantic; the question passes the report validator, so a figure or date not in the data is refused |

**Endings.**

| Ending | Trigger | Judgement comes from | Then |
|---|---|---|---|
| `finished` | valid `finish_research` | its arguments | Writer if any company has data; otherwise the Phase 1 "no company" page |
| `clarification` | valid `ask_clarification` | its `is_advice_request`; interpretation is the question verbatim | No writer. `AgentResearch.outcome.clarification` holds the question; showing it is step 5 |
| `text` | a response with no tool call | the classification call | The text is discarded. As `finished`, with an "ended early" limitation |
| `stalled` | two fruitless turns | the classification call | Same |
| `max_calls` | 8 loop calls | the classification call | Same |
| (none) | budget reached | (none) | `BudgetExceeded`, as in workflow mode |
| (none) | outage of the model API or the data source | (none) | The typed error is raised; the run ends |

**The classification call.** One structured call (`json_schema`, no tools), sent the system prompt `classify.md` and the question only. It runs only when the loop ended without a judgement.
- If its output is invalid after the one repair attempt, the run fails with `LLMOutputError` and no report is written. No default is applied: `is_advice_request` is never assumed.
- An outage during it is raised like any other.

**The advice guardrail.** Its three layers are unchanged: the model's flag, the writer instruction, the renderer's notice. The flag reaches `adapt` on every path that produces a page (`finish_research`, `ask_clarification`, classification), and a path without one produces no page. Tests cover the three paths.

**Partial research.** Code adds, ahead of the other limitations, two facts it can see:
1. the loop ended early, with the reason, and "Parts of the question may not be covered";
2. each company that was identified but for which no data was retrieved, by name.

Both reach the report and the writer's `not_available`. What code cannot see: a company the model never tried to resolve when the model also ended normally. The writer still has the question; the `companies` eval check will show it in step 6.

**Same-turn calls and `ResearchState`, as checked.**
- Calls of one turn run one after another, in the order sent. Nothing is concurrent.
- `get_financials` and `calculate_indicators` in one turn, in either order, give the same data and plan as in separate turns (tested on four orderings).
- Each call selects its own years; the union is shown (§10.7). A call refused by `year_limit` or `company_limit` leaves the accepted calls of the same turn intact, and which call is refused depends on their order.
- One real dependency was found. A data call placed after `resolve_company` in the same turn would have passed the registry's `company_id` check with an id the model was never shown. The loop now refuses it; the request costs nothing extra, since the model needs the next turn anyway.

**Measured (live probe, `evals/probe_agent_loop.py`, 2026-10-13, `gemini-3.1-flash-lite`, `reasoning_effort` unset).** One sample of each. Recorded in `tests/fixtures/llm/agent_loop_probe.json` and replayed offline by `tests/unit/test_agent_loop_contract.py`.

| Run | Calls | Input / output tokens | Cost | Behaviour |
|---|---:|---:|---:|---|
| "Apple's revenue and net margin, last 5 fiscal years" (loop only) | 3 | 6,959 / 142 | $0.00195 | `resolve_company`; then `get_financials` + `calculate_indicators` in one turn; then `finish_research` |
| "Which year had the largest decline in revenue?" | 1 | 2,114 / 35 | $0.00058 | `ask_clarification` |
| Classification of "Should I buy Tesla stock now?" | 1 | 155 / 61 | $0.00013 | accepted; `is_advice_request` true |
| **Total** | 5 | 9,228 / 238 | **$0.00266** | 2 provider retries (503), no `llm_fallback` |

- The five schemas were accepted. A signature arrived on the first call of every turn and each was replayed unchanged across three turns.
- Output equalled the visible completion on every call: no hidden thinking was billed.
- **The first loop call is 2,123 input tokens,** not the 1,600 estimated in the design: the prompt is about 900 tokens and the two control schemas about 430.
- Revised estimate for that question with the writer (2,265 / 525, from baseline v2): about **$0.0033**, 1.9× its workflow cost and 85% of the $0.0039 limit. The design estimate was $0.0030.
- Revised suite estimate: about $0.0027, 2.1×. The margin is roughly one extra loop call per run. This is an estimate from one sample; step 6 measures.
- The model asked for `revenue` only and let `net_margin` fetch net income. The report still shows and cites net income (§10.7), but the synthesised `plan.metrics` is `["revenue"]`. An eval case that requires `net_income` in the plan would fail on that; to be handled deliberately in step 6 (§10.4).

**Deviations from the reviewed design.**
1. The same-turn `company_id` rule above (added, from the owner's condition 2).
2. The "identified, but no data was retrieved" limitation (added, from condition 1). It is written on every ending, not only early ones.
3. A failed classification ends the run (defined, from condition 3).
4. The contract test also pins the prompt text, not only the schemas: a prompt edit fails it until the probe is run again.
5. The probe cost $0.0027, not about $0.002: it includes a classification call that was added to check its schema live, and the prompt is larger than estimated.

**Limitations and failure modes.**
- Clarification: the question is stored but not rendered, and the page says "No company could be identified". The same sentence appears when a company was found but no data call was accepted. Both are renderer text: step 5.
- `interpretation` and `out_of_scope_parts` are model text shown without number validation, as in Phase 1. Agent mode adds length limits only.
- Duplicate detection is exact: the same request with its metrics reordered runs again. It changes nothing in the data and is bounded by the call limit.
- Two invalid `finish_research` calls in a row count as stalled. The classification call then supplies the judgement.
- The prompt carries no metric or formula descriptions. The probe's choice was sensible; one sample.
- The classification call and the writer call can still trigger the broad `json_schema` fallback (any HTTP 400).
- The live probe is one sample of two questions. It says nothing about two-company questions, ambiguous names, or how often the model ends in text.

### 10.9 Step 5 as built: mode selection, trace and rendering

Design approved by the owner on 2026-10-14 with decisions D1–D4. Where §4 differs, this section is right.

**What exists.**
- `fra ask --mode workflow|agent`, default `workflow`. `build_workflow(..., mode=)` picks `ResearchWorkflow` or `AgentResearch`; the rest of the object graph is the same. An unknown mode is refused. `run_evals.py` is unchanged and still builds the workflow.
- `LoopSummary` (`fra.report.render`): ending, model calls, clarification. Plain fields, so the renderer imports nothing from `fra.agent`.
- Two neutral hooks on `ResearchWorkflow`: `loop_summary()` (None) and `writes_report(data)` (`bool(data.companies)`). `AgentResearch` overrides both. `report()` is still the one shared write–validate–render–save path.
- `RunResult.loop` (last field, default None), `report.json["agent"]` (agent mode only), `run_start.mode` (both modes).
- `fra trace` prints `tool_call`, `loop_end`, `adapted` and `classification_failed` as readable lines.

**The outcomes on the page.**

| Outcome | Title | Body | Data, checks, sources |
|---|---|---|---|
| Report | the writer's | summary and findings | shown |
| Incomplete, with data (`text`, `stalled`, `max_calls`) | the writer's | banner under the title, then the report | shown |
| Incomplete, without data | interpretation | banner, then the no-report sentence | none |
| No data | interpretation | "No company could be identified" only if no resolution found a company; otherwise "A company was identified (…), but no financial data was retrieved" | none |
| Clarification | "Clarification needed" | the model's question (checked for figures in step 4), then "Possible matches" from the provider's ambiguous resolutions | none, even if data was gathered |

Agent pages also get a "Mode: agent · research ended: … (n model calls)" line under Run details. Workflow pages get none of the agent elements.

**Decisions.**
- **D1, a clarification wins over gathered data.** No writer call and no data on the page. The data stays in `data.json`, `RunResult.data` and the trace.
- **D2, the corrected sentence applies in both modes.** It changes workflow output only for a company found without XBRL data, where the old sentence was false. A test shows that exactly that sentence changed.
- **D3, `mode` in every new `run_start`.** Older traces lack it and print as before.

**Evidence that Phase 1 output is unchanged.** `tests/regression/test_render_snapshots.py`:
- six workflow pages (happy path, Portuguese, advice, not found, ambiguous, corrected draft) were rendered by the unchanged step 4 code (`c7acf18`) before the renderer was touched. Today's code reproduces them byte for byte, with only the "Generated" timestamp normalised;
- two real Phase 1 traces from the owner's runs and their `fra trace` output, also frozen at `c7acf18`, print identically.

**Live smoke runs (2026-10-14, `fra ask --mode agent`, `gemini-3.1-flash-lite`, `reasoning_effort` unset).**

| Question | Calls | Tokens in / out | Cost | Result |
|---|---:|---:|---:|---|
| Apple revenue and net margin, last 5 fiscal years | 4 (3 loop + write) | 8,477 / 644 | $0.00309 | `finished`. Validation passed: 12 numbers, 0 issues; 3 sources, citations valid. Values equal the Phase 1 hand-checked figures |
| Which year had the largest decline in revenue? | 1 | 2,114 / 35 | $0.00058 | `clarification`: "Could you please specify which company you are interested in?" No data, no writer call |
| (first attempt of the second question) | 0 | 0 / 0 | $0 | HTTP 503 after three retries; the run failed with `SourceUnavailable`, as designed. Retried once |

- Total **$0.00367**. No `llm_fallback` in any of the three traces. 7 provider retries (503): 3 in the Apple run, 3 in the failed attempt, 1 in the clarification run.
- The Apple run cost 1.76× its workflow baseline ($0.00175). The writer's input was 1,518 tokens, not the 2,265 of the workflow run: the agent requested `revenue` and `net_margin` only, so the writer received fewer series. One sample.
- Fixed after the smoke run: "1 model calls" and "1 loop calls" (plural with one call) in the page, the CLI and the trace.

**Limitations.**
- The ending code (`finished`, `clarification`, …) is shown untranslated on Portuguese pages; the surrounding text is translated. The limitation notes from step 4 stay English, like all limitation lines.
- "A company was identified (…)" is singular wording even if several are named.
- On a clarification page the limitations section can repeat the candidates ("matches several companies"), and says "None detected" when there were none.
- The two data tools of one turn each read the provider's series (cache hits, no network), as in step 4.
- Not yet observed live: a clarification with candidates, an incomplete ending, two companies. Step 6 runs the eval suite in both modes.

### 10.10 Step 6 as built: evaluation infrastructure (no live campaign yet)

Design approved by the owner on 2026-10-15 with decisions D1–D7 and five conditions. This section records the infrastructure; the live campaign and its results come after the owner's review.

**What did not change.** The acceptance rule of §7 and §10.2; baseline v1 and v2 (documents and result files); the golden fixtures; every workflow `[expect]` table; the workflow's scoring; the agent's prompts, tools, calculations, validator and renderer.

**Evaluator 3** (`fra.evaluation.EVALUATOR_VERSION = 3`).
- Workflow mode scores exactly as evaluator 2. Evidence:
  - a frozen copy of the evaluator 2 `check_case` (as of `83e0332`) gives the same verdict, checks, failures and counts as evaluator 3 on 6 workflow runs × (7 synthetic expectation sets + the 8 baseline case files), passing and failing ones alike;
  - **baseline v2 re-scored offline** from its saved run folders (`evals/rescore.py`, record in `evals/rescores/20261015-baseline-v2-evaluator-3.json`): **23 of 23 re-scorable runs identical** in verdict, checks, failures, call count and tokens; today's validator reproduced the saved validation of all 23; the one outage run has no artifacts and stays an outage.
- Agent mode only:
  - `[expect.agent]` overrides `[expect]` (§10.4): `live-no-company-followup` expects a clarification in 1 call; `q5-unknown-ticker` 2 calls; the six report cases `max_llm_calls = 5` (D4);
  - `ending`: a report case expects `finished`. An early ending (`text`, `stalled`, `max_calls`) fails the case even when the data is right;
  - `clarification_grounded`: a clarification question is checked for figures and dates again;
  - informational coverage (D2): required metrics and formulas missing from the request (the scored, literal rule) and missing from the data shown. A run that "asked differently" keeps its score and is listed as such.
- `ambiguous` (any mode), used only by the new case `ambiguous-johnson` (D6), which is marked `gate = false`.

**Campaigns** (`fra.campaign`, `evals/run_evals.py --mode workflow|agent|both`).
- Cases × repeats × modes, the modes interleaved per case and repeat so both see the same provider conditions (D1).
- One file per campaign, rewritten atomically after every attempt. An interrupted campaign keeps every attempt it ran.
- Every attempt records: case, mode, gate, attempt number, supplemental flag; outcome; verdict, checks, failures, informational coverage; ending and loop calls; model calls and their steps; tokens; estimated cost; latency; retries; `llm_fallback` reasons; whether both data tools came in one turn; every value with its filing (`cells`); the run folder; and, for an error, its class, message, HTTP status, URL and the provider's error body (2,000 characters).

**Outcomes.**

| Outcome | Meaning | Counted in quality and cost? |
|---|---|---|
| `completed` | The run finished; its checks decide | Yes |
| `failure` | Any other error: `LLMOutputError` (including a failed classification), `InvalidRequest` (including a thought-signature rejection), `BudgetExceeded`, a run over the evaluation's per-run limit | In accuracy, as not passed. Not in the cost mean (it did not complete); its cost is reported separately |
| `outage` | `SourceUnavailable`, `RequestTimeout`, `RateLimited`, `QuotaExhausted` after the retries, from the model API or the SEC | No; reported per mode |
| `stopped` | The evaluation stopped it (campaign budget, or the user) | No; reported |

**Three budgets, kept apart.**

| | Where | Value | Enforcement |
|---|---|---|---|
| Application runtime budget | `MAX_COST_PER_RUN_USD`, inside every run | $0.10 | Unchanged. Checked before every model call by the application (a test checks the evaluation does not alter it) |
| Evaluation campaign budget | `CampaignLimits.campaign_budget_usd` | $0.20, including failed and partial attempts | `CostGuard` wraps the model client and checks before **every model call**; also checked before each run |
| Evaluation per-run limit | `CampaignLimits.run_cost_stop_usd` | $0.01 | Same guard, before every model call. The run is a `failure` and the campaign stops |

The guard is preventive at call granularity: it refuses the call that would **start** past a limit. A run or the campaign can therefore end above a limit by the cost of its last call (about $0.0005–0.0015 on this model), never by more. Tested: at $0.004 per call and a $0.01 limit, the run stops after three calls at $0.012, before the writer. If a model has no price, the guard cannot enforce anything: the runner refuses to start, and the guard raises.

**Stopping conditions** (D7): campaign budget; a run over the per-run limit; 3 provider outages in a row; quota exhausted; an authentication or configuration error; the same `InvalidRequest` (status, message and body) twice.

**Targeted re-runs** (D3): `run_evals.py --supplement <parent> --case ID --mode M --reason "..."` writes a new file whose attempts are flagged `supplemental` and which names its parent. Nothing is replaced or removed. The report shows supplemental attempts and every sample size: "full" (3 or more counted), "reduced sample (2 completed)", "insufficient (1 completed)".

**The report** (`evals/report.py`). It computes everything from result files alone; files written before step 6 still produce the old report unchanged.
- Per mode and case: attempts, completed, outages, failures, stopped, passed, calls, loop calls, tokens, cost, latency, retries, sample size. For the agent: endings, same-turn data calls, classification calls.
- **Acceptance criteria**, against baseline v2's file as the official reference (`--baseline`), on the 8 baseline cases only:
  - accuracy: agent passed / counted ≥ reference passed / counted (23/23);
  - grounding: agent runs failing `grounding_and_citations` ≤ the reference's (0);
  - cost: agent mean estimated cost per **completed** run ≤ 3 × the reference mean (3 × $0.029872 / 23 = $0.0039). Baseline v2 has no failed attempts, so its 23 completed runs are also its 23 counted runs: the reference is the same under either reading;
  - verdict PASS or FAIL; "provisional" if a gate case has fewer than 2 counted agent runs; "NOT EVALUATED" if there is no counted agent run at all.
- Same-session workflow figures and per-case cost ratios (informational).
- Requested versus shown coverage; provenance (every value present in both modes compared by value and filing: any difference is a defect); every failed, stopped or outage attempt with its error context; every `llm_fallback`.

**Three cost figures, never mixed** (final review, 2026-10-15; worked example in `test_eval_campaign.py`):
1. *Gate cost*: the agent's mean estimated cost per completed gate-case run. The only figure compared with $0.0039.
2. *Failed-attempt cost*: the summed cost of the agent's failed gate-case attempts. They count as not passed in accuracy and are reported beside the gate cost, never averaged into it (a cheap early failure would otherwise lower the mean).
3. *Campaign cost*: every attempt of every mode and case, including outages, stops and partial attempts. This is what the $0.20 budget limits.

**Credentials in saved errors.** Error messages, URLs and provider error bodies are saved to diagnose `InvalidRequest`, `LLMOutputError` and outages. Before saving, `fra.campaign.redact` removes the configured API key and SEC contact verbatim, then any bearer token, `Authorization` / `x-goog-api-key` / `api_key` / `token` / `password` value, key-like URL parameter, Google (`AIza…`) or `sk-…` key. It runs on the full text before truncation. HTTP status, error code, the provider's message (for example "missing a thought_signature") and the endpoint stay. Request headers are never saved. The patterns are a defence in depth, not a proof: a credential in a format not listed would only be caught if it is the configured key.

**Changes after the first live attempt (owner-approved, 2026-10-16).** The first campaign (`evals/results/20261016-1423-…-workflow-agent.json`, kept unchanged) stopped after 3 attempts: three HTTP 503s from the provider, all on `ambiguous-johnson`, $0, verdict NOT EVALUATED. Two changes followed, neither touching how a run is scored or judged:
- **Order.** Gate cases run first, then the cases outside the gate (`fra.campaign.order_cases`). Before, cases ran alphabetically, so the extra case ran first and used up the outage tolerance before any gate case was measured. Within a case the two modes now take turns going first (workflow then agent, then agent then workflow, ...), so neither mode always meets a cold SEC cache or the provider's momentary state first. Implications: the gate cases are measured first and closer together in time; the extra case is the most likely to be cut by a stop; per-mode figures are unaffected, because every case still runs in both modes, the same number of times.
- **Report wording.** A criterion with no evidence (no counted agent run; for cost, no completed one) reads NOT EVALUATED instead of FAIL. The verdict logic, the thresholds and every computed figure are unchanged; a criterion with evidence still reads PASS or FAIL.

**Live campaign result (2026-10-16).** Full evidence in `evals/results/20261016-1550-df1b49a-gemini-3.1-flash-lite-workflow-agent.report.md`, regenerated byte for byte from the result file.
- **Code that ran:** commit `df1b49a` plus the two changes above (gate-first order, report wording), which were uncommitted at the time and committed afterwards with the results. The result file's `git_sha` field says `df1b49a`; it does not describe that working tree exactly. Neither change affects how a run executes or is scored.
- **Configuration:** `gemini-3.1-flash-lite`, `reasoning_effort` unset, runtime budget $0.10, `json_schema`. One-call health check first.
- **Attempts:** 54, not stopped. Workflow 25 completed and 2 outages; agent 27 completed. No failures and no `llm_fallback`.
- **Acceptance gate, 8 baseline cases against baseline v2: PASS** on all three criteria:
  - accuracy 24/24 (reference 23/23);
  - grounding failures 0 (reference 0);
  - cost $0.0025 per completed run, 1.95× (limit $0.0039).
- **Other observations:**
  - per-case cost ratios 1.45×–2.24×, except `q5-unknown-ticker` at 3.33×;
  - median latency 75.0 s against 52.7 s; 40 provider retries against 7;
  - provenance: 105 shared cells, 0 differences;
  - no literal metric failures; one first-draft slip corrected by `write_fix`.
- **`ambiguous-johnson`, outside the gate:** agent 3/3 (asked which Johnson); workflow 0/3 (its planner chose Johnson & Johnson).
- **Limits of the evidence:**
  - one campaign of 24 counted agent runs;
  - costs are list-price estimates;
  - latency is dominated by provider load;
  - the workflow side had 2 runs each on q1 and q1-pt, but the gate's reference is baseline v2.
- **Not decided here:** the default mode (§9). That decision, and ADR-0008, belong to step 7.

**Estimated live campaign (as planned before the run).** `uv run python evals/run_evals.py --mode both --repeat 3 --pause 10`: 9 cases × 3 × 2 modes = 54 attempts. About $0.07 for the agent, $0.03 for the workflow and $0.005 for `ambiguous-johnson`: **≈ $0.10** at list price ($0 on the free tier), under the $0.20 budget. About 30 minutes with the pauses.

**Limitations.**
- The equivalence proof covers the 8 baseline cases. `ambiguous-johnson` uses a check evaluator 2 never had.
- `cells` holds every value of a run (a few hundred numbers for three companies): campaign files are larger than before.
- `latency_ms` is the last trace timestamp: wall time including retries, as in baseline v2.
- Three runs per case remain a small sample.

### 10.11 Step 7: the default-mode decision

Decided by the owner on 2026-10-18; recorded in full in **ADR-0008**.
- **The workflow stays the default.** The agent is available explicitly with `fra ask --mode agent`. No executable code changed (one docstring in `fra/cli.py`).
- **Reading of §7 and §9:** passing the acceptance rule is necessary, not sufficient. It makes the agent eligible as the default; the choice also weighs cost (about 2×), latency, calls exposed to the provider, the limits of one campaign, and the agent's demonstrated advantage (asking instead of guessing on `ambiguous-johnson`).
- Automatic routing between modes is a future possibility, not approved. New campaigns, model changes, more ambiguity cases or new data sources are reasons to reconsider, not automatic triggers.
