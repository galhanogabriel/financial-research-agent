# ADR-0009 — `fra chat`: follow-up questions through structured context, not replayed history

- Status: accepted (design, 2026-10-19). Implemented in steps: Step 1 (context types and composition), branch `phase2.5/step1-chat-context`; Step 2 (`fra chat`, session and limits), branch `phase2.5/step2-chat-cli`; Step 3 (clarification state machine), branch `phase2.5/step3-clarification`; Step 4a (offline evaluation infrastructure), branch `phase2.5/step4a-chat-eval`; Step 4b (live evaluation), branch `phase2.5/step4b-live-eval`; Step 5 (documentation), branch `phase2.5/step5-docs`. Merged into `master` by fast-forward at `157dc8a` (2026-10-22), tag `phase2.5-complete`
- Date: 2026-10-19
- Builds on: ADR-0008 (the agent and the default mode), PHASE-2 §9 decision 2 (option b, "Phase 2.5")

## Context

`fra ask` answers one question per process. A follow-up ("And its net margin?") or an answer to the agent's clarification ("the pharma one") has nothing to refer to. Phase 2.5 adds `fra chat`: several questions in one session, with follow-ups and clarification answers.

What the code does today, by inspection (`fra/llm/openai_compat.py`, `fra/agent/loop.py`):
- A tool call's provider data (Gemini's `thought_signature`) is kept in `ToolCall.provider_extra` and replayed **within** a run.
- Provider data attached to a **text** message is not kept (only `LLMResponse.raw`, never saved or replayed). The loop's message list is discarded when a run ends; the classification and writer calls never replay anything.
- Every request a run makes starts from `[system, question]`. No request carries a model turn from an earlier run.

So whether a final-message signature is needed across turns depends only on whether a chat replays earlier model turns. Under this design it does not, so nothing is stored. Whether Gemini would accept replayed past turns without their signatures is **not established** (documentation suggests only the current turn is validated; this was not tested and is not relied on).

## Decision 1 — Structured state; no replay of earlier assistant or tool messages

Each chat turn is an ordinary agent run whose question is **composed** by code: a labelled context block plus the user's input. The context comes from the previous completed turn's `ResearchData` and plan, never from model text.

| Alternative | Why not |
|---|---|
| A. Replay the full message history | The model has seen earlier tool results and may finish without fetching, while the report is built only from the current run's state (an empty page). Earlier report prose re-enters the context with figures. Needs every earlier signature; unverified. Input tokens grow every turn |
| C. Structured state plus the last N exchanges | A's risks for N turns, plus choosing what to cut. Not needed by any target follow-up |

**The context block** (fixed code text):
- holds companies researched in the previous turn that are present in its data (name and ticker, never a CIK), the metrics and indicators that turn showed, and its fiscal years;
- holds **no figure other than fiscal years** and **no earlier question text**: the previous question is not carried verbatim, so nothing user- or model-written from an earlier turn can be mistaken for a fact or an instruction;
- is labelled as supplied by the tool, not by the user, and separated from the current question;
- tells the model: use it only if the current question refers to it; a company named in the current question takes precedence; keep the earlier companies only if the question asks to compare with or relate to them.

Company ids are still only accepted after `resolve_company` shows them in the current run (PHASE-2 §10.8), so a carried company reaches the data only if the model resolves it again.
**When the context changes (owner safeguard, Step 2).** Only a turn that ended with `finish_research` and a report that passed validation replaces the context. A turn that ended with `finish_research` and no company data clears it. Everything else leaves it unchanged: a clarification, an early ending (`text`, `stalled`, `max_calls`), a report with validation warnings, and any failed or interrupted turn. Partial research therefore never becomes context.

## Decision 2 — Agent only; `fra ask` unchanged

`fra chat` runs the agent: only the agent can end with a clarification. `fra ask` keeps the workflow as its default (ADR-0008 unchanged).

## Decision 3 — Original and composed questions are kept apart

