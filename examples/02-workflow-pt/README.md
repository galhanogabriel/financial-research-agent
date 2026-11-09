# Example 02: a workflow report in Portuguese

**Question:** "Como evoluíram a receita e a margem líquida da Apple nos últimos 3 anos fiscais?"
("How did Apple's revenue and net margin evolve over the last 3 fiscal years?")

| | |
|---|---|
| Mode | `workflow`, `--lang pt` |
| Language | Portuguese |
| Code version | `df1b49a`, as recorded by the evaluation harness |
| Source run | `runs/20261016-162356-como-evolu-ram-a-receita` |
| Evaluation | `evals/results/20261016-1550-df1b49a-gemini-3.1-flash-lite-workflow-agent.json`, case `q1-apple-pt`, attempt 3: passed |
| Model calls / retries | 2 / 2 |
| Estimated cost | $0.0014 at list prices (the free tier billed nothing) |

## What to look at

- [`report.md`](report.md): headings, table labels, the disclaimer and number formats (decimal
  comma, `US$ 383,29 bilhões`) come from code, not from the model.
- The "Verificações automáticas" line: all 12 numbers in the prose were found in the source data.
  The validator reads Portuguese number formats.
- The growth row ("Crescimento da receita (a/a)") is computed by the formula registry.
- [`trace.txt`](trace.txt): two `retry` events on the LLM endpoint (`SourceUnavailable`), each
  followed by a successful call. This is the provider unavailability described in
  [the reliability profile](../../docs/reviews/RELIABILITY-PROFILE-2026-11.md).

## Limitations

- A recorded output, not a re-run: the code at `df1b49a` may differ from the current `master`.
- Figures are as reported in the filings cited, as of the run date (2026-10-16).
- One sample from a nondeterministic model; the wording differs from run to run.
