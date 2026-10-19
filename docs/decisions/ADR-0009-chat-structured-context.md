# ADR-0009 — `fra chat`: follow-up questions through structured context, not replayed history

- Status: accepted (design, 2026-10-19). Implemented in steps: Step 1 (context types and composition), branch `phase2.5/step1-chat-context`; Step 2 (`fra chat`, session and limits), branch `phase2.5/step2-chat-cli`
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

| # | In `AWAITING` | Decided by | Next |
|---|---|---|---|
| T1 | `/cancel` | command | `IDLE`; pending parked, original printed |
| T2 | `/reset` | command | `IDLE`, empty; pending and parked cleared |
| T3 | Resolved: data for at least one candidate (if there were no candidates: any company with data) | company ids | `IDLE`, context from this turn |
| T4 | Another clarification whose candidates overlap | company ids | stay, attempts + 1, original kept |
| T5 | Not enough: no candidate in the data | company ids | stay, attempts + 1; no report is written |
| T6 | Clearly unrelated new question | **conservative rule below** | the report is shown; `IDLE`; pending parked |
| T6b | A new clarification with disjoint candidates | company ids | old pending parked; new one pending |
| T7 | Outage, `BudgetExceeded`, `LLMOutputError`, Ctrl-C | the turn raised | no change; attempts unchanged |
| T8 | Attempts reach 3 | counter | parked; `IDLE`; "answer with a ticker, or /resume" |

`/resume` restores the parked request. A newer parked request replaces the older, with a notice.

**Owner adjustment (conservative handling).** Data for a non-candidate company alone does **not** make an input an unrelated question. T6 applies only when both hold: the turn has data and none of it is a candidate's, **and** the input itself is an independent research request by a lightweight deterministic test: it names at least one metric or indicator from the closed vocabulary or a fixed en/pt synonym list, and it is not a short reply (a minimum word count). Otherwise the turn is T5: no report is written, the pending clarification is kept and the user is asked again. No LLM classifier and no general language parsing. "The one that isn't J&J" therefore stays pending even if the model picks a non-candidate. Remaining ambiguity: a long, metric-bearing answer that is really a reply can still be read as a new question; the original is then parked and printed, never lost.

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

## Non-goals

Persistence across processes; several sessions; replaying history; LLM rewriting or summarising of questions; carrying company ids across runs; chat in workflow mode; a multi-turn evaluation campaign or new evaluator; streaming; UI; automatic routing; any change to `fra ask`; Phase 3.

## Consequences

- One new module (`fra/agent/chat.py`) and a CLI command; no change to the loop, tools, state, writer, validator, renderer or prompts.
- Follow-ups cost about one agent run each (the company is resolved again).
- The chat is the first place where the model's use of context matters; it is measured, not assumed.