| Text | Used by |
|---|---|
| `original`: what the user typed this turn | trace and `context.json` |
| `display_question`: `original`, or on a clarification-answer turn the original research question | writer, page, `report.json` |
| `composed`: context block + input | the loop and the classification call only |

The chat calls `research(composed)` and `report(display_question, …)` directly; `run()`, the writer, validator and renderer are unchanged. **Limitation:** the saved page does not show the carried context; the CLI prints it and the run folder records it. A page line for agent pages is deferred.

## Decision 4 — Pending clarification: a small deterministic state machine

States: `IDLE` (with or without context) and `AWAITING` (a pending clarification). One **parked** slot holds an unresolved request set aside by the user or by the attempt cap. A pending clarification keeps the **original research question** unchanged; `asked`, the candidates and an attempt counter are updated. It also stores the context in force when the question was asked, and an answer is composed with that context, not a newer one, so "compare it with Johnson" keeps its referent.

Entering `AWAITING`: a turn in `IDLE` that ends with `ask_clarification` creates the pending request: the user's own words as the original question, the agent's question, the candidates from that turn's ambiguous resolutions (by id), the context offered to that turn, and 0 attempts. The context itself is unchanged.

A reply is composed with the pending request (`compose(reply, pending=…)`); the page and `report.json` show the original question, the trace records the reply. The transition is decided from company ids, resolution records and the reply text, between `research()` and `report()`:

| # | In `AWAITING` | Decided by | Next |
|---|---|---|---|
| T1 | `/cancel` | command | `IDLE`; pending parked, original printed |
| T2 | `/reset` | command | `IDLE`, empty; context, pending and parked cleared; limits unchanged |
| T3 | **Resolved and completed**: a candidate's data (if there were no candidates: any company's data), the research ended with `finish_research` **and** the report passed validation | company ids, ending, validation | `IDLE`; pending cleared; context replaced (Decision 1 rule) |
| T3i | **Identified, not completed**: a candidate's data, but an early ending (`text`, `stalled`, `max_calls`) or a report with validation warnings | same | the partial page is shown; stay, attempts + 1, original kept; context unchanged; the user may reply again to retry, or `/cancel` |
| T4 | Another clarification, candidates overlapping (or either list empty) | company ids | clarification page; stay, attempts + 1, `asked` and candidates updated, original kept |
| T5 | Anything else: no data, or a non-candidate's data from a reply that is not an independent request | company ids, reply | **no writer, no page**; a terminal `run_end` event with `"ended": "clarification_needed"`; stay, attempts + 1; the user is asked again with the candidates |
| T6 | Independent request: rule below | data, resolutions, reply | the report, with the reply as its question; `IDLE`; pending parked; context by the Decision 1 rule |
| T6b | A new clarification with candidates disjoint from the old | company ids | clarification page; old pending parked; the new one pending (original = the reply) |
| T7 | Outage, `BudgetExceeded`, `LLMOutputError`, Ctrl-C | the turn raised | no change at all; attempts unchanged; cost counted once |
| T8 | Attempts reach 3 after T3i, T4 or T5 | counter | parked; `IDLE`; "/resume tries again" |

`/resume` (refused while a request is pending) makes the parked request pending again with 0 attempts. A newer parked request replaces the older, with a notice. Pending and parked questions are printed when the session ends; nothing is saved between processes. A T5 turn's folder has the trace, `plan.json`, `data.json` and `context.json` but no report; `run_end` with `ended` tells it apart from a failed or interrupted run, which has no `run_end`.

**Owner adjustment (conservative handling; independent requests).** Data for a non-candidate company alone does **not** make a reply a new question, and no word count is used: "Pfizer revenue?" is a legitimate request. T6 requires all three, with no extra model call or lookup:
1. the turn returned data, and only for companies that are not candidates (an actual research outcome);
2. each of those companies is named in the reply: the query that found it in this turn's resolutions, or its ticker, appears in the reply as whole words;
3. the reply names a financial metric or indicator: a label or name from the closed metric and indicator vocabularies (en, pt) or a short fixed synonym list.

