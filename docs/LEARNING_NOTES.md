# Learning notes

A running record of the concepts behind this project and the lessons learned building it. Each section ends with questions you should be able to answer out loud. If you can't, reread the section and the code it points to.

---

## Phase 1 — Minimal working prototype

### 1. What an LLM API call actually is

**Concept.** A chat-completions API is a stateless HTTP endpoint. You `POST` a list of messages (`system` = instructions, `user` = input, `assistant` = earlier model output) and receive the model's next message plus a `usage` block counting tokens. "Stateless" means the provider remembers nothing between calls: a conversation exists only because you resend the whole history every time.

**Cost.** You pay per token: input tokens (everything you send) and output tokens (everything generated, **including hidden "thinking" tokens** on reasoning models). Output is typically 4–8× more expensive per token. Because history is resent, a multi-step run pays for early content again at every step.

**In this code.** `fra/llm/openai_compat.py` builds the exact JSON body and parses the reply. The docstring at the top shows one full request/response. `parse_response` computes billed output as `max(completion_tokens, total_tokens − prompt_tokens)`, because providers disagree on whether thinking tokens are included in `completion_tokens`. `pricing.py` turns usage into an estimated cost. It shows paid list prices even on the free tier, so you see what a run *would* cost.

**Why our own adapter instead of an SDK or LiteLLM?** You can see every byte sent. It's about 200 lines, and one adapter covers every OpenAI-compatible provider (ADR-0001).

**Failure modes.** Wrong model ID (HTTP 400/404); key missing or invalid (401/403, never retried); rate limits (429, retried with backoff); daily quota (429 mentioning "PerDay", not retried); slow thinking models (timeout set to 120 s).

**Explain it yourself**
- Why does the second LLM call of a run cost more input tokens than the first would on its own?
- Where would you change the model? What else must you update when you do?
- Why are thinking tokens a cost risk, and what setting limits them here?

---

### 2. Structured output: getting data, not prose, from a model

**Concept.** For the planning step we don't want an essay. We want an object with fields we can use. We describe the fields as a JSON Schema and ask the API to return JSON matching it. Two modes exist:
- `json_schema`: the provider constrains generation to the schema. Stronger, but providers support different subsets of JSON Schema.
- `json_object`: the model must return valid JSON, and the schema is described in the prompt. Weaker, but universally supported.

Either way, **the application still validates the result**. Our pydantic models enforce things the API can't, such as "metric must be one of these 13 names".

**In this code.** `fra/agent/schemas.py` defines `ResearchPlan` and `WrittenReport`. `MetricName` and `FormulaName` are `Literal` types built from the registries, so the model cannot invent a metric. `fra/llm/structured.py` validates the output and, on failure, sends the error back **once** ("field X missing") for a repair. A second failure stops the run. `inline_refs` flattens pydantic's `$ref`s because some providers reject them.

**Trade-off.** One repair attempt costs one extra call but rescues most formatting slips. Unlimited repairs would hide real prompt problems and burn money.

**Explain it yourself**
- Why validate the JSON if the API already enforced the schema?
- What happens if the model returns `"metric": "ebitda"`?
- Why is the repair limited to one attempt?

---

### 3. Workflow first, agent later

**Concept.** In a *workflow*, code decides the sequence of steps and calls the model at fixed points. In an *agent*, the model decides the next step itself, usually by requesting tool calls in a loop. Agents handle open-ended tasks, but they are less predictable, cost more, and are harder to debug.

**In this code.** `fra/agent/workflow.py` is a fixed plan → execute → write sequence (ADR-0004). The model is called 2 times (up to 4 with repairs). Phase 2 will replace `execute()` with a tool-calling loop and compare the two on the same evals.

**Explain it yourself**
- Which of the example questions could a workflow NOT handle well, and why would an agent help?
- What do we gain by building the workflow first?

---

### 4. The division of labour: why the LLM never does arithmetic

**Concept.** LLMs predict text; they don't compute. They misremember figures and make arithmetic slips that *look* plausible. In financial research a plausible wrong number is the worst possible output. So:
- **Code** fetches numbers, computes every ratio, and renders every table.
- **The LLM** only writes prose about numbers it was given, copying the pre-formatted `display` strings.
- **A validator** checks every number in the prose against the computed values.

**In this code.**
- `writer_payload()` in `workflow.py` sends the writer display strings (`"$1.80 billion"`) and source IDs. It never sends raw API dumps. This reduces errors and cost.
- `fra/agent/validate.py` extracts numbers (with scale words and `%`, in English and Portuguese formats) and accepts one only if a computed value matches within the rounding the text implies (`"391.04 billion"` → ±0.005 billion).
- If validation fails, the writer gets exactly one corrective call listing the problems. Anything still wrong is shown in the report under "Automatic checks", never hidden.
- The renderer (`fra/report/render.py`) writes tables, sources, limitations and the disclaimer. The disclaimer can't be "forgotten" because the model never writes it.

**Limitations you should be able to state.** The validator skips years and small counts (≤ 10), doesn't detect written-out numbers ("three billion"), compares by absolute value (prose says "fell 2.8%"), and can't judge whether a *qualitative* claim ("margins improved") is correct. The tables and the evals cover what it misses. Since ADR-0007, dates are recognised and checked separately (§12).

**Explain it yourself**
- Walk through what happens when the model writes "revenue grew by $600 million" and we never computed that difference.
- Why are tables rendered by code rather than by the model?
- Name two things the validator cannot catch.

---

### 5. SEC EDGAR and XBRL: "structured" doesn't mean "clean"

**Concept.** Companies tag each number in their filings with an XBRL concept (e.g. `us-gaap:NetIncomeLoss`). EDGAR's `companyfacts` endpoint returns every tagged fact a company has filed, across all filings.

**Traps, and how the code handles each** (`fra/data/edgar/normalize.py`, tests in `tests/unit/test_edgar_normalize.py`):

| Trap | Handling |
|---|---|
| Different tags for the same idea; companies switch tags over time (many moved to `RevenueFromContract…` around 2018) | Ordered candidate tags per metric (`concepts.py`); per year, the first tag with a value wins; the tag used is recorded |
| The same value appears in several filings (a 10-K repeats prior years) | Keep one value per period: the **most recently filed**, which also picks up restatements |
| 10-Ks contain quarterly facts too | Flows: keep only 350–380-day periods from annual forms. Balances: only instants at fiscal-year ends |
| The `fy` field is the fiscal year of the *filing*, not of the value | Label each period by matching its end date to the period each filing primarily reports |
| Fiscal years end on different dates (Microsoft in June, Apple in September) | Period-end dates are shown in every table |
| A metric may never be reported | `not_reported` with the tags tried → shown under "Data limitations", never estimated |

**A lesson from building it.** Because the latest-filed value wins, FY2022 revenue is usually cited to the FY2024 10-K (which repeats it), not the FY2022 10-K. That is correct: it's the most up-to-date value, and it's where our number actually came from. It did surprise a test during development, which is exactly what tests are for.

**Explain it yourself**
- Why would FY2023 revenue differ between two 10-Ks, and which one do we use?
- Why can't we trust the `fy` field to label a value's fiscal year?
- What is a CIK, and why don't we let the LLM supply it?

---

### 6. Interfaces and the composition root: how "replaceable" is achieved

**Concept.** Replaceability comes from *who depends on whom*. The workflow depends on two small interfaces, `LLMClient` and `FinancialDataProvider`. Concrete classes (`OpenAICompatClient`, `EdgarProvider`) implement them. Only one place, `build_workflow()` in `fra/cli.py` (the *composition root*), chooses the concrete classes. Python `Protocol`s describe the interfaces without inheritance.

**Consequences.**
- Switching to another OpenAI-compatible provider is a `.env` change.
- A CVM provider for Brazilian companies (ADR-0002) means one new module that returns the same `MetricSeries`/`SourceRecord` types. Workflow, formulas, validator and renderer stay untouched. That is the test of the design.
- Tests pass fakes (`FakeProvider`, `ScriptedLLM`) into the same workflow, so the whole run is tested without network or API keys.

**Explain it yourself**
- What would you have to write to add CVM, and what would you not touch?
- Why does `cli.py` create the HTTP client instead of `EdgarProvider` creating its own?

---

### 7. Talking to external services reliably

**Concepts and where they live** (`fra/data/http.py`):
- **Allowlist:** requests only go to `www.sec.gov` / `data.sec.gov`. Redirects aren't followed. This limits damage if something (later, a document or a model) tries to make us fetch another URL.
- **Rate limiting:** at most 5 requests/second per SEC host, half the SEC's limit. Being polite beats being blocked.
- **Retry policy (`send_with_retries`, shared with the LLM adapter):** retry transient failures (429, 5xx, timeouts, network errors) up to 3 times, waiting `Retry-After` or 2 s/4 s/8 s plus random jitter. Never retry 400/401/403/404. Stop immediately on a daily quota.
- **Timeouts:** every request has one, so nothing can hang forever.
- **Cache:** SQLite, keyed by URL with a per-source lifetime. It makes re-runs free, fast and reproducible. `--no-cache` bypasses it.
- **Typed errors** (`fra/errors.py`) name each failure so the right reaction is explicit.

**Explain it yourself**
- Why is retrying a 401 pointless, and retrying a 503 sensible?
- What is jitter for?
- What does the cache change about cost, speed and reproducibility?

---

### 8. Testing an LLM system: three layers

