# Example 05: a follow-up question in `fra chat`

One example, two recorded runs: each chat turn is its own run folder.

| Turn | Question | Folder | Source run |
|---|---|---|---|
| 1 | "How did Apple's revenue evolve over the last 5 fiscal years?" | [`turn-1/`](turn-1/) | `runs/20261020-161621-how-did-apple-s-revenue` |
| 2 | "And what about its net margin?" | [`turn-2/`](turn-2/) | `runs/20261020-161715-and-what-about-its-net` |

| | |
|---|---|
| Mode | `fra chat` (always the agent) |
| Language | English |
| Code version | `ae0a9de`, as recorded by the evaluation harness |
| Evaluation | `evals/results/20261020-1613-ae0a9de-gemini-3.1-flash-lite-chat.json`, conversation `S1-pronoun`, run 1: both turns passed (plumbing, grounding, behaviour) |
| Model calls / retries | turn 1: 4 / 2 · turn 2: 4 / 2 |
| Estimated cost | turn 1 $0.0026, turn 2 $0.0028 at list prices (the free tier billed nothing) |

## What to look at

- [`turn-2/context.json`](turn-2/context.json): "its" has no company in it. The chat session
  composed the question sent to the agent from a structured context of turn 1 (company Apple Inc.,
  metric revenue, fiscal years 2021–2025). The context carries no figures: it is built by code
  from turn 1's results, and the agent still resolves the company and fetches the data itself.
- [`turn-2/trace.txt`](turn-2/trace.txt): the `run_start` line shows the composed question; the
  agent then calls `resolve_company` with "Apple Inc." and `calculate_indicators` for
  `net_margin` over 2021–2025, and the formula registry computes the margins.
- [`turn-2/report.md`](turn-2/report.md): the net margins (25.88%, 25.31%, 25.31%, 23.97%,
  26.92%) are the same as in example 01, recorded four days earlier in workflow mode.
- [`turn-1/report.md`](turn-1/report.md) and [`turn-1/trace.txt`](turn-1/trace.txt): the first
  question, answered by the agent. Its [`context.json`](turn-1/context.json) shows no context
  offered (`"context_offered": null`): the question was sent as typed, since nothing came before it.

## Limitations

- Recorded outputs, not re-runs: the code at `ae0a9de` may differ from the current `master`.
- Figures are as reported in the filings cited, as of the run date (2026-10-20).
- One sample from a nondeterministic model. Five of the 23 conversations in that evaluation could
  not complete because of provider outages; this example is one that completed.
