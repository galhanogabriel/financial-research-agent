# ADR-0004 — A fixed workflow in Phase 1; the agent loop in Phase 2

- Status: accepted
- Date: 2026-09-27

## Context

"Agent" means the model decides which steps to take (by calling tools in a loop). "Workflow" means code decides the steps and the model is called at fixed points. Agents are more flexible but less predictable and harder to debug.

## Decision

Phase 1 is a three-step workflow:

1. **Plan** — the LLM turns the question into a `ResearchPlan` (structured output, closed vocabularies).
2. **Execute** — Python resolves companies, fetches data and computes formulas.
3. **Write** — the LLM writes the narrative from the computed data (structured output), then Python validates and renders.

Phase 2 replaces step 2 with a tool-calling loop and compares both on the same eval cases.

## Also decided here: the division of labour in the report

- **Code renders** the data tables, the source list, the data-limitations section and the disclaimer.
- **The LLM writes** only the summary and the findings, citing source IDs.
- **The validator** checks every number in the LLM's text against computed values, and every cited ID against the run's sources. One corrective retry is allowed; remaining problems are shown in the report as warnings, never hidden.

## Alternatives considered

- **Agent from day one** — slightly faster to "agentic", but no baseline to compare against and less visibility while learning.
- **The LLM writing the whole report, tables included** — simpler prompt, but many more places for numeric errors and much harder validation.

## Consequences

- Phase 1 can't handle questions outside the plan schema (for example, arbitrary multi-hop research). That is intended; Phase 2 addresses flexibility.