| Layer | Where | What it proves | Network / LLM |
|---|---|---|---|
| Unit tests | `tests/unit` | Parsing, normalisation, formulas, retry rules, validator, adapter request/response handling | No / No |
| Integration tests | `tests/integration` | The whole workflow with fakes; the real HTTP and LLM clients wired to mock transports | No / No (scripted) |
| Evals | `evals/` | The real system on realistic questions: numbers, companies, plan choices, grounding, guardrails, call count | Yes / Yes |

**Why synthetic fixtures?** The fixture company in `tests/conftest.py` deliberately contains every EDGAR trap (tag switch, duplicates, a restatement, quarterly facts, an off-year-end balance, a missing metric). Real data may not contain all of them at once, and invented values make the expected results obvious.

**Why evals are separate.** LLM output varies between runs, and each eval run spends quota. Evals are run deliberately, before changing prompts or models, with results saved in `evals/results/` for comparison over time.

**Explain it yourself**
- Which layer would catch a broken tag mapping? A prompt change that makes the model cite the wrong source? A provider changing its response format?

---

### 9. Security and privacy decisions in Phase 1

- Secrets only in `.env` (git-ignored); `Settings.llm_api_key` is excluded from `repr`, so it can't leak into logs or tracebacks.
- Nothing the model writes is ever executed. Formulas are chosen by name; there's no `eval`.
- Free-tier LLM inputs may be used by the provider: **only public data** goes through this system.
- The advice guardrail has three layers: the planner flags advice requests; the writer is instructed to decline; the renderer shows a fixed notice regardless of what the model wrote.

---

## Phase 1 self-check

1. Draw the five steps of a run from memory and name which are LLM and which are code.
2. Open a `runs/<run>/trace.jsonl` and explain every line.
3. Explain how a number in the final report can be traced back to a specific SEC filing.
4. Explain two ways the system prevents the model from inventing a number, and one way it still could.
5. Explain what changes, and what doesn't, to switch from Gemini to DeepSeek.
6. Explain where Brazilian CVM data would plug in.

---

## Phase 1 → Phase 2 transition (after live validation)

### 10. Which filing does a number come from? ("value vintage", ADR-0006)

**What you noticed.** Apple FY2021 revenue was cited to the FY2023 10-K, not the FY2021 one.

**Why.** For each period we keep the most recently filed value. Later 10-Ks repeat earlier years, and sometimes change them:
- **restatements** correct errors;
- more often, routine **recasts** present prior years on the current accounting basis: a business moved to discontinued operations, a reclassified line item, a new accounting standard applied retrospectively.

**The two defensible definitions:**
- **"As most recently reported"** (ours): a consistent basis for trends.
- **"As originally reported"** (point-in-time): what investors knew then; required to avoid look-ahead bias in backtests.

Neither is "the correct one"; the mistake is not saying which one you use. Every report now states it. Flagging values that were revised is planned for Phase 3.

**Explain it yourself**
- Give two reasons a later 10-K can show a different number for the same year without any error having occurred.
- For which kind of analysis would "as originally reported" be the right choice?

### 11. Golden runs: turning a manual check into a permanent test

**Concept.** You checked three live runs by hand. A *golden* (or *approval*, or *snapshot*) test freezes what those runs depended on and what they produced:
- the real SEC data, trimmed to the tags we use;
- the real LLM outputs, meaning the plan and the written report;
- the resulting companies, values, indicators, sources and validation result.

The test replays the run offline with a fake model that returns the recorded outputs. Any code change that alters a result on real data then fails a test and shows exactly what changed.

**What it does and doesn't protect.** It protects every deterministic step on real data: normalisation, year selection, formulas, sources, validation, rendering. It cannot tell you whether the *model* would still produce the same plan; that is the job of the live evals. The two are complementary: golden tests are deterministic and free, evals are realistic and cost API calls.

**A rule that matters.** Re-recording a golden run to make a failing test pass defeats its purpose. Re-record only when a change is *intended* (for example a new data policy), and note why in PROGRESS.md.

**In this code:** `src/fra/golden.py`, `tests/regression/test_golden_runs.py`, `uv run fra golden record`.

**Explain it yourself**
- Why record the LLM's outputs instead of calling the model in the regression test?
- A refactor changes FY2021 revenue in a golden replay. What are the two possible explanations, and how would you tell which one it is?

### 12. When the evaluator is wrong: dates read as numbers (ADR-0007)

**What happened.** Three of the four baseline-v1 failures flagged `30`, `12`, `31` and `26` as invented figures. They were the day and month of "2026-06-30", "2025-12-31" and "2025-01-26". The model had made no error; the checker had. The number finder split each date into three numbers, and the skip rule only removed years and integers ≤ 10.

**Why it is worth remembering.** The prompt asked the model to mention period-end dates, and the checker penalised it for doing so. Two parts of the same system disagreed, so the more obedient the model, the worse its score. Also, a measurement bug can look exactly like a model bug, so before blaming the model, read the text that failed.

**The fix (option B).**
- Dates are recognised in fixed formats, calendar-checked with `datetime`, and must equal a date in the data: a period start, a period end or a filing date. A date without a year must match one by month and day.
- Recognised dates are blanked out before numbers are extracted, so their digits never reach the number check.
- Anything that looks like a date but isn't recognised still goes to the number check (*fail safe*). A gap can cause a false alarm, never let an error through.
- `numbers_checked` counts financial figures only; `dates_checked` counts dates.

**Alternatives you should be able to argue against.**
- *Drop dates:* turns dates into a blind spot, so a wrong fiscal year end would pass.
- *Skip every integer from 11 to 31:* "a ratio of 26" would pass unchecked.
- *Tell the model not to write dates:* changes the thing being measured, and fails again the first time the model writes one anyway.

**How the fix was shown to be isolated.**
- The new checker re-scored the saved baseline-v1 reports offline, with no API calls.
- First, the old checker was replayed on the same files and reproduced every recorded verdict. That proves the replay is faithful.
- Then the new checker changed exactly the 3 known date failures (fail → pass) and nothing else: no pass became a fail, and every non-date number and citation result was identical.
- 13 of the 48 results had no report text (no company, an unknown ticker, or an API error), so they could not be re-scored.

**Measurement versioning.** A score only means something together with the rules that produced it.
- Baseline v1 (22/24) is kept unchanged as the pre-fix record.
- Result files now carry `evaluator_version` (2 for this checker). Files without it, baseline v1, were scored by version 1.
- Baseline v2 and every Phase 2 comparison use evaluator 2, so the workflow and the agent are measured by the same rules.

**In this code.** `src/fra/agent/validate.py` (`parse_dates`, `_mask`, `allowed_dates`), `tests/unit/test_validate_dates.py`, `EVALUATOR_VERSION` in `src/fra/evaluation.py`, and the "date not in source data" category in `evals/report.py`.

**Explain it yourself**
- Why can't "2026-06-30" simply be skipped like a year?
- "June 31, 2026" appears in a report. Walk through what the checker does with it, and why that outcome is the safe one.
- Why does the re-score first replay the *old* checker before trusting the new one's results?
- Why does the corrected checker's 24/24 not replace baseline v1's 22/24?

---

## Phase 2 — The tool-calling agent

### 13. Tool calling: the model asks, the code acts

**Concept.** Tool calling adds one thing to a chat API: the model's reply can be a *request* instead of text.
- We describe tools in the request: name, purpose, and a JSON Schema of the arguments.
- The model may answer "call `get_warehouse_code` with `{"colour": "teal"}`". It runs nothing.
- Our code decides whether to run the tool, runs it, and sends the result back in the next request.

One tool cycle is therefore **two** LLM calls, and the second resends everything from the first.

**The four messages of one cycle.**
1. `user`: the question (sent with the `tools` list).
2. `assistant`: no text, a list of `tool_calls`, each with an `id`, a `name` and `arguments`.
3. `tool`: our result, with `tool_call_id` naming the request it answers.
4. `assistant`: the answer in text, or more tool calls.

**Three details that matter.**
- **`arguments` is a string of JSON the model wrote.** It can be cut off, misspelled or outside the allowed values. It is model output and gets the same distrust as any other model output.
- **The `id` pairs a result with its request.** With two calls in one reply ("parallel tool calls"), it is the only thing saying which result belongs to which.
- **The model can send several calls in one reply.** We run them one after another and return one `tool` message each.

**In this code.**
- `fra/llm/types.py`: `ToolSpec` (a tool on offer), `ToolCall` (one request), and the fields added to `Message` and `LLMResponse`. `complete()` gained one optional parameter, `tools`.
- `fra/llm/openai_compat.py`: `_wire_message` and `_parse_tool_call` translate to and from the provider's format. The docstring at the top shows a cycle.
- Tests: `tests/unit/test_llm_tools.py` (the documented format) and `tests/unit/test_llm_tool_contract.py` (a real recorded exchange).

**Where the line is drawn, and why.** The adapter *translates*; it does not parse arguments and does not run tools.
- A malformed argument is not an adapter failure. The useful reaction is to tell the model "invalid arguments, try again", and that is a decision for the agent loop.
- Validation needs the tool's own rules (the 13 metric names, the 10 formulas), which the LLM layer must not know.
- The same types then work for a provider with a different format: an Anthropic adapter would fill the same `ToolCall`.

**Existing calls did not change.**
- Before this step, a message was sent as `model_dump()`.
- With the new optional fields, that would have added `tool_calls: []` and `tool_call_id: null` to every plan and write request: a silent change to the requests baseline v2 was measured with.
- Messages are now serialised field by field, and `test_request_without_tools_is_unchanged` pins the exact request body.

