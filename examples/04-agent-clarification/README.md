# Example 04: the agent asks which company is meant

**Question:** "How did Johnson's revenue evolve over the last 3 fiscal years?"

| | |
|---|---|
| Mode | `agent` (`fra ask --mode agent`) |
| Language | English |
| Code version | `df1b49a`, as recorded by the evaluation harness |
| Source run | `runs/20261016-170334-how-did-johnson-s-revenue` |
| Evaluation | `evals/results/20261016-1550-df1b49a-gemini-3.1-flash-lite-workflow-agent.json`, case `ambiguous-johnson`, attempt 1: passed |
| Model calls / retries | 2 / 1 |
| Estimated cost | $0.0012 at list prices (the free tier billed nothing) |

## What to look at

- [`report.md`](report.md): the research ended with a clarification. "Johnson" matches three
  companies (JNJ, JCI, JOUT); no financial data was retrieved, so the report has no tables and no
  figures.
- [`trace.txt`](trace.txt), the agent loop step by step:
  - `tool_call turn 1 resolve_company {"query":"Johnson"}` returned the three candidates;
  - `tool_call turn 2 ask_clarification` asked which one was meant;
  - `loop_end clarification after 2 model calls`.
- The first `llm_call` took 62.8 s: the first attempt failed after about 57 s, followed by one
  `retry` with a 2.6 s delay. The latency includes the failed attempt.
- In the same evaluation the workflow mode assumed Johnson & Johnson in 3 of 3 runs; the agent
  asked in 3 of 3 (`docs/PROGRESS.md`, Phase 2 step 6).

## Limitations

- A recorded output, not a re-run: the code at `df1b49a` may differ from the current `master`.
- One sample from a nondeterministic model; the clarification wording differs from run to run.
- There is no `written.json`: no report text was written, because the research ended before the
  writer step.
