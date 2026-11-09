# Example 01: a workflow report in English

**Question:** "How did Apple's revenue, net income and net margin evolve over the last 5 fiscal years?"

| | |
|---|---|
| Mode | `workflow` (the default of `fra ask`) |
| Language | English |
| Code version | `df1b49a`, as recorded by the evaluation harness |
| Source run | `runs/20261016-161232-how-did-apple-s-revenue` |
| Evaluation | `evals/results/20261016-1550-df1b49a-gemini-3.1-flash-lite-workflow-agent.json`, case `q1-apple-5y-trend`, attempt 2: passed |
| Model calls / retries | 2 / 0 |
| Estimated cost | $0.0018 at list prices (the free tier billed nothing) |

## What to look at

- [`report.md`](report.md): the summary and key findings are the only text written by the model.
  The tables, the formula definitions, the source list and the disclaimer are rendered by code.
- The "Automatic checks" line: the validator found all 16 numbers in the prose in the source data,
  and every `[S…]` citation points to a listed filing.
- The net margin row is computed by the formula registry (`net_income / revenue`); the model only
  quotes it.
- [`trace.txt`](trace.txt): one planner call and one writer call, SEC data served from the local
  cache, no retry. It is the output of `fra trace` on this folder.
- `plan.json` (the planner's structured plan), `data.json` (the figures and their filings),
  `written.json` (the writer's structured output) and `report.json` (the report as data).

## Limitations

- A recorded output, not a re-run: the code at `df1b49a` may differ from the current `master`.
- Figures are as reported in the filings cited, as of the run date (2026-10-16).
- One sample from a nondeterministic model; the wording differs from run to run.