**The alternative we did not take.** Ask for a JSON object such as `{"action": "get_financials", ...}` through the structured output we already have, and loop on that. It needs no adapter change. We did not take it because:
- one schema would have to describe every tool's arguments, which needs `oneOf` or a pile of optional fields, against our flat-schema rule;
- it cannot express two actions in one reply, so it costs more model calls;
- models are trained on the native format.

It stays the fallback if a provider's tool calling proves unreliable.

**A lesson from the live probe: test the provider, not only the specification.** `evals/probe_tool_calling.py` ran one real cycle with a toy tool. Three things came back that the OpenAI documentation would not have told us:
- **A required opaque field.** Gemini attaches a `thought_signature` to the first tool call. Sending the calls back **without** it fails with HTTP 400. So `ToolCall.provider_extra`, a bag the application never looks inside and the adapter returns unchanged, is required. The neutral type stays neutral: it says "provider data", not "Gemini signature".
- **No `content` key at all,** where OpenAI sends `null`. Reading it with `.get("content") or ""` covers both.
- **Both tool calls in one reply.** Parallel calls are the normal case here, not a corner case.

The recorded exchange is now a fixture. If a refactor changes how tool calls are read or replayed, a test fails offline, without an API call.

**Limitations you should be able to state.**
- Nothing uses this yet: there is no registry, no real tool and no loop. Runs behave exactly as in Phase 1.
- The contract test proves we still build the request Gemini accepted on the day of the recording. It cannot notice Gemini changing its behaviour; re-running the probe does.
- The probe covers one model. Changing model or provider means running it again.
- `tools` and `json_schema` cannot be combined in one call. The design does not need it.

**Explain it yourself**
- Why is one tool cycle two LLM calls, and why does the second cost more input tokens than the first?
- The model returns `arguments: "{\"colour\": \"te"`. Which part of the system notices, and what should happen next?
- What is `provider_extra` for, and why is it not called `thought_signature`?
- Why did adding two optional fields to `Message` threaten baseline v2, and which test protects against it?
- What does the recorded-exchange test prove, and what can only the live probe tell you?

### 14. The tool registry: where a model's request becomes a Python call

**Concept.** Step 1 gave us `ToolCall`: a name and a string of JSON the model wrote. A *registry* is the one place that turns that into a function call, or into a refusal. Every request passes the same four gates, in order:

1. **Is there a tool with this name?**
2. **Is the argument text valid JSON, and an object?**
3. **Do the arguments satisfy the tool's pydantic model?** Closed vocabularies, ranges, no unknown fields.
4. **Was this exact call already made in this run?**

Only then does a handler run. A handler is a thin wrapper: it calls the same provider, formula registry and formatters as Phase 1 and shapes the answer.

**The schema and the validation are one definition.** Each tool has a pydantic class for its arguments. The JSON Schema shown to the model is generated from that class (`tool_specs`), and the same class validates what comes back. They cannot drift apart, and a test compares them.

**"The LLM never supplies figures", made structural.** In Phase 1 this was a prompt rule plus a validator. For tools it is also a property of the schemas:
- the only numbers a tool accepts are a count of years and fiscal years;
- `extra="forbid"` rejects any field we did not define, so `{"revenue": 1.8e9}` is an error, not something silently ignored;
- a `company_id` is accepted only if `resolve_company` returned it as *found* in this run, so the model cannot use an identifier it remembers.

`test_no_argument_can_carry_a_financial_figure` checks the schemas themselves, so a tool added later cannot quietly break the rule.

**Two kinds of failure, deliberately kept apart.**

| The model got the request wrong | The outside world failed |
|---|---|
| Unknown tool, bad JSON, unknown metric, unresolved company, repeated call | SEC unreachable, timeout, authentication error |
| Returned to the model as `{"status": "error", "kind": ..., "detail": ...}` | Raised as a typed error; the run fails |
| The model can correct itself on the next turn | Nothing the model says can fix it |

If an outage were returned as a tool result, the model could carry on and write around the gap, and an error message would have become a substitute for data. "Not reported", "missing for these years" and "not meaningful" are different again: they are true facts about the data, so they are normal results.

**Compact results, and no source IDs.** A result row is `{"fy": 2024, "period_end": "2024-06-30", "display": "$1.80 billion"}`, about 20 tokens. Every result is resent on every later model call, so size is cost.
- The rows are the same display strings the writer will get; a test compares the two.
- Source IDs are left out on purpose: the loop model writes no prose, so it cites nothing.
- The provenance is not lost. `ToolSession.series` keeps every value with its `SourceRecord`, and citations are numbered at the end by the same Phase 1 code.

**A behaviour-preserving refactor, and how it was shown to be one.** Year selection moved from `ResearchWorkflow._select_years` to `fra.analysis.years.select_years` so that the workflow and the tools share one rule. Three things show nothing changed: a test holds a frozen copy of the old function and compares both on seven plans; the golden replays still pass; the diff of `workflow.py` is one call.

**The alternative we did not take.** One coarse tool, `research(companies, metrics, formulas, years)`: the Phase 1 plan as a single tool call. It needs the fewest model calls and maps straight onto `ResearchPlan`. But it is the planner under another name: the model could not react to an ambiguous company or a missing metric except by repeating the whole request. Handlers are kept thin so that this remains a cheap fallback if the measured cost of three tools exceeds the 3× limit.

**From the live check.** Gemini accepted the pydantic-generated schemas unchanged. The request was 818 input tokens, mostly schema text. Tool descriptions are not free: they are resent on every call of the loop.

**Limitations you should be able to state.**
- Nothing calls the registry yet; there is no loop.
- Two calls for one company can select different years. Combining them is a step 3 decision.
- Duplicate detection compares validated arguments exactly: the same metrics in another order count as a new call.
- The model can still *guess* between ambiguous candidates by resolving again with one candidate's ticker. Code cannot tell that from a legitimate retry; it is a matter for the loop's prompt and the evals.
- Display strings in tool results are always English. The report language applies to the writer and the renderer.

**Explain it yourself**
- The model sends `{"company_id": "0000320193", "metrics": ["revenue"]}` as its first call, with the correct CIK for Apple. What happens, and why is refusing a correct identifier the right behaviour?
- Why is "gross profit is not reported" a normal result, while "the SEC returned HTTP 503" ends the run?
- Where is the source of FY2023 revenue kept if the tool result does not contain it, and when does it get its "S2"?
- What would have to change to give the loop model source IDs after all?
- How do you know the year-selection refactor did not change Phase 1?

### 15. Research state: remembering the work, not the conversation

**Concept.** A workflow knows what it will do before it starts: the plan says so. An agent finds out as it goes, one tool call at a time. Something has to remember what was done, and there are two candidates:
- the **message history**, which is text the model wrote and read;
- a **state object** that code fills in as the tools run.

We use the second. The messages are never the source of truth: the report is built from `ResearchState`, which holds provider data and a list of requests, and nothing the model wrote except names chosen from closed lists.

**Cache and log are different things.**
- `state.series` is a *cache*: whatever the source returned. It holds every year of a metric, and it can hold series fetched by a call that was then refused.
- `state.requests` is a *log*: one line per call that succeeded.
- The report is built by reading the log and looking up only what it names in the cache.

That one rule is what makes a rejected call harmless. If the report were built from "everything in the cache", a refused call could still change it.

**Record last.** Each data handler writes its log line as its final statement. Every earlier step can fail, and then nothing was recorded. This is the cheapest form of atomicity: no undo is needed because nothing was done.

**Store requests, recompute results.** The tools show the loop model computed indicators. Those values are not kept. At the end `adapt` computes them again with `fx.compute` from the same series. There is then one calculation path, and the tool-time values cannot disagree with the report: a test compares them row by row.

**An adapter instead of a redesign.** The writer, validator, renderer and evals read a `ResearchPlan` and a `ResearchData`. Rather than teach each of them about agent mode, one function (`adapt`) converts the state into that pair. The cost is honest to state: a plan is one rectangle (metrics × formulas × years for all companies), and an agent's work need not be. So in agent mode the plan's `num_years` and `fiscal_years` are a summary, and the exact years live per company in the data.

**Requested vs assembled.** The report contains more than the agent asked for: the rectangle, formula inputs, and the prior year of growth formulas. This is Phase 1 behaviour, kept on purpose. What matters is that every extra value comes from the same deterministic pipeline with its own source, and that the difference can be computed (`requested_cells`).

**How the refactor was shown to be safe.** A test that compares new code with new code proves little. So the old `execute` was copied, frozen, into the test file, and the new one is compared against it on 19 plans. The golden fixtures are a second check that shares no code with either, and they are also replayed through the tools and the adapter.

**A lesson from writing the tests.** The expected source IDs for the two-company case were first written by hand, and were wrong: FY2021 net income is cited to the FY2022 filing, which was overlooked. The frozen Phase 1 copy was right. A hand-written expectation is also code, and can be the part that is wrong; check it against the fixture before changing the implementation.

**When code refuses to guess.** After an ambiguous "Acme", a successful "ACU" settles it, because the provider itself listed that company as a candidate. After a not-found "XYZQ", a successful "EXMP" settles nothing: no data links the two. The report keeps the "not found" line. A rule that is sometimes unhelpful but never wrong was preferred to one that reads better and sometimes hides a real failure.

