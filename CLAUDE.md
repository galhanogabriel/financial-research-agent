# CLAUDE.md — standing instructions for Claude Code

Read this file, `docs/ARCHITECTURE.md` and `docs/PROGRESS.md` at the start of every session, then summarise the current state and propose a plan before changing anything.

## Project

An AI Financial Research Agent: it answers research questions about public companies with numbers that trace to official filings. It is a portfolio project **and a learning project**.

- **Current: Milestone V (Validation and Portfolio Readiness), in progress; not Phase 3, no new features.** S0 README and public-readiness review, S1 minimal offline CI and S2 example reports, offline demo and evidence work are **done**, each merged into `master` by fast-forward. **In progress: S3 financial-correctness pilot.** Planning decisions are recorded (`docs/PROGRESS.md`, "S3 planning decisions"). **WS1 (pilot definition) is done:** merged into `master` by fast-forward at `67751ae` (2026-11-20); `docs/pilot/S3-PILOT-DEFINITION.md`, the frozen `evals/pilot/s3/definition-v1.toml` and `ground_truth_template.csv` (SHA-256 pinned in `tests/unit/test_s3_pilot_definition.py`); CI green on the branch and on `master` (901 passed). No ground truth has been recorded and nothing has been scored. **WS2 (sealed collection tool and offline tests) is done:** merged into `master` by fast-forward at `4fa7008` (2026-11-23), with the `cryptography` dev dependency (ADR-0010); runbook `docs/pilot/S3-COLLECTION.md`; CI green on the branch and on `master` (987 passed). **D7a (live SEC collection) is done:** 2026-11-25, run `d7a-20261125T130252Z`; 11/11 SEC responses HTTP 200 on the first attempt; 13 sealed files verified; the complete run-folder backup verified; docs `d990add` and evidence `cf1adfe` committed locally on `milestone-v/s3-d7a-evidence`, not pushed or merged; the external offline backup is still pending (`docs/PROGRESS.md`, "S3 D7a"). **Scope reduced (owner-approved 2026-11-23):** 9 companies, 144 headline cells plus Shell's negative control; no small cap and no Apple ground truth; frozen scoring definitions unchanged (`docs/PROGRESS.md`, "S3 scope reduction"). **No further S3 workstream has started or is authorised:** WS4 needs two separate authorisations (WS4a, Tier 2: offline scoring script; WS4b, Tier 3: ground-truth freeze, unsealing, scoring, recheck and results); D7b is not approved. **D12 (the owner's manual SEC browsing) is active** from `2026-11-30T10:08:10-03:00` until its expiry at `2027-01-14T10:08:10-03:00` (`America/Sao_Paulo`; exactly 45 × 24 hours); browsing stops at the expiry. Only the owner may browse, manually, in the owner's own browser, and only the nine pilot companies and the page categories and purposes recorded in `docs/PROGRESS.md` ("S3 D12 activation" and "S3 D12 activation preparation"). **Claude must not** browse, automate browser interaction, make HTTP requests, download filings, or collect data or evidence. The blind protocol remains in force: no `fra ask` or `fra chat` for pilot companies, no inspection of FRA figures, no opening of new pilot runs, and no access to the D7a sealed evidence. D12 activation does not authorise the ground-truth freeze, unsealing, scoring, WS4b, WS5, push, merge, fast-forward, tags or any other separately gated work. Then S4 attribution investigation (no validator change) · S5 results write-up. Zero additional spending. **The repository is private;** publication, history rewriting and release archives need a separate owner decision (`docs/reviews/PUBLIC-READINESS-2026-10.md`). The current state, open findings and the next step are in the newest entry of `docs/PROGRESS.md`.
- **Done:** Phase 1 (active baseline `docs/baselines/PHASE-1-BASELINE-V2.md`, evaluator 2; `docs/baselines/PHASE-1-BASELINE.md` (v1) is the historical pre-fix baseline). Phase 2, tool-calling agent (`docs/design/PHASE-2.md`, whose §10 Amendments take precedence over older sections; ADR-0008: `fra ask` runs the Phase 1 workflow by default, `--mode agent` runs the agent). Phase 2.5, `fra chat` (ADR-0009; agent only; `fra ask` unchanged; tag `phase2.5-complete`). Step-by-step history, SHAs and known limitations: `docs/PROGRESS.md` and git history. **Phase 3 has not started**; it needs a separate planning decision by the owner.
- Roadmap: Phase 2 tool-calling agent (done) · Phase 2.5 `fra chat` (done) · Phase 3 more data sources (FRED, IFRS/20-F, CVM path) · Phase 4 RAG for filing text · Phase 5 evals and reliability · Phase 6 UI · Phase 7 portfolio polish.

## Approvals (owner-approved three-tier process; full table in `docs/PROGRESS.md`, Milestone V entry)

- **Tier 1, low** (documentation, presentation, examples index, learning notes): one approval covers plan, diff, commit, push and fast-forward. **Tier 2, medium** (CI configuration, new scripts or tests that do not change runtime behaviour, published artifacts): approve a short plan; one review of the result (offline suite and CI green) also authorises commit, push and merge. **Tier 3, high** (runtime behaviour, data mapping, validator or evaluator, prompts, frozen artifacts and baselines, security remediation, publication, any live call): design and alternatives first, explicit approval, regression gate, an ADR where a hard rule is involved, a learning note. Always: one branch per stage; fast-forward merges only; escalate whenever a change exceeds its tier.
- An approval covers only the step it names and what its tier bundles with it. It does not carry over to a later step or workstream, and never by itself authorises a further commit, push, merge, tag, live call or spending. A tier's bundle applies only while the actual changes stay within that tier: if implementation or review reveals a higher-tier change, stop and ask for separate approval before proceeding with that part.
- An approval is established by the current conversation or by an authoritative repository record (for example, an owner decision recorded in `docs/PROGRESS.md` or an ADR) whose scope and validity are explicit; a documented, still-valid approval needs no reconfirmation. If neither establishes it (for example, after compaction it appears only in a summary), ask the owner before acting.

## Frozen evidence (change only with the owner's Tier 3 approval)

- Tags `phase1-baseline-v1`, `phase1-baseline-v2` and `phase2.5-complete`.
- The Phase 1 baselines: `docs/baselines/PHASE-1-BASELINE.md` (v1, historical, kept unchanged) with `evals/results/20260930-1453-f6fad0a-gemini-3.1-flash-lite.json` and `evals/results/20261001-1547-f6fad0a-gemini-3.1-flash-lite.json`; `docs/baselines/PHASE-1-BASELINE-V2.md` (active) with `evals/results/20261006-1117-d08766d-gemini-3.1-flash-lite.json`.
- Golden runs in `tests/fixtures/golden/` are hand-checked real runs: never re-record one to make a failing test pass.
- Workflow page and trace snapshots in `tests/fixtures/render/` and `tests/fixtures/trace/`, pinned by `tests/regression/test_render_snapshots.py`: never regenerate a snapshot to make the test pass.
- `evals/chat_cases.toml` (its sha256 is recorded in every chat result) and the recorded chat results in `evals/results/`: never edit them to make an evaluation pass. `evals/chat_report.py` rewrites the `.report.md` next to the result file it is given, so run it on a recorded result only when the owner has authorised regenerating that report; if it was run without that authorisation, restore the report with `git checkout -- <file>.report.md`.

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
- **No new dependency without an ADR.** Current runtime deps: `httpx`, `pydantic`, `python-dotenv`. Dev: `pytest`, `cryptography` (S3 sealing only, ADR-0010).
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
