# ADR-0001 — LLM provider: Gemini free tier behind a replaceable adapter

- Status: accepted (Phase 0, confirmed by the owner before Phase 1)
- Date: 2026-09-27

## Context

The running agent needs an external LLM API. Constraints: $0–10/month, provider replaceable without redesign, tool calling and structured output needed (tool calling from Phase 2). The owner prefers not to pay until a free tier is a real bottleneck.

## Decision

- Use **Google Gemini on the free tier** for development, starting with model `gemini-3.1-flash-lite`.
- Call it through Gemini's **OpenAI-compatible Chat Completions endpoint**, via our own adapter (`fra.llm.openai_compat`) built on `httpx`.
- **Provider base URL, API key and exact model ID are configuration** (`.env`), not code.
- Any future model or provider switch is decided by running the eval suite on both and comparing results (accuracy, grounding, cost).
- **Only public data is ever sent** through a free-tier API: Google states free-tier content may be used to improve its products.

## Alternatives considered

- **Groq free tier** — fast, but a free token-per-minute cap (~8k for GPT-OSS) makes multi-step runs slow. Kept as a fallback; works with the same adapter.
- **DeepSeek V4.1 Flash / OpenAI GPT-5.6 Luna (paid)** — about $0.006–0.008 per run. First choice if free tiers become a bottleneck; same adapter.
- **Anthropic Claude Haiku / Sonnet** — strong quality, but a different native API format (needs a second adapter) and ~4–8× the per-run cost. Useful for a Phase 5 quality comparison.
- **LiteLLM** — normalises 100+ providers, but hides the request/response mechanics this project is meant to teach, and one adapter already covers five providers.
- **Official `openai` SDK pointed at Gemini** — slightly less code, but raw `httpx` makes the exact wire format visible. Easy to switch later because it's local to the adapter.

## Consequences

- Free-tier rate limits (set per Google Cloud project, visible in AI Studio) limit eval runs; pace them or cache responses.
- Gemini model IDs change fast: keep the ID pinned in `.env`, watch deprecations.
- Costs are shown as "estimated at paid list price" even while the free tier makes them $0, so cost awareness is built from day one.
- If Gemini's endpoint rejects a JSON Schema, `LLM_STRUCTURED_OUTPUT=json_object` (schema-in-prompt + validation) is the fallback, and the adapter falls back automatically once with a warning.