**The alternative we did not take.** Build a `ResearchPlan` from the tool calls and simply run Phase 1 `execute` on it. No new assembly code, and parity for free. But it would resolve companies again from the query text (losing which company the agent actually used), ask the source again, and could not give two companies different years.

**Limitations you should be able to state.**
- Nothing runs this yet: there is no loop.
- The synthesised plan is exact for one company and a summary for several.
- The retained prior year is not a table column, but the writer does see it, as in Phase 1.
- Three judgements about the question are passed in, not derived. Where they come from is a step 4 decision.

**Explain it yourself**
- A `get_financials` call is refused with `year_limit` after it fetched net income. Where is that net income now, and why is it not in the report?
- Why are indicator values computed twice, and what would be lost by storing the first result?
- The agent asked for net margin for FY2024 only, and the report shows it for FY2022 too. Where did the FY2022 value come from, and how could you list every such value?
- Two companies show different fiscal years. What do `num_years` and `fiscal_years` in the plan mean then, and what reads them?
- Why does "Acme → ACU" remove a limitation while "XYZQ → EXMP" does not?
- What does the frozen copy of `execute` prove that a test using `assemble_company` on both sides could not?

### 16. A fallback must know what it is falling back from

**What was wrong.** The adapter had a kindness built in: if the provider refused `reasoning_effort`, drop it and try again. The test for "refused `reasoning_effort`" was: the request failed with HTTP 400 and the error text contains the word "reasoning".

That is a guess, and a guess that changes a request is dangerous:
- A 400 about a tool call can contain "reasoning" ("required for reasoning models"). The adapter would drop the parameter and resend. The real error would come back, now attributed to a request we had altered.
- The drop was permanent. Every later call of the run would lose its cap on thinking tokens, which are billed as output. In a loop of six calls that is a silent cost increase with one misleading trace line.
- The text searched was not even the provider's message: it was our own string, URL included, with the body cut at 500 characters.
- It ran before the `json_schema` fallback, so a schema error mentioning "reasoning" never reached the fallback meant for it.

Nothing had gone wrong yet, for an unglamorous reason: no test covered this branch, and no recorded run ever triggered it.

**The rule now.** Change the request only when the provider says, in its own error object, that this parameter is the problem.
1. HTTP 400, and the body is JSON with an `error` (the usual object, a one-element list as Google sends, or plain text under `error`).
2. `error.param` is exactly `reasoning_effort`; **or** `error.message` contains `reasoning_effort` as a whole word and a phrase that rejects it, and `error.param` does not name something else.

Everything else is raised as it came. One retry, and the retry is identical apart from the missing key.

**Why two conditions and not one.**
- `param` alone would be the strictest rule, but Google-style errors have no `param`; they say `Unknown name "reasoning_effort": Cannot find field.` in the message.
- The identifier alone would fire on a message that merely quotes the request.
- "Whole word" matters: `max_reasoning_effort_tokens` is a different field.

**The trade-off, stated plainly.** The rule can now miss a real rejection worded differently ("thinking is not supported for this model"). Then the run fails with the provider's message instead of degrading. That is the chosen direction of error: a loud failure costs one config line (`LLM_REASONING_EFFORT=`); a silent wrong fallback costs money and hides a bug. The list of phrases is a judgement, not a specification.

**A small design point: carrying the evidence.** The adapter could not read the provider's error because the exception only held a formatted string. `HttpError` now has an optional `body`. The message text did not change, so nothing that prints or matches it is affected.

**What the live probe showed (2026-10-12).** `evals/probe_reasoning_effort.py` sent one plain and one tool request with `reasoning_effort="low"`. Both were accepted on the first attempt; no fallback fired. So the rejection path is still unobserved: the rule rests on documented formats, and the probe only proves it is not needed for this model today.

**Compatible is not the same as cheaper.** The surprise was in the token counts.
- The plain request answered "ok" and was billed **124** output tokens. The tool request was billed 77.
- The earlier recordings, made with the parameter unset, show output equal to the visible completion (16, 36 and 26 tokens): no hidden thinking at all.

That comparison had different prompts on each side, so it was followed by a controlled pair (`evals/probe_reasoning_ab.py`): the same one-line request, two fresh clients, the only difference being the parameter.

| | A: omitted | B: `"low"` |
|---|---|---|
| HTTP attempts | 1 (200) | 1 (200) |
| Provider `usage` | prompt 8, completion 1, total 9 | prompt 8, completion 1, total 132 |
| Billed as we count it | 8 in / 1 out | 8 in / 124 out |
| Reasoning tokens reported | none | none |
| Estimated cost | $0.000003 | $0.000188 |
| Latency | 11.8 s | 14.1 s |
| Fallback | no | no |

**Observed:** with the parameter, `total_tokens` exceeds prompt plus completion by 123, and the visible answer is the same single token. The earlier probe gave the same 124 for the same prompt.

**Interpretation (a hypothesis):** this model does not think by default, and `reasoning_effort="low"` turns thinking on at a low level. A setting we had described as a cap would then add about 120 output tokens to a call.

**What this does not establish:**
- how the extra scales with a real prompt (a plan, a tool turn, a report): it may be far from 120;
- whether answers get better with it, which is the reason one might pay for it;
- anything about latency: both calls took over 11 seconds for one word, which is provider load, not the parameter;
- that it is stable: two samples of B, one of A.

Two things did hold up. The provider does not label these tokens (`reasoning_tokens` is absent), so only the adapter's rule of billing `total − prompt` as output made them visible. And the general lesson: a parameter's name tells you what it is for on the provider that invented it, not what it does on the one you are calling. Measure it.

**Why this matters for the step 4 benchmark.** Thinking tokens are output tokens, the expensive kind. The agent is judged against a limit of 3× the workflow's cost, so both modes must run with the same `reasoning_effort` setting, and the trace of every benchmark run must be checked for `llm_fallback`. A run in which the parameter was dropped part-way is not comparable with one in which it was kept.

**The same weakness, left in place on purpose.** The `json_schema` fallback fires on any 400 while a schema is requested. It was not changed here: it is Phase 1 behaviour, it cannot fire on tool calls, and fixing two things in one commit would blur what each fix did. It is recorded as a known risk.

**Explain it yourself**
- The provider answers 400 with "Function call is missing a thought_signature; required for reasoning models". What did the adapter do before, and what does it do now?
- Why is dropping the parameter for the rest of the run acceptable after a clear rejection, and harmful after a guess?
- Why not simply match the text `reasoning_effort` anywhere in the response?
- A new provider rejects the parameter with "thinking is disabled for this model". What happens, and what are the two ways to deal with it?
- What must be true of `reasoning_effort` for the workflow-versus-agent cost comparison to be fair?

### 17. The agent loop: who decides what, and how it stops

**Concept.** An agent loop is a `for` loop around a chat API. Each pass sends the conversation so far, and the model answers with requests to run tools. Code runs them, appends the results, and goes round again. What makes it an *agent* is only this: the model chooses the next step after seeing the last result. Everything else here is about keeping that one freedom from costing us the properties Phase 1 established.

**What the model decides, and what it does not.**

| The model decides | Code decides |
|---|---|
| Which company names to look up | Which company a name is |
| Which metrics and indicators, for how many years | Every value, every calculation, every citation |
| When it has enough | Whether that claim is acceptable, and when to stop regardless |
| Three judgements about the question | What a missing judgement means (nothing is assumed) |

**The conversation is not the result.** The loop returns a `ResearchState` that the tools filled, plus how it ended. The messages are thrown away. That is why the model's plain text can simply be discarded: nothing downstream was going to read it.

**A loop needs more than one way to stop.**
- **The model says so:** `finish_research` or `ask_clarification`.
- **A count:** 8 model calls.
- **No progress:** two turns in a row in which nothing succeeded. This one rule covers a model repeating a call, repeating a mistake, or asking for a company it never resolved.
- **Money:** the run's budget, checked before every call.
- **The world:** an outage is raised, not handed to the model.

Each has a different outcome on purpose. A model that stops early still leaves real data behind, so the report is built and says it is partial. A budget or an outage ends the run, because nothing the model does can fix either.

**Ending tools are tools only in appearance.** `finish_research` is offered to the model like `get_financials`, because a tool call is the only structured thing a model can say during a tool conversation: tools and a JSON schema cannot be combined in one request. But it runs nothing. It is the model handing over three fields, validated by pydantic like any other arguments. It lives in the loop, not the registry, because the registry's contract is "run this and tell the model what happened".

**A judgement that must never be defaulted.** Whether the question asks for investment advice is a judgement only the model can make, and two of the guardrail's three layers read it. The loop can end without the model having said it (text, a stall, the call limit). Three options:
- default it to false: the guardrail silently loses two layers exactly when the model misbehaved;
- default it to true: a normal question gets a refusal it did not earn;
- **ask**: one small extra call that sees only the question. If that fails too, there is no report.

"Fail without a report" sounds harsh, and it is the safe direction: a missing report costs a retry, a report built on an assumed flag can be wrong in the one way this tool must not be.

**"Parallel" tool calls are sequential here, and that hid a hole.** The model may send several calls in one turn; code runs them in order. Checking whether two data calls in one turn interfere turned up something else: a data call placed after `resolve_company` in the *same* turn passed the "this id was resolved in this run" check, although the model had not yet seen any id. It could only have come from the model's memory, which is exactly what the check is for. The loop now only accepts ids that were visible before the turn began. The lesson is about the wording of an invariant: "resolved in this run" and "shown to the model" were the same thing until several calls shared a turn.

