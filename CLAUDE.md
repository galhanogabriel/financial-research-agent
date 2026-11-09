# CLAUDE.md — standing instructions for Claude Code

Read this file, `docs/ARCHITECTURE.md` and `docs/PROGRESS.md` at the start of every session, then summarise the current state and propose a plan before changing anything.

## Project

An AI Financial Research Agent: it answers research questions about public companies with numbers that trace to official filings. It is a portfolio project **and a learning project**.

- Current phase: **Phase 1 complete. Active baseline: `docs/baselines/PHASE-1-BASELINE-V2.md` (evaluator 2, 23/24, the one failure a provider outage); Phase 2 is compared against it. `docs/baselines/PHASE-1-BASELINE.md` (v1) is the historical pre-fix baseline, kept unchanged. Phase 2 (tool-calling agent) approved per `docs/design/PHASE-2.md` (its §10 Amendments takes precedence over older sections); steps 1–7 of 7 done (step 6: evaluator 3, campaigns, report; live campaign 2026-10-16, acceptance gate PASS, PHASE-2 §10.10; step 7: ADR-0008, the workflow stays the default, §10.11) (tool-calling types and adapter; tool registry and three data tools; `ResearchState` and its adapter to the Phase 1 contract; the agent loop, `fra.agent.loop`, PHASE-2 §10.8; `--mode`, trace and rendering of agent outcomes, §10.9). Phase 2 merged into `master` (`1ad8908`, 2026-10-18). `fra ask` runs the Phase 1 workflow by default (ADR-0008); `--mode agent` runs the agent. Workflow pages are pinned by `tests/regression/test_render_snapshots.py`: never regenerate a snapshot without the owner's approval.**
- **Phase 2.5 (`fra chat`, multi-turn follow-ups and clarifications; ADR-0009 is the design record):** Steps 1–4b done (context and composition; `fra chat` and session limits; clarification state machine; offline evaluation; live evaluation, closed at `42077d4`). Step 5 (documentation) done; offline regression gate G0–G8 passed; **merged into `master` by fast-forward (`157dc8a`, 2026-10-22), tag `phase2.5-complete`**. `fra chat` uses the agent only; `fra ask` is unchanged. Known limitations (provider outages, small sample, transitions covered only offline) are in `docs/PROGRESS.md`. **Phase 3 has not started**; it needs a separate planning decision by the owner.
- **Milestone V (Validation and Portfolio Readiness), in progress; not Phase 3, no new features.** Stages: S0 README and public-readiness review (done) · S1 minimal offline CI · S2 example reports and offline demo · S3 financial-correctness pilot (company list and method approved before any data collection) · S4 attribution investigation (no validator change) · S5 results write-up. Work follows the owner-approved three-tier review process recorded in `docs/PROGRESS.md` (Milestone V entry); escalate whenever a change exceeds its tier. Zero additional spending. **The repository is private;** publication, history rewriting and release archives need a separate owner decision (`docs/reviews/PUBLIC-READINESS-2026-10.md`).
- Golden runs in `tests/fixtures/golden/` are hand-checked real runs: never re-record one to make a failing test pass without the owner's approval.
- `evals/chat_cases.toml` (its sha256 is recorded in every chat result) and recorded chat results in `evals/results/` are frozen: never edit them to make an evaluation pass without the owner's approval. `evals/chat_report.py` rewrites the `.report.md` next to the result file it is given, so run it on a recorded result only when the owner has authorised regenerating that report; if it was run without that authorisation, restore the report with `git checkout -- <file>.report.md`.
- Roadmap: Phase 2 tool-calling agent (done) · Phase 2.5 `fra chat` (done) · Phase 3 more data sources (FRED, IFRS/20-F, CVM path) · Phase 4 RAG for filing text · Phase 5 evals and reliability · Phase 6 UI · Phase 7 portfolio polish.

## Learning-first requirement (explicit project requirement — not optional)

The owner must be able to explain every important decision in this repository. Therefore:

1. **Before** implementing a significant component, explain the concept and the proposed design, including the main alternative and why it was not chosen.
2. **After** implementing it, explain what was built, how it works, how to verify it, and what the owner should be able to explain about it.
3. Separate clearly "what I am doing" from "why".
4. Point out trade-offs, limitations and failure modes.
5. Record lasting lessons in `docs/LEARNING_NOTES.md` and decisions in `docs/decisions/ADR-*.md`.
6. Do not explain trivial syntax; do not add documentation for its own sake.

