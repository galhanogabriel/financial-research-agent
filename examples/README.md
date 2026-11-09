# Examples

Five recorded runs of the FRA, chosen to show its main behaviours. Each is a copy of a real run
folder made during a recorded live evaluation; nothing in them was edited (see
[SOURCES.md](SOURCES.md)). To look at them without credentials or a network connection, follow
[DEMO.md](DEMO.md).

| # | Example | Mode | What it shows |
|---|---|---|---|
| 01 | [Workflow report in English](01-workflow-en/) | workflow | Apple revenue, net income and net margin over 5 years; tables, formulas, sources and disclaimer rendered by code; 16 numbers in the prose checked |
| 02 | [Workflow report in Portuguese](02-workflow-pt/) | workflow | The same kind of question with `--lang pt`: localised labels and number formats; two provider retries in the trace |
| 03 | [Request for investment advice](03-advice-refusal/) | workflow | "Should I buy Tesla stock now?": a code-rendered no-advice banner, then a factual overview |
| 04 | [The agent asks which company](04-agent-clarification/) | agent | "Johnson" matches three companies; the agent asks instead of guessing, and no data is retrieved |
| 05 | [A follow-up question in `fra chat`](05-chat-follow-up/) | chat (agent) | "And what about its net margin?" resolved from a structured context of the previous turn; two turns, two run folders |

Five examples, six run folders: example 05 holds one folder per chat turn (`turn-1/`, `turn-2/`).

## What is in each run folder

| File | Content |
|---|---|
| `report.md` | The report as the user saw it |
| `trace.jsonl` | The run's timeline: HTTP requests, cache hits, LLM calls, tool calls, retries, validation |
| `trace.txt` | The same timeline as printed by `fra trace` (generated from `trace.jsonl`; see [SOURCES.md](SOURCES.md)) |
| `plan.json` | The structured plan (workflow) or the research state adapted to it (agent) |
| `data.json` | The figures retrieved, each with its filing |
| `written.json` | The writer's structured output (absent when no report text was written) |
| `report.json` | The report as data |
| `context.json` | Chat runs only: the question as typed, the question sent to the agent, and the context offered |

Every example folder has its own `README.md` with the question, mode, code version, the evaluation
it belongs to, what to look at and its limitations (for example 05, one note covers both turns).

## How to read these examples

- **They are a selection, not a record.** Each is one run that passed. The full results, including
  failures and provider outages, are in the evaluations they come from: see "Evidence" in the
  [main README](../README.md#evidence-what-has-been-verified) and
  [the reliability profile](../docs/reviews/RELIABILITY-PROFILE-2026-11.md).
- **They are recorded outputs.** Nothing here is re-executed. The code versions (`df1b49a`,
  `ae0a9de`) are older than the current `master`, and a new run would word the reports
  differently.
- **Figures are as of the run dates** (2026-10-16 and 2026-10-20) and as reported in the filings
  cited.
- Costs are estimates at list prices; the runs were made on a free tier.