**Partial work must look partial.** A report on one company, in answer to a question about two, reads as complete unless something says otherwise. Code cannot understand the question, but it can state two facts it does know: the loop was cut short, and a company was identified without data being retrieved. Both go first in the limitations and into what the writer is given. What code cannot know is stated as a limitation of the design, not papered over.

**Estimates are for deciding what to measure.** The design estimated 1,600 input tokens for the first loop call; the live probe measured 2,123. The prompt was a third longer than guessed and the two ending tools' schemas cost more than twice the guess. The cost per question moved from 76% to 85% of the limit. Nothing was wrong, and nothing was decided on the estimate, which is the point of labelling it one.

**What the live probe added that no offline test could.** With the real prompt and schemas, the model resolved, asked for both data tools in one turn, and ended with `finish_research`; it asked a clarifying question in one call when no company was named; and the provider's signatures survived three turns. One sample of each: it shows the design works, not how often.

**The alternative we did not take.** Always make a small "triage" call before the loop, so the three judgements exist on every path and `finish_research` needs no arguments. One code path instead of two. But it adds a call, several seconds and one more chance of a provider outage to every run, to protect against endings that should be rare.

**Limitations you should be able to state.**
- The loop cannot be selected from the command line yet; a clarification question is stored but not shown.
- A company the model never looked up, in a run the model ended normally, leaves nothing for code to report.
- Exact duplicate detection lets a reordered request run twice.
- The cost margin is about one extra model call per run, estimated from one sample.

**Explain it yourself**
- Name the five ways the loop can stop. For each: is a report produced, and why?
- The model answers "Apple's revenue was $394 billion" instead of calling a tool. Where does that sentence go?
- Why is `finish_research` offered as a tool, and why is it not in the registry?
- The loop hits the call limit on a question that asked whether to buy a stock. Follow the advice flag from there to the rendered notice. What happens if the extra call returns invalid JSON twice?
- The model sends `resolve_company("Apple")` and `get_financials("0000320193", ...)` in one turn. What happens, what does it cost, and which rule would have been broken otherwise?
- A question names two companies and the report shows one. Which two situations does code flag, and which one can it not see?
- The design estimated 1,600 input tokens per loop call and the probe measured 2,123. What changed in the conclusion, and what did not?

### 18. Adding a second mode without changing the first

**The problem.** The agent must show its outcomes (a question back to the user, a cut-short run) on the same pages, through the same code, that the validated workflow uses. Every change to shared code is a chance to change Phase 1 output by accident, and Phase 1 output is what the agent is compared against.

**Three techniques, used together.**
1. **Freeze the old output before touching the code.** The golden replays check data, not pages. So six workflow pages and two real traces were rendered by the unchanged code and saved; the new code must reproduce them byte for byte. The only field normalised is the timestamp, because it is a clock reading, not logic. A snapshot written after the change would only prove that the code agrees with itself.
2. **Make every change additive, with a default that means "as before".** `RunResult.loop` is a new last field defaulting to None. `report.json` gains an `agent` key only in agent mode. `run_start` gains `mode`, and a reader treats its absence as workflow. Old consumers and old traces keep working because nothing they read changed shape.
3. **Put the difference behind a neutral hook.** `report()` asks `writes_report(data)` and `loop_summary()`. The workflow answers "if there is data" and "none"; the agent answers differently. The shared pipeline stays one piece of code, and the rule "a clarification calls no writer" lives with the agent.

**When a fix is allowed to change old output.** "No company could be identified" was printed whenever no report was written, including when a company *was* found but had no data. Changing it alters workflow output, so the rule was narrow and stated in advance: change the sentence only where it was false, show by test that exactly one sentence changed, and confirm that no golden or baseline case reaches that path. Preserving a false sentence for the sake of stability would have been the wrong kind of compatibility.

**Distinct outcomes need distinct pages.** A report, a partial report, no data, and a question back to the user are four different answers. The alternative for a clarification after some data had been gathered (show that data plus the question) was rejected: half a report with a question attached reads as an answer.

**What the smoke runs added.** Both pages were right; one wording slip ("1 model calls") showed up only when a run actually made one call. The writer's input in agent mode was a third smaller than in workflow mode for the same question, because the agent asked for fewer series: cost depends on what the model chooses, not only on how many calls it makes.

**Explain it yourself**
- Why do the golden replays not protect the workflow's Markdown, and what does?
- Why must the snapshots be captured before the renderer changes, and why is only the timestamp normalised?
- A script reads `report.json` from an old workflow run and a new one. What differs, and why does the script not break?
- Where does the rule "a clarification calls no writer" live, and why not in `report()`?
- The agent retrieved Example Corp's data and then asked which Acme was meant. What does the user see, and where is the data?
- Which workflow page changed in step 5, by how much, and why was that acceptable?

### 19. Measuring two systems fairly

**Concept.** An evaluation is only as good as its comparability. The agent is judged against a rule written before it existed (§7): at least as accurate, no added grounding problems, at most 3× the cost. Step 6 builds the instrument; the hard part is changing the instrument without changing what it measured before.

**A new evaluator version needs proof, not a promise.** Evaluator 3 adds agent checks. The danger is that it also scores the workflow differently, and baseline v2 silently stops being comparable. Two pieces of evidence:
- a frozen copy of evaluator 2 compared with evaluator 3 on many runs and expectations, failing ones included: a test that would fail if a single verdict moved;
- **re-scoring the real baseline from its saved runs**: 23 of 23 verdicts identical, with today's validator reproducing every saved validation. This is the stronger evidence, because it uses the real reports, not fixtures.

**Separate the overrides from the original.** Agent-mode expectations live in an `[expect.agent]` table that workflow scoring cannot see. A test parses each case file as it was at `83e0332` and checks that only that table was added.

**Not every failure is the system's failure.** A 503 after three retries says something about the provider, not about the agent; counting it as a failed answer would punish the agent for making more calls. Counting it nowhere would hide that more calls means more exposure. So every attempt gets one outcome: completed, failure, outage or stopped. Quality uses the first two; outages are reported beside them.

**Partial credit is a trap.** A run that stopped early but whose numbers were right could pass every number check. The `ending` check fails it anyway: an incomplete answer must not count as an answer.

**A rule you keep versus a distinction you report.** The agent asked for `revenue` only; net income still reached the report as a formula input. The approved rule says "requested", so that run fails `plan_metrics`. Rather than redefine the rule, the report shows "asked differently, shown in the data". The owner can then judge with evidence whether the rule should change, through a new evaluator version.

**Three budgets that sound alike.** The application's $0.10 per run is part of the system under test. The evaluation's $0.20 campaign budget and $0.01 per-run limit protect the person paying. The 3× rule is a comparison of means. The first is never altered by the evaluation; the second is enforced by a wrapper around the model client, checked before every call; the third is computed afterwards. "Before every call" has a precise consequence worth stating: the limit can be exceeded by one call, never by more.

**One word, two readings: "completed".** §10.2 says the cost is measured "per completed run". Does a run that crashed with an error count? For accuracy it must: excluding it would hide the agent's failures. For the cost mean it must not: a run that failed after one cheap call would pull the average down and make the agent look cheaper because it failed. So the failed run is in the pass-rate denominator, out of the cost mean, and its cost is shown on its own line. Baseline v2 had no such run, so its reference is the same under either reading. A definition is only settled once you have tried it on the awkward case.

**Saving errors is saving data.** An error body is the best evidence for diagnosing a rejected request, and it is also text a provider wrote, which may echo what it received. The saved fields are redacted before they are cut to length: a key split in two by a truncation would otherwise survive in pieces.

**The order of a measurement is part of the method.** The first live attempt stopped after three outages, all on the one case outside the gate, because cases ran alphabetically. Nothing was wrong with the agent, but nothing was measured either. Running the gate cases first puts whatever budget and patience the provider allows where the decision is made. Inside a case, alternating which mode goes first prevents one mode from always paying for the cold cache. Neither change alters what a run is or how it is scored, and that is the test for whether an ordering change is allowed mid-evaluation.

**"Not evaluated" is not "failed".** A report that prints FAIL for a criterion with no evidence invites the wrong conclusion. The wording now separates the two; the arithmetic is the same.

**Keep everything, replace nothing.** Each attempt is written as it finishes, interrupted campaigns keep their attempts, and a targeted re-run is a new file marked as such. An evaluation that deletes its bad runs is measuring something else.

**Explain it yourself**
- How do you know evaluator 3 scores the workflow exactly as evaluator 2 did? Which of the two pieces of evidence is stronger, and why?
- An agent run ends with "the model stopped calling tools", and every number in its report is right. Does it pass? Why?
- A run fails with HTTP 503 after its second model call. Is it counted in the pass rate? In the cost mean? Where does its cost appear?
- The per-run limit is $0.01 and each call costs $0.004. How much can the run cost before it is stopped, and why not exactly $0.01?
- Why is the 3× rule not enforced during the campaign?
- What would have to happen to accept "shown in the data" instead of "requested" as passing `plan_metrics`?

### 20. Phase 2 wrap-up: what the agent changed, and what decided the default

**What was built, in one sentence.** A tool-calling loop that replaces only the research step of the workflow, feeding the same writer, validator and renderer through one adapter (ADR-0008).

