# ADR-0003 — No agent frameworks in the MVP; every dependency needs a reason

- Status: accepted
- Date: 2026-09-27

## Context

The project must stay small and understandable, and its purpose includes learning how agents, tool calls and RAG actually work.

## Decision

- No LangChain, LangGraph, LlamaIndex, CrewAI, vector databases, MCP servers or multi-agent designs in the MVP.
- Runtime dependencies: `httpx` (HTTP), `pydantic` (validation, JSON Schema), `python-dotenv` (settings). Dev: `pytest`. Everything else uses the standard library (`sqlite3` for caching, `argparse` for the CLI, `tomllib` for eval cases, `logging`).
- Adding a dependency requires a short ADR: the problem, why the standard library or existing code isn't enough, and the cost.

## Alternatives considered

- **LangChain/LangGraph** — solve orchestration for large, branching, durable workflows. None of the target questions needs that, and the abstraction would hide the loop we want to understand.
- **Typer/Click** for the CLI — nicer, but `argparse` is sufficient for three commands.
- **PyYAML** for eval cases — TOML via the standard library `tomllib` is enough.

## Consequences

- A little more hand-written code (the LLM adapter, the retry helper, the cache).
- In exchange, every mechanism is visible, testable and explainable.