"JNJ", "the pharma one" and "the one that isn't J&J" name no financial term, so they never reach T6; a reply whose company the model chose without the user naming it ("revenue of the other one") does not either. The reply template still tells the model to research the original question, so a new question typed while a request is pending usually comes back as T4; `/cancel` is the explicit path. Remaining ambiguity: a reply that names a company and a metric and gets the model to research a non-candidate is read as a new question; the original is parked and printed, never lost.

**Owner adjustment (resolution versus completion).** A candidate in the data proves the company was identified, not that the original request was answered. Only T3 clears the pending request and updates the context; T3i keeps both, with no automatic retry.

## Decision 5 — Explicit company precedence

**Owner adjustment.** A company the current question explicitly requests takes precedence over carried context; carried companies must not be included only because they were in the previous turn; explicit comparisons stay supported.

What code enforces: what is offered (Decision 1), the one-turn window, re-resolution in the current run. What code makes visible: after each turn, `context_used` (carried companies present in the data) and `new_companies`; a turn with both and no comparison wording (a fixed en/pt word list) is flagged in the CLI and the trace for review. What code does **not** do: decide from the wording which companies the user meant, or remove companies from the data after the fact. Doing so deterministically would need entity extraction, which is out of scope. Precedence therefore rests on the context-block instruction, is flagged when it may have failed, and is measured in the live probe (pronoun, same company, new company, comparison, unrelated).

## Decision 6 — Session limits

- **Turns:** at most 20. Every input that starts a run counts, whether it completes, fails or is interrupted; commands do not.
- **Session budget:** $0.10 of **estimated** cost (list prices, `fra/llm/pricing.py`), including failed and interrupted turns. Read from each turn's `RunTrace.cost_usd` however the turn ended. `/reset` does not restore it.
- **Per-turn limit:** `min(MAX_COST_PER_RUN_USD, session budget − session spent)`, passed to the run as `max_cost_usd`. The existing check before every model call is unchanged, so runtime limits are never weakened.
- **Minimum to start:** a turn is refused when less than $0.005 of the session budget remains.
- **What the limit is not:** a billing ceiling. It is a limit on estimated cost, enforced before each model call, so the session can end above it by the cost of one call; the cost of a call interrupted in flight is unknown and not counted; the provider's actual bill may differ. CLI messages say "estimated cost" and "session budget", never "charged" or "maximum bill".
- An unknown model price makes the limits unenforceable: `fra chat` refuses to start.
- `BudgetExceeded`'s message names `MAX_COST_PER_RUN_USD` even when the session remainder was the smaller limit; the chat explains which applied. `workflow.py` is unchanged.

## Decision 7 — Validation

- **Offline (must pass):** composition and context rules; every state transition including "the one that isn't J&J"; no request carrying an earlier turn's assistant or tool message; the split between composed and display question; errors and limits; all existing tests, golden runs, snapshots and fixtures unchanged; `agent.md` unchanged.
- **Live (once, after offline work, scope and budget re-approved before running):** six scenarios (pronoun follow-up, same company, new explicit company, comparison, unrelated question, ambiguity → clarification → continuation), 3 conversations each and 5 for the clarification scenario; checks by code; about $0.10 estimated. A **$0.15 guard** (`CostGuard`) applies to this probe only, never to normal chat sessions. Every conversation must pass; it is evidence of behaviour, not a reliability estimate.