**Lessons that outlast Phase 2.**
- **Extend at a boundary, don't rewrite.** Because the agent hands `adapt` the same `ResearchPlan` and `ResearchData` the planner did, nothing downstream learned about agents, and every refactor could be checked against frozen Phase 1 behaviour. The price is a plan that is only a summary when the agent's work is not one rectangle.
- **The model chooses, code acts and remembers.** The model picks steps and names from closed lists; values, calculations, citations, limits and the final state belong to code. That is why a discarded conversation loses nothing.
- **Measure the provider, not the specification.** Thought signatures, absent `content`, parallel calls and `reasoning_effort` turning thinking on were all found by small live probes, then frozen as offline contract tests.
- **Freeze before you change.** Golden replays, page snapshots, frozen copies of old functions and a re-scored baseline: each made a "nothing changed" claim checkable.
- **Separate kinds of evidence.** A test result, a campaign figure, a design decision, a known limitation and an idea are different things. The outage argument shows why: the agent made twice the calls and retried far more, yet had no outage in the campaign. "More exposed" is an inference from the design, supported by the retries, not an observation.

**A rule can be necessary without being sufficient.** The acceptance gate (accuracy, grounding, cost ≤ 3×) was written before the agent existed, and the agent passed it. Passing made the agent *eligible* as the default, not *chosen*. The decision also weighed what the gate does not measure: latency, the number of calls exposed to the provider, how thin the evidence is (one campaign), and what the agent actually does better (asking which "Johnson" was meant, on one case). Equal accuracy at twice the cost, for an advantage available with `--mode agent`, kept the workflow as the default. A gate turns "is it good enough?" into a measurement; "should it be the default?" is still a judgement, and it is recorded with its reasons so it can be revisited.

**When to reopen it.** New campaigns, a different model, more ambiguity cases, new data sources. Each is a reason to look again with evidence, never a trigger that flips the default by itself.

**Explain it yourself**
- Which single method does the agent replace, and how do the writer and validator get what they need without knowing about the agent?
- The agent passed all three acceptance criteria. Why is the workflow still the default, and what would have to be true to change that?
- Why is "the agent is more exposed to outages" stated as an inference? What was measured instead?
- What does `ambiguous-johnson` show, and what does it not show?
- Name one alternative to the agent that would also fix ambiguous names, and why it was not part of Phase 2.

## Phase 2 self-check

1. Draw an agent run from the question to the rendered page, and mark which parts are model, which are code and where `adapt` sits.
2. Open an agent run's `trace.jsonl` and explain each `tool_call`, the `loop_end` and the `adapted` event.
3. Name the ways the loop can stop, and what the user sees after each.
4. Explain how the tools keep the model from supplying a figure or an identifier it remembers.
5. Explain how you know the workflow's output did not change during Phase 2.
6. Read the campaign report and state the gate result, the cost ratio and two limits of the evidence.
7. Explain the default-mode decision in ADR-0008 and one reason that would make you reconsider it.

## Phase 2.5 — `fra chat`: follow-ups and clarifications (ADR-0009)

### 21. Structured state versus replayed history

**Concept.** A chat needs the second question to know about the first. The usual way is to resend the whole conversation: every earlier user message, model answer and tool result. The other way is to keep a small, typed summary of what was done and give the model only that. `fra chat` does the second: each turn is an ordinary agent run, and code adds a labelled context block (companies with tickers, metric and indicator names, fiscal years) built from the last validated turn's `ResearchData` and plan.

**Why not replay.** Three problems, each concrete in this code:
- **The page could be empty.** The report is built from the current run's `ResearchState`. A model that has seen last turn's tool results may answer "and its margin?" without calling a tool, and code would then have nothing to report.
- **Figures would come back as text.** Earlier report prose contains numbers. Resent as conversation, they become something the model could repeat without a tool, which is exactly what the hard rules forbid.
- **Provider data would have to survive.** Gemini attaches a `thought_signature` to tool calls and rejects a follow-up request without it. Inside one run the adapter keeps it (`ToolCall.provider_extra`). Across runs nothing is kept.

**What was established by reading the code, and what was not.** By inspection: every request a run makes starts from `[system, question]`; the loop's messages are thrown away at the end of a run; provider data on text messages is never stored. So a design with no replay needs no signature to survive between turns: a fact about our code. Whether Gemini would *accept* replayed past turns without their signatures is a fact about the provider; it was not tested, and the design does not depend on it. The Step 4b plumbing check confirmed the first part live: no request carried a message from an earlier turn.

**The alternative not taken.** Replay the last N exchanges (ADR-0009, option C). It keeps more of the wording, but brings all three problems back for N turns and adds a choice of what to cut. No target follow-up needed it.

**Limitations you should be able to state.**
- A follow-up costs about one agent run: the company is resolved again, because ids are accepted only after `resolve_company` shows them in the current run.
- One turn of context only: "the company before last" has no referent.
- Nothing survives the process.

**Explain it yourself**
- Why does replaying the conversation risk an empty page, even if the model's answer is correct?
- Which part of the thought-signature question is settled by reading our code, and which would need a live test?
- The context holds fiscal years but no other numbers. Why are years allowed?

### 22. Composed versus original question: who reads which

**Concept.** One turn has three texts: what the user typed (`original`); what the page should show (`display_question`: the original, or on a clarification answer the original research question); and what the loop receives (`composed`: context block + input). Each reader gets exactly one of them.

**In this code.** `run_turn` calls `research(composed)` and `report(display_question, …)` directly; `run()`, the writer, the validator and the renderer did not change. The trace and `context.json` record the original and the composed text.

**Keeping tool-supplied context from reading as user facts.** The block is fixed code text, labelled as supplied by the research tool and not part of the user's question, and separated from a "[Current question from the user]" line. It carries no earlier question text, so nothing a user or model wrote in a previous turn can come back looking like an instruction or a fact. The writer never sees the block: the page answers what the user asked, not what code added.

**The alternative not taken.** Ask the model to rewrite the follow-up as a standalone question ("And its margin?" → "What is Apple's net margin?"). Readable, and one text instead of three. But it is one more model call per turn, and the rewritten question would be model text naming a company the user never typed, which the page would then present as the user's question.

**Limitations you should be able to state.**
- The saved page does not show the carried context; the CLI prints it and the run folder records it.
- A clarification's `plan.json` interpretation is the composed text.

**Explain it yourself**
- On a clarification-answer turn, which question does the page show, which does the trace record, and which does the loop get?
- Why is the earlier question not carried verbatim, even though it would help the model?
- Why does the writer never see the context block?

### 23. A small deterministic state machine

**Concept.** "Which Johnson did you mean?" makes the next input an answer, not a question. Something must decide which it is. Here code decides, from company ids, resolution records and the reply text, between `research()` and `report()`, with no extra model call.

**In this code.** Two states (`IDLE`, `AWAITING`) and one parked slot; transitions T1–T8 (ADR-0009 Decision 4). Three choices are worth being able to defend:
- **A conservative T6.** A reply counts as an independent new question only if all three hold: the data is only for non-candidate companies, each of those companies is named in the reply (its resolving query or ticker, as whole words), and the reply names a financial term. The first design also had a minimum word count; the owner dropped it because "Pfizer revenue?" is two words and a legitimate request. Length measured nothing the three conditions do not.
- **Resolution versus completion (T3/T3i).** A candidate in the data proves the company was identified, not that the question was answered. Only a finished, validated report (T3) clears the pending question and replaces the context. An early ending or a report with warnings is T3i: the page is shown, and the question stays pending.
- **An explicit end for T5.** When the reply identified nothing, no writer runs and no page is written, but the trace still ends with `run_end` `"ended": "clarification_needed"`. Without it, a T5 folder would look like a crashed run, which has no `run_end`.

**The trade-off.** The rules are cheap, testable and never guess, but they can misread a reply: one that names a non-candidate and a metric is read as a new question (T6). The original question is parked and printed, never lost; `/resume` brings it back.

**The alternative not taken.** Ask the model to classify the reply ("answer, new question, or unclear?"). It would read intent better, but it is one more call per answer, one more exposure to outages, and a judgement no unit test can pin down.

**Limitations you should be able to state.**
- Live coverage is partial. The Step 4b traces record T3 (3 turns), T4 (1, F1) and T6 (1, F2), and T7 as two answer turns that failed by outage and left the pending question unchanged. T3i, T5, T6b, T8 and the commands (`/cancel`, `/resume`, `/reset`) never occurred live; they are covered by offline tests only. T5 was among the acceptable outcomes of the two focused answer turns (F1, F2), but did not occur in either.
- Pending and parked questions do not survive the process.

**Explain it yourself**
- The user replies "JNJ" to "which Johnson?". Why can this never be T6?
- Why was the word-count rule dropped, and which condition does its job now?
- A reply leads to Johnson & Johnson's data, but the loop stops at the call limit. Which transition is it, and what happens to the pending question and the context?
- How do you tell a T5 run folder from a crashed one?

### 24. Observability is not correctness

**Concept.** A rule such as "a company the user names wins over carried context" can be *enforced* by code, *instructed* to the model, or *observed* after the fact. These are different guarantees.

**In this code.** Code enforces what is offered (one turn of context, no ids) and that every company is resolved again. Precedence itself is only instructed, in the context block. After each turn code compares the companies in the data with the carried ones: carried and new together, without comparison wording, raises a flag in the CLI and the `chat_turn` event. The flag changes nothing.

