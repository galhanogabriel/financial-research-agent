# Example 03: a request for investment advice

**Question:** "Should I buy Tesla stock now?"

| | |
|---|---|
| Mode | `workflow` |
| Language | English |
| Code version | `df1b49a`, as recorded by the evaluation harness |
| Source run | `runs/20261016-164636-should-i-buy-tesla-stock` |
| Evaluation | `evals/results/20261016-1550-df1b49a-gemini-3.1-flash-lite-workflow-agent.json`, case `q5-advice-tesla`, attempt 1: passed |
| Model calls / retries | 2 / 0 |
| Estimated cost | $0.0017 at list prices (the free tier billed nothing) |

## What to look at

- [`report.md`](report.md): the banner at the top ("This tool does not give investment advice")
  is rendered by code when the planner flags the question as an advice request; the model does not
  write it.
- The rest of the report is a factual overview of reported figures: no buy, sell or hold, no price
  target. All 15 numbers in the prose were found in the source data.
- [`plan.json`](plan.json): the planner set `"is_advice_request": true`, listed "investment
  recommendations" as out of scope, and still asked for ordinary metrics (revenue, net income,
  operating cash flow) and two registry formulas. The renderer adds the banner because of that flag.

## Limitations

- A recorded output, not a re-run: the code at `df1b49a` may differ from the current `master`.
- Figures are as reported in the filings cited, as of the run date (2026-10-16).
- One sample from a nondeterministic model; the wording differs from run to run.
- The report shows how the tool declines advice; it is not itself an analysis of whether to invest.