## Hard rules (change only through a new ADR)

- **The LLM never does arithmetic and never supplies figures.** Numbers come from data providers and the formula registry; the validator checks every number in LLM prose.
- **Tables, source lists and the disclaimer are rendered by code**, never written by the LLM.
- **No frameworks:** no LangChain, LangGraph, LlamaIndex, vector databases, MCP servers or multi-agent designs unless an ADR shows a concrete problem they solve that simpler code can't.
- **No new dependency without an ADR.** Current runtime deps: `httpx`, `pydantic`, `python-dotenv`. Dev: `pytest`.
- **The rest of the app never imports a provider SDK** or knows a provider's JSON format; it uses `fra.llm` types only.
- **Provider, base URL and exact model ID come from configuration**, never hard-coded. Switching model requires an eval comparison first.
- **Data providers implement `fra.data.provider.FinancialDataProvider`.** EDGAR is the only one in the MVP; CVM is planned as another implementation.
- **All HTTP goes through `fra.data.http.HttpClient`** (allowlist, rate limit, timeouts, retries, cache). No other module creates its own HTTP client, except the LLM adapter, which reuses its retry helper.
- **No `eval`/`exec` of model output.** Formulas are chosen by name from the registry.
- **Never send private or confidential data to a free-tier LLM API.**
- **No investment advice:** no buy/sell/hold, price targets or personalised recommendations.
- Keep tool schemas and structured-output schemas flat and simple (no `oneOf`, no recursion).

## Commands (Windows PowerShell or any shell)

```
uv sync                                  # install dependencies into .venv
uv run python -m pytest                  # offline tests (no network, no LLM)
uv run fra ask "question" [--lang pt] [--mode agent]   # run a research question (needs .env); default mode: workflow
uv run fra trace runs/<run-folder>       # print a readable timeline of a run
uv run fra cache clear                   # delete the HTTP cache
uv run python evals/run_evals.py [--mode workflow|agent|both] [--repeat 3] [--pause 10]   # live eval campaign (uses the LLM API; $0.20 eval budget)
uv run python evals/rescore.py evals/results/<file>.json   # re-score a recorded result file offline from ./runs
uv run python evals/report.py evals/results/<file>.json   # per-case breakdown; for campaign files also the acceptance criteria
uv run python evals/reliability_profile.py   # offline: retries, latency and estimated cost from ./runs traces; prints Markdown, writes nothing
uv run python evals/probe_tool_calling.py   # live check of the provider's tool calling (2 LLM calls, toy tool)
uv run python evals/probe_tool_schemas.py   # live check that the provider accepts the real tool schemas (1 LLM call)
uv run python evals/probe_reasoning_effort.py   # live check of how the provider treats reasoning_effort (2 LLM calls, toy tool)
uv run python evals/probe_reasoning_ab.py       # live A/B: the same request without and with reasoning_effort (2 LLM calls)
uv run python evals/probe_agent_loop.py         # live check of the agent loop: two questions and the classification call (about 5 LLM calls)
uv run fra chat [--lang pt] [--no-cache]        # multi-turn session, agent only (needs .env); /context /cancel /resume /reset /exit; ADR-0009
uv run python evals/run_chat_eval.py --dry-run  # check the chat cases and print the scope and estimated cost; no calls
uv run python evals/run_chat_eval.py [--pause 10]   # live chat evaluation (uses the LLM API; $0.15 guard): only with the owner's approval of scope and budget
uv run python evals/chat_report.py evals/results/<file>-chat.json   # offline: recompute every chat verdict from ./runs; prints the report and rewrites <file>.report.md
uv run fra golden record runs/<run> --name <id>   # freeze a hand-checked run as an offline regression test
```

## Code conventions

- Python 3.12, type hints everywhere, pydantic models for data crossing module boundaries.
- Errors are typed (`fra.errors`) and surfaced, never swallowed. Missing data is reported as missing, never estimated.
- Tests: `tests/unit` (pure logic), `tests/integration` (whole workflow with fakes). No test may touch the network.
- Small commits; update `docs/PROGRESS.md` at the end of every session.