**Clarification (Step 5): what "every conversation must pass" meant as applied.** This restates the rule fixed in code at `ae0a9de` (`fra.chat_eval._conversation_verdict` and `acceptance`), committed before the live run; it changes neither the criteria nor any verdict.
- **Functional acceptance** applies to evaluable conversations: every one of them must pass every turn on plumbing, grounding and behaviour.
- A conversation with a turn whose category is an **environment** failure (model API outage after retries, SEC outage, a configuration, authentication or rejected-request error, an evaluation stop, a session-limit refusal) is **excluded** from the functional verdict and reported separately, as an operational completion failure. In Step 4b all five exclusions were model-API outages (HTTP 503).
- **Not excluded:** `data_unavailable` (an expected company's source data missing) is reported apart from interpretation failures but still fails the conversation, as do plumbing, grounding and interpretation failures, a turn over the per-turn evaluation limit (`runaway`) and any other error (`system_failure`).
- The functional result (18/18) and the operational completion rate (18/23) are therefore always stated side by side, never merged.

**Step 4a as built (offline infrastructure; owner-approved plan D4-1 to D4-5 with three adjustments).**
- **Cases** (`evals/chat_cases.toml`, its sha256 recorded in every result): 20 core conversations (S1–S5 × 3, S6 × 5) and 3 focused ones (F1 conservative reply, F2 short request while pending, F3 a new company without comparison wording), 46 turns. Every turn, first turns included, states its expected companies (by CIK), metrics or indicators, ending, transition, state and page; a turn may list several acceptable outcomes (focused cases only). F3 expects Microsoft alone: researching Apple and Microsoft is a behaviour failure even though the precedence flag is then raised (owner adjustment 1). Every turn has a tested passing and a tested failing outcome (`tests/unit/test_chat_eval_cases.py`).
- **Four axes per turn** (`fra/chat_eval.py`), never merged:
  - *plumbing*: the composed text equals `compose()` of the recorded state; the first loop call received exactly `[system, composed]`; every assistant or tool message in a request answers a response received earlier in the same turn; the page question, transition, context update and precedence flag follow the rules (re-derived independently of `run_turn`; `classify_answer` is reused and unit-tested on its own); the trace starts with `run_start` and ends with `chat_turn`, with one `run_end`; the three cost ledgers agree;
  - *grounding*: the final report passed the unchanged validator;
  - *behaviour*: the expectations above, independent of validation;
  - *environment*: model API outage, SEC outage (by URL), configuration error, evaluation stop, session limit. Missing source data (`no_financial_data` for an expected company) is reported as `data_unavailable`, not as the model's misunderstanding.
- **Cost:** one evaluation ledger (`CostGuard`, reused unchanged from `fra.campaign`) for the health check and every turn; the session ledger inside each conversation; the trace. Each response is counted once in each, and the record checks that they agree. Each turn is built with `session.turn_limit(MAX_COST_PER_RUN_USD)`, as `fra chat` does. Recorded figures are provider-reported usage at list prices; a call interrupted in flight returns no usage and is in none of them.
- **Stops:** the evaluation budget, a turn over $0.01, 3 outages in a row, quota, authentication or configuration, the same `InvalidRequest` twice, any plumbing failure, any grounding failure, a session-limit refusal. Focused cases are skipped if the core part spent more than $0.13.
- **Records:** one JSON file rewritten atomically after every turn (`fra.campaign._write`); an interrupted or budget-stopped evaluation leaves a complete, reportable file. `evals/chat_report.py` recomputes every verdict offline from the run folders and reports differences; `--supplement` writes a new flagged file.

**Step 4b result (live, 2026-10-20, `ae0a9de`).** `evals/results/20261020-1613-ae0a9de-gemini-3.1-flash-lite-chat.json` (+ `.report.md`). Every conversation that completed passed: core 15/15, focused 3/3; 40/40 completed turns passed plumbing, grounding and behaviour; 0 differences on offline recomputation. Five conversations were excluded by model-API outages (HTTP 503 after retries), so the operational completion rate was 18/23. Estimated $0.0993 of the $0.15 budget. A small sample (2–3 completed runs per core scenario, 1 per focused case): evidence of behaviour, not a reliability estimate.

## Non-goals

Persistence across processes; several sessions; replaying history; LLM rewriting or summarising of questions; carrying company ids across runs; chat in workflow mode; a multi-turn evaluation campaign or new evaluator; streaming; UI; automatic routing; any change to `fra ask`; Phase 3.

## Consequences

- One new module (`fra/agent/chat.py`) and a CLI command; no change to the loop, tools, state, writer, validator, renderer or prompts.
- Follow-ups cost about one agent run each (the company is resolved again).
- The chat is the first place where the model's use of context matters; it is measured, not assumed.
