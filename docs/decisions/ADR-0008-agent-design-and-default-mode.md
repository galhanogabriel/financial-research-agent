# ADR-0008 — The Phase 2 agent: a limited extension of the workflow; the workflow stays the default

- Status: accepted
- Date: 2026-10-18
- Design and as-built detail: `docs/design/PHASE-2.md` (§10 Amendments). Evidence: `evals/results/20261016-1550-df1b49a-gemini-3.1-flash-lite-workflow-agent.report.md`

## Context

ADR-0004 chose a fixed workflow for Phase 1 (plan → execute → write → validate → render) and a tool-calling loop for Phase 2, compared on the same evals. The workflow writes its plan before it sees any data, so it cannot react to an ambiguous name or a missing metric, and it cannot ask the user anything.

Phase 1's guarantees had to survive: the LLM never supplies figures or does arithmetic; code renders tables, sources and the disclaimer; the validator checks every number and date in the prose; no frameworks (ADR-0003). Baseline v2 (23/23 excluding one outage, $0.0013 per completed run) is the reference.

## Decision 1 — A limited agentic extension, not a rewrite

The agent replaces **only the research step** (plan + execute). `AgentResearch` overrides `research()`; write, validate, render, save and the trace are the Phase 1 code, inherited unchanged.

- **One compatibility boundary.** The loop fills a code-owned `ResearchState`. `adapt()` turns it into the Phase 1 pair (`ResearchPlan`, `ResearchData`); writer, validator, renderer and evaluation read exactly what they read before. They contain no agent-specific logic, apart from two neutral hooks (`writes_report`, `loop_summary`) and the rendering of agent outcomes.
- **Deterministic work stays shared.** Year selection (`select_years`), per-company assembly (`assemble_company`), source numbering (`assign_sources`) and the formula registry are one implementation used by both modes. Indicators are recomputed at the end from the same series, never taken from tool-time results.

**Why.** The validated safety net stays in one place, the workflow stays measurable against baseline v2, and each refactor could be shown not to change Phase 1: frozen copies of the old code compared with the new, the three golden replays, the workflow page snapshots, and the evaluator 3 re-score of baseline v2 (23/23 identical).

**Alternatives not chosen.**

| Alternative | Why not |
|---|---|
| Full agent rewrite, the agent writing the report | Loses the structured `WrittenReport` that makes validation reliable; re-opens everything Phase 1 validated |
| Build a plan from the tool calls and run Phase 1 `execute` on it | Re-resolves companies from text (losing which company the agent used), asks the source again, cannot give companies different years |
| One coarse `research` tool | The planner under another name: no reaction to intermediate results |
| A framework or several agents | ADR-0003; the loop is short and linear, and no question in scope needs more than one agent |

## Decision 2 — The agent design as built

Each point is specified in the PHASE-2 section named.

- **Tools** (§10.6, §10.8): three data tools (`resolve_company`, `get_financials`, `calculate_indicators`) over existing code, with pydantic-validated arguments that can carry no financial figure; `company_id` only from a resolution shown to the model in an earlier turn. Two ending tools in the loop, not the registry: `finish_research` and `ask_clarification`.
- **State, not conversation** (§10.7): the report is built from a log of successful data calls plus a cache of provider series; messages are discarded. Limits of 3 companies and 10 visible years per company are enforced in the state.
- **Stopping** (§10.8): `finish_research` or `ask_clarification`; 8 loop calls; two consecutive turns without a successful call; the runtime budget before every model call. An outage of the model API or the SEC is raised and ends the run; a request mistake is returned to the model as an error result.
- **The advice judgement is never defaulted** (§10.8): it comes from an ending tool or, if the loop ended without one, from a separate classification call; if that fails, there is no report.
- **Provider data replayed unchanged** (§10.5): `ToolCall.provider_extra` carries Gemini's required thought signatures.
- **§10.3's open item is closed.** Every planner field was adapted without redesigning anything downstream. The one mismatch, `plan.metrics` listing only what the agent literally requested, is handled by agent-mode expectations (`[expect.agent]`) and an informational requested-versus-shown report; the scoring rule was not changed.

## Decision 3 — Default mode: the workflow