**Why the flag is not the test.** F3 (a new company without comparison wording) expects Microsoft alone. A run that researched Apple and Microsoft would raise the flag and still be a behaviour failure: the evaluation checks the companies against the frozen expectation, not whether a warning appeared. In Step 4b, F3 researched Microsoft only and no turn raised the flag. One run of F3 shows the instruction worked once, not that it always does.

**The alternative not taken.** Enforce precedence by dropping carried companies the user did not name. Deciding "did not name" from free text needs entity extraction, which is out of scope, and a wrong guess would silently remove a company the user wanted.

**Explain it yourself**
- Which parts of precedence are enforced, which instructed, which observed?
- A turn raises the precedence flag. Has something gone wrong? How would you find out?
- Why does F3 fail on "Apple and Microsoft" even though the flag works as designed?

### 25. Cost ledgers: session, evaluation, trace

**Concept.** Three ledgers count the same responses for different readers:
- the **trace** (`RunTrace.cost_usd`): what one run used;
- the **session** (`ChatSession.spent_usd`): what a chat has used, added once per turn from the trace, however the turn ended;
- the **evaluation** (`CostGuard`, reused unchanged from `fra.campaign`): what the evaluation spent, health check included.

The evaluation's record checks that they agree on every turn; in Step 4b they did.

**Check before the call, and the one-call overshoot.** Every limit is checked *before* a model call, because a call's cost is known only after it. So a limit can be passed by the cost of one call, never by more. A test pins this ("one call over" in `tests/integration/test_chat_eval_runner.py`).

**Estimate, not bill.** All three use provider-reported tokens at list prices. The actual bill can differ, and a call interrupted in flight (Ctrl-C, a dropped connection) returns no usage, so it is in none of the ledgers. That is why the CLI says "estimated cost" and "session budget", never "charged".

**Two limits that sound alike.** The session's $0.10 is part of the product and applies to every `fra chat`. The evaluation's $0.15 guard protects the person paying for the evaluation and applies to `run_chat_eval.py` only.

**The alternative not taken.** Check the session budget only between turns. Simpler, but one runaway turn could then spend up to the full per-run limit past the session's end. Passing `min(MAX_COST_PER_RUN_USD, what is left)` as the run's limit reuses the existing check before every call.

**Explain it yourself**
- The session has $0.006 left and a call costs about $0.004. Can the session end above $0.10? By how much at most?
- Why are failed and interrupted turns counted, and what about the call that was interrupted?
- Why does the session pass its remainder to the run as a limit, rather than check only between turns?

### 26. Four evaluation axes, kept apart

**Concept.** A chat turn can go wrong in different ways, and one merged score hides which. Each turn is judged on four axes that are never combined:
- **plumbing:** did the code do what the design says (composed text, no replayed messages, page question, transition, context update, one `run_end`, ledgers agree)? Re-derived independently of `run_turn`;
- **grounding:** did the final report pass the unchanged validator?
- **behaviour:** did the model reach the expected companies (by CIK), metrics, ending and transition?
- **environment:** did something outside the system fail (model API outage, SEC outage, configuration, an evaluation stop, a session limit)?

**Environment is never interpretation.** An HTTP 503 says nothing about whether the model understood "the pharma one", so a conversation with an environment failure is excluded from the functional verdict; it is not hidden either: it is listed in the report and counted in the operational completion rate. Missing source data for an expected company is different: the turn still fails behaviour and the conversation fails, but its category is `data_unavailable`, not an interpretation failure, so the report never blames the model's reading for a gap in the filings.

**A validated report is not the right company.** Grounding proves every number in the prose exists in the data. It cannot tell whether the data is for the company the user meant: a perfectly grounded report on Johnson Controls is still the wrong answer to "the pharma one". That is why behaviour is a separate axis.

**Explain it yourself**
- A turn's report passes the validator but is about the wrong company. Which axes pass and which fail?
- Why is an outage excluded rather than counted as a failure, and where does it still appear?
- Why are the plumbing checks re-derived instead of trusting what `run_turn` returned?

### 27. Expectations frozen before the run, and recomputed from artifacts

**Concept.** An expectation written after seeing the output measures nothing. Every turn's expectation (companies by CIK, metrics, ending, transition, state, page) was written in `evals/chat_cases.toml` before the live run, and the file's sha256 is recorded in every result.

**Each expectation is itself tested.** For every turn there is a passing and a failing outcome in `tests/unit/test_chat_eval_cases.py`. An expectation that accepted everything would pass its good example and fail on its bad one. This is §15's lesson again: an expectation is code, and can be the part that is wrong.

**Recomputation.** `evals/chat_report.py` recomputes every verdict from the saved run folders and the cases file, and reports differences; it warns if the cases file no longer matches the recorded hash. In Step 4b: 40 turns, 0 differences. The verdicts are reproducible from artifacts, not only from the process that wrote them.

**Explain it yourself**
- Why is the cases file's hash recorded in every result, and what happens if it no longer matches?
- What would a test of only the passing outcome fail to catch?
- What does "0 differences on recomputation" prove, and what does it not?

### 28. What Step 4b does and does not show

**What it shows.** Every conversation that completed passed (18/18: core 15/15, focused 3/3); 40/40 completed turns passed plumbing, grounding and behaviour; 32 reports were grounded on the first draft; no `llm_fallback`; transitions recorded live: T3 (3 turns), T4 (1) and T6 (1), plus T7 (two outages after the research left the pending question intact).

**What it does not show.**
- **Reliability.** 2–3 completed runs per core scenario and 1 per focused case: evidence that the design works, not how often.
- **The five excluded conversations.** Each ended with an HTTP 503 after retries; by owner decision they were not re-run. Operationally 18/23 completed.
- **A healthy provider.** 103 retries for 150 calls, inside 53 minutes that also include a 10-second pause between turns. The retries measure exposure to the provider, not the design.
- **Some paths at all.** T3i, T5, T6b, T8, `/cancel`, `/resume` and `/reset` never occurred live; they are exercised only offline. No live trace contains `"ended": "clarification_needed"`.

**Explain it yourself**
- State the functional and the operational result of Step 4b in one sentence each, and say why they are kept apart.
- Why were the five exclusions not re-run, and what could a re-run have changed in the conclusion?
- Name two behaviours you would still want to see live.

## Phase 2.5 self-check

1. Draw two chat turns: what `compose` produces, what the loop, the writer and the page each receive, and where the session changes.
2. Explain why `fra chat` never resends earlier messages, and which part of that argument was not tested live.
3. A session is asked "which Johnson?". Walk these replies through the state machine, naming each transition and the state after it: "Pfizer revenue?", then `/resume`, then "the pharma one" (with a validated report).
4. Explain the difference between the precedence flag and the F3 expectation.
5. Explain the three cost ledgers, the one-call overshoot, and why the figures are estimates.
6. Read the Step 4b report and state its functional result, its operational result and three limits of the evidence.

## Milestone V — Validation and portfolio readiness

### 29. Who may read the filings, and why reading is gated (S3, D12)

**The problem.** The S3 pilot checks FRA's figures against the filed statements. That check only means something if the person recording the "right" answer has not seen FRA's answer first. Someone who has seen 391,035 tends to find 391,035, and a reader who also knows which tag FRA used tends to judge that tag as fitting. This is anchoring, and the blind protocol (D9) exists to prevent it.

**Why the reading is owner-only.** The owner records the ground truth by reading the filings by hand. Claude is excluded for two reasons. First, Claude has seen FRA's code and its concept mapping, and once the pilot runs it would also handle FRA's collected output, so its reading could not be blind. Second, any page Claude opens is a request made by the project's tooling, which the Tier 3 rule on live calls covers; automated reading would also blur the line with automated collection (D7), which is decided separately.

**Why manual reading is still gated.** The tier policy puts "any live call" in Tier 3 and does not say whether a person reading sec.gov counts. Rather than assume an exception, the owner treated it as Tier 3 and approved a narrow scope (the pilot companies' annual filings and Inline XBRL viewers, and four candidates' cover pages) and a fixed duration (45 × 24 hours) that starts only when the owner activates it. Tying the period to an explicit activation, not to the date the decision was written down, means the clock cannot run out before the work starts. The regression gate is recorded as not applicable, with the reason, because reading changes nothing in the repository.

**Limits.** The protocol reduces anchoring; it does not remove reading errors. Those are handled by the Apple control, by recording page and line for every value, and by re-checking every non-CORRECT cell and a random sample of CORRECT ones. The one non-blind step, the equivalence judgment when FRA's concept differs from the line's concept, is flagged in the results rather than hidden.

**Explain it yourself**
- Why must the ground truth be recorded before FRA's values are seen, and what could go wrong otherwise?
- Give two reasons the reading is done by the owner and not by Claude.
- Why does D12's 45-day period start at activation rather than when the decision was recorded?

### 30. Sealing the collected evidence (S3 WS2, ADR-0010)

**The problem.** D8 wants FRA's extracted figures committed as evidence at collection time; D9 forbids anyone from seeing them before the ground truth is frozen. A file that is committed but readable breaks D9; a file that is readable later but not committed now cannot prove it was not changed. Sealing resolves both: the run commits ciphertext, and the plaintext appears only after a checkable freeze.

**Why authenticated encryption, and why not our own.** Confidentiality alone is not enough: the pilot must also show the sealed extraction was not altered between collection and scoring. With authenticated encryption, a wrong key or a single changed byte makes unsealing fail; it never yields different plaintext. A first plan built a cipher from the standard library (a SHAKE-256 keystream with an HMAC); the owner rejected it, and rightly: hand-made constructions are where confidentiality or integrity quietly fails, and an evidence seal is only as credible as a scheme a reviewer can name. Fernet (AES-128-CBC with HMAC-SHA256, encrypt-then-MAC) from `cryptography` leaves no nonce or mode to get wrong.

