# Offline demo

A walkthrough that needs no `.env`, no API key, no SEC User-Agent and no network connection. Every
step reads recorded files or replays recorded data through the current code; nothing calls the
SEC or an LLM. The output is the same on every run.

Prerequisite: the dependencies installed once (`uv sync`), from the repository root.

## 1. Print a run's timeline

```bash
uv run fra trace examples/04-agent-clarification
```

`fra trace` reads `trace.jsonl` and prints it as a timeline. The output equals
[`04-agent-clarification/trace.txt`](04-agent-clarification/trace.txt) (on Windows the console
writes CRLF line endings, so a byte comparison differs only in those). Look for the agent loop:
`resolve_company` returns three candidates, `ask_clarification` asks which one was meant, and
`loop_end` reports `clarification after 2 model calls`. The first `llm_call` line shows 62813 ms,
including one failed attempt and its `retry`.

The same command works on every run folder, for example:

```bash
uv run fra trace examples/05-chat-follow-up/turn-2
```

Its `run_start` line shows the question composed from the previous turn's context.

## 2. Read the reports

Open [`04-agent-clarification/report.md`](04-agent-clarification/report.md) (a clarification with
no data), [`01-workflow-en/report.md`](01-workflow-en/report.md) (a full report) and
[`05-chat-follow-up/turn-2/context.json`](05-chat-follow-up/turn-2/context.json) (the structured
context behind a follow-up question). [README.md](README.md) lists the other examples.

## 3. Replay recorded runs through the current code

```bash
uv run python -m pytest tests/regression -q
```

Expected: `29 passed`. This is the part that re-executes code. It covers:

- **golden runs** (`tests/fixtures/golden/`): three hand-checked real runs replayed offline
  through the current workflow, which must reproduce the same companies, values, indicators, cited
  filings, validation result and number of LLM calls;
- **page snapshots**: the Markdown of workflow reports and `fra trace` output, which must equal
  frozen pages byte for byte;
- **these examples** (`test_examples.py`): each `trace.txt` must equal what `fra trace` prints
  now, and no example file may contain an email address, an API-key shape, an absolute local path
  or a User-Agent string.

The examples themselves are not replayed: they are recorded outputs of older code
(`df1b49a`, `ae0a9de`), kept as they were.

## 4. Optional: the whole offline suite

```bash
uv run python -m pytest
```

No test touches the network; the same suite runs in CI with a proxy guard and no secrets.

## What the demo does not show

- A live run. Running `fra ask` needs an LLM API key and a SEC User-Agent in `.env`, and its
  result depends on the model and the provider's availability.
- That the examples are typical. They are runs that passed; see [README.md](README.md) for where
  the full results are.