`fra ask` keeps running the workflow by default. The agent is available explicitly with `--mode agent`.

**The acceptance gate is necessary, not sufficient.** PHASE-2 §7 calls its rule a "decision rule for making the agent the default"; the owner's decision in §9 says the agent becomes the default "only if" the rule holds. This ADR settles the reading: passing the gate makes the agent *eligible*. The choice also weighs cost, latency, reliability, the limits of the evidence and what the agent has shown it can do better.

## Evidence

**Verified implementation (offline, reproducible).** 561 tests pass with no network. Golden replays, workflow page snapshots and historical trace snapshots are unchanged; evaluator 3 scores the workflow exactly as evaluator 2.

**Experimental findings (one live campaign, 2026-10-16, `gemini-3.1-flash-lite`, `reasoning_effort` unset).** 54 attempts; 8 gate cases × 3 repeats per mode, plus one case outside the gate.

| | Agent | Reference / workflow |
|---|---|---|
| Accuracy, gate cases | 24/24 | baseline v2 23/23 — PASS |
| Grounding failures | 0 | 0 — PASS |
| Mean cost per completed run | $0.0025 | limit $0.0039 (3 × $0.0013) — PASS, 1.95× |
| Per-case cost ratio | 1.45×–2.24×; `q5-unknown-ticker` 3.33× | |
| Same-session workflow | | 22/22, $0.0012; agent 2.05× |
| Mean model calls / median latency | 3.42 / 75.0 s | 1.73 / 52.7 s |
| Provider retries / outages | 40 / 0 | 7 / 2 |
| Provenance of shared values | 105 cells, 0 differences | |
| `ambiguous-johnson` (outside the gate) | 3/3 asked which company | 0/3 (reported Johnson & Johnson) |

**How far the evidence goes.**
- One campaign, 24 counted agent runs, one model; costs are list-price estimates; latency is dominated by provider load.
- **Outages:** the agent had none in this campaign; the workflow had two. The agent's higher exposure is an inference from making about twice the calls, supported by the measured retries (40 against 7), not an observed outage rate.
- **Ambiguity:** one case, three runs each, outside the gate. It shows the agent *can* ask instead of guess; it does not measure how often it does so across ambiguous names.

## Alternatives considered for the default

| Option | Why not chosen |
|---|---|
| Make the agent the default | Equal accuracy on the gate does not pay for about twice the cost and calls and higher latency on every question. Its one measured advantage rests on one case and is available with one flag. The default would also leave the path protected by the golden replays and snapshots |
| Agent only for some question types (automatic routing) | Nothing built or measured. A router is a new component with its own failure mode (sending a question down the wrong path), its own cost and its own evaluation |

## Known limitations and technical debt

- Pages: ending codes untranslated on Portuguese pages; singular "A company was identified (…)" when several are named; candidates can be repeated in the limitations of a clarification page.
- Duplicate detection is exact (reordered arguments run again; bounded by the call limit).
- The `json_schema` fallback fires on any HTTP 400 while a schema is requested (classification and writer calls).
- `interpretation` and `out_of_scope_parts` are model text shown without number checks (length limits only).
- Tool results show English display strings; one provider and model probed.
- The agent is not on the default path: a regression in it shows only when it is run, e.g. `run_evals.py --mode both`.

## Future possibilities (not approved)

- Automatic routing between the modes.
- A clarification check inside the workflow, the cheaper fix for ambiguous names (PHASE-2 §5).
- Phase 2.5, `fra chat` with memory across turns.

Each would need its own design, evidence and approval.

## Reasons to reconsider

Any of these is a reason to **review** this decision, never an automatic switch:
- a new benchmark campaign, or a change of model or provider, that moves the agent's accuracy, cost ratio or latency;
- more ambiguity cases, especially if added to the gate;
- new data sources (Phase 3, e.g. CVM) that make ambiguous names or missing metrics more frequent.

Changing the default needs evidence from the evals and the owner's explicit approval, recorded in a new ADR.

## Consequences

- Default output, golden replays and snapshots stay the Phase 1 workflow's.
- `--mode agent` is a supported mode with its own tests, eval expectations and acceptance record.
- The default-mode question is closed until one of the reasons above occurs.