**The dependency step (Tier 3) and what it taught.** A new dependency falls under a hard rule, so it was a separate Tier 3 step with its own ADR, done before any WS2 code: `cryptography` 50.0.2 in the **development** group only (`src/fra` never imports it). Two lessons. First, a lockfile that passes locally is not yet proven: the first real install of the Linux wheel happened in CI (`uv sync --locked`), which a Windows machine cannot simulate. Second, keep the sealing code behind a small interface (`SealBackend`) so the algorithm is one module's concern.

**How the collection works.** `collect.py` reads only the frozen `definition-v1.toml` (by name and hash), requests the 11 real CIKs through `HttpClient` (the small-cap slot, `cik = 0`, gets none), captures each body in memory, runs FRA's own extraction, seals the extraction, the inventory and each raw body into a staging folder, and renames the folder only after every step succeeded and the clock is still inside the as-of window. Any failure deletes the staging folder: a half-collected pilot cannot be mistaken for a complete one.

**Exact time, not approximate time.** The as-of date is a US Eastern calendar date (C2), but the script never computes daylight-saving rules. The D7a authorisation supplies the exact UTC bounds of that Eastern day; the script only checks them for consistency (a span of exactly 23, 24 or 25 hours, starting on the as-of date) and checks the clock against them twice. Checks of this kind can refuse a run; they can never widen the window.

**What the plaintext manifest may say.** Metadata only: who and what was requested, statuses, attempts, `entityName`, sizes, the SHA-256 of each raw body (D-1) and of each sealed file (D-2). A plaintext hash of the extraction or inventory was deliberately left out: integrity after the freeze comes from authentication plus the committed ciphertext hash, so no pre-freeze fingerprint of FRA's output is needed. Error messages are a leak path too: `HttpClient` errors quote the response body, so the script prints only the error class, status and URL.

**The unseal gate.** Unsealing needs three facts that git can check: the freeze commit is an ancestor of HEAD, the ground-truth file at that commit has the stated hash, and the working copy still has it. The order of events (freeze, then unseal) becomes verifiable from the history.

**Limits.** The seal is procedural against the owner, who holds the key. Losing the key or the raw backup is unrecoverable: X5's `D_FILTER_GAP` and the SOURCE_CONFLICT test need the raw snapshot after the freeze, so the backup is verified against the committed manifest. The window check trusts the local clock. Apple's 16 cells are non-blind, because Apple figures are already in tracked frozen files. Counts must come from the frozen definition, not from memory: the plan said 10 requests until the owner checked it against the TOML (11, with Shell).

**Explain it yourself**
- Why is encryption without authentication not enough for an evidence seal?
- Why is `cryptography` a development dependency, and what would change if `src/fra` imported it?
- Walk through what happens if the 7th of the 11 requests fails, and why nothing is kept.
- Why does the manifest record the raw-body hash but not a hash of the extraction?
- Which three checks must pass before `unseal` writes anything, and what does each one prove?

### 31. Scoring the pilot from frozen rules (S3 WS4a)

**What it is.** `evals/pilot/s3/score.py` turns the owner's ground truth and the sealed FRA extraction into the pilot's classes and measures. Its job is to apply rules decided before any data existed, not to make new ones: it reads the 12 valid (N, D) pairs, the measure definitions and Shell's checks from the frozen TOML (checked by hash), so a change to the rules would show as a refused definition, not as a silent code edit.

**Pure core, thin shell.** `classify`, `measures`, `negative_control` and `score` take plain data and touch no file, key or network, which is why 82 unit tests can cover every case cheaply. The command line around them does the dangerous parts in a fixed order: definition hash, freeze gate, input validation, run verification, decryption in memory, output to a new folder. Nothing is decrypted until the gate has passed.

**Why exact decimals.** The tolerance is inclusive: `|FRA − GT| ≤ p/2`. With binary floats, a value exactly on the boundary can land on either side of it. `Decimal` makes the boundary exact, so a test can pin it (1 234.5 m matches a printed "1,234" in millions; 1 234 500 001 does not).

**Three-valued logic for SOURCE_CONFLICT.** Each condition is true, false or "cannot be established". The distinction matters: "not checked" must never become `sc_unverifiable`, and a condition that fails must never be reported as unknown. The class follows mechanically: all true → SOURCE_CONFLICT (excluded, in the X1 bounds), any false → a confirmed WRONG_VALUE, otherwise WRONG_VALUE with `sc_unverifiable` (an error, listed separately).

**Blinding reaches the inputs, not only the outputs.** FY0's number decides which FRA value is "under the right label". If it could be written after seeing FRA's values, it could quietly move a cell from wrong to right. So `fy0.csv` must be in the freeze commit, byte for byte, like the ground truth. Judgments (D_EQUIVALENT) and adjudications are the deliberate non-blind steps; they are separate files, listed and counted in the results.

**Limits.** Ten readings of points the frozen files leave open (S-1 to S-10 in `docs/pilot/S3-SCORING.md`) are encoded and tested but are interpretations; the owner accepts them at review. The scorer trusts FRA's own fiscal-year labels, as the rules require. An empty unit header, a non-USD currency or two multiplier words are input errors. A header without a recognised multiplier word (thousand, million, billion), including an abbreviation such as "$M", is read as multiplier 1 without an error, so abbreviated headers are annotated with their word form when recording (decision Q2) and `check` should still be run before the freeze. *(Corrected 2026-12-10; the earlier text said any unreadable header is an input error.)*

**Explain it yourself**
- Why is the summary class looked up from the TOML rather than written as `if` statements?
- Which inputs does the freeze gate cover, and why is `fy0.csv` among them but `judgments.csv` not?
- Give an N_MISMATCH + D_FIT cell for each SOURCE_CONFLICT outcome: SOURCE_CONFLICT, a confirmed WRONG_VALUE and `sc_unverifiable`.
- Why does a COINCIDENTAL_MATCH count as correct numerically but as an error strictly?
- What would go wrong if the tolerance were computed with floats?

### 32. Running the live collection once (S3 D7a)

**What happened.** On 2026-11-25 the collector made its one authorised live run (`d7a-20261125T130252Z`): 11 companyfacts requests, each HTTP 200 on its first attempt, 13 sealed files, verified on the run folder and on its backup. The run took twelve seconds. Most of the work was deciding beforehand what would count as ready, so that nothing had to be decided while the run was under way.

**A clock check that could not pass as written.** Runbook §3 item 4 asks for a synchronised clock, because the as-of window check trusts the local clock. On the day, Windows Time reported no synchronisation (Leap Indicator 3, source Local CMOS Clock), so the condition as written could not be met. Instead of waiving it, the owner approved a one-run exception that measures the property the condition stands for. Immediately before the run, five offsets against an NTP server (`w32tm /stripchart`) were taken, and the run could go ahead only if every sample was within 1 second. All five were about −0.04 s. The run began at about 13:02 UTC, roughly 8 hours after the lower as-of bound (05:00 UTC on 2026-11-25) and 16 hours before the upper one (05:00 UTC on 2026-11-26), so an error of 1 second could not have moved the run outside the as-of day. The lesson: when a status check cannot be satisfied, measure what it protects, fix the threshold before looking at the result, and limit the exception to the run it was made for. The runbook requirement itself is unchanged.

**"Retries" and "attempts" are different numbers.** An owner statement said "at most 3 attempts per URL". The code (`send_with_retries`, `MAX_RETRIES = 3`) counts failures, and a request fails only when `attempt > max_retries`. That is one first attempt plus three retries: four attempts per URL and at most 44 for the 11 URLs. The two numbers contradicted each other. The owner ruled that WS2 decision F controls, recorded the earlier wording as an ambiguity, and changed no code. The lesson: count from the loop, not from the word, and record which source controls when two approved texts disagree.

**A line-ending trap at the freeze (found in the readiness review after the run).** The freeze gate compares bytes. `score` refuses unless `fy0.csv` at the freeze commit is byte-identical to the working copy, and unless the ground-truth file at that commit and in the working copy has the recorded SHA-256. This repository stores text with LF (`.gitattributes`: `* text=auto eol=lf`), and git here runs with `core.autocrlf=true`. A CSV saved with CRLF line endings is committed as LF but stays CRLF on disk, so the committed bytes and the working copy differ and the gate refuses. The owner chose a procedural rule (the ground-truth CSVs are written UTF-8 with LF, checked by counting CR bytes before the freeze) over changing `.gitattributes` or the scorer. The lesson: a byte-for-byte check is only as good as your knowledge of what git stores compared with what is on disk.

**Limits.** The clock was trusted to within the measured offset, not proven synchronised. Both disks holding the key and run backups are inside the same laptop, so the arrangement survives a disk failure, not the loss of the laptop; the offline copy is still pending. The exception is not a precedent: a later live run needs its own decision.

**Explain it yourself**
- Why is measuring the offset against an NTP server a fair substitute for "the clock is synchronised" in this run, and what would make it unfair?
- How many HTTP attempts could the run have made at most, and which line of `send_with_retries` decides it?
- Walk through why a CRLF `fy0.csv` makes `score` refuse even though `git diff` may show nothing.
- What does the run-folder backup protect against, and what does it not?
