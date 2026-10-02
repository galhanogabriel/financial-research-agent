# Financial Research Agent

An AI research assistant that answers questions about public companies' financials with **numbers you can verify**. Every figure comes from official SEC filings, every ratio is computed by code, and every number in the AI-written narrative is automatically checked against the source data before you see it.

> **Status: Phase 1 (minimal working prototype).** A fixed plan → execute → write workflow over SEC EDGAR data. Tool-calling agent, more data sources, RAG and a UI are planned (see [Roadmap](#roadmap)).

```text
$ uv run fra ask "How did Apple's revenue and net margin evolve over the last 5 fiscal years?"
```

The result is a Markdown report containing:

- a summary and key findings, written by the LLM, each finding citing its sources;
- data tables with period-end dates;
- calculated indicators with their exact definitions;
- data limitations;
- the result of the automatic checks;
- links to the SEC filings used;
- the run's token count and estimated cost;
- a disclaimer.

Reports can be generated in English (default) or Portuguese (`--lang pt`).

## How it works

```
question → [PLAN · LLM] → [EXECUTE · Python] → [WRITE · LLM] → [VALIDATE · Python] → [RENDER · Python]
            structured      SEC EDGAR data,       narrative        every number in      tables, sources,
            research plan   formulas, sources     citing sources   the prose checked     disclaimer
```

The core design principle: **the LLM handles language, code handles facts.**

The model interprets the question and writes the explanation. Python does everything that has a correct answer:

- identifying the company;
- fetching and cleaning XBRL data;
- computing ratios;
- validating the prose;
- rendering the tables, the sources and the disclaimer.

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) and the decision records in [`docs/decisions/`](docs/decisions/).

| | Choice | Why |
|---|---|---|
| Data | SEC EDGAR XBRL APIs | Official, free, no key, citable |
| LLM | Gemini (free tier) via an OpenAI-compatible adapter | $0 to develop; the provider and model are set in configuration |
| Stack | Python 3.12, `httpx`, `pydantic`, `python-dotenv`, SQLite cache | Small and explainable; no agent frameworks ([ADR-0003](docs/decisions/ADR-0003-no-frameworks-dependency-policy.md)) |

## Setup (Windows, PowerShell)

1. **Install uv** (it manages Python and dependencies):
   ```powershell
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
   ```
   Close and reopen the terminal afterwards.
2. **Get the code and install:**
   ```powershell
   cd financial-research-agent
   uv sync            # downloads Python 3.12 if needed and creates .venv
   uv run python -m pytest   # offline tests; no keys or network needed
   ```
3. **Configure:**
   ```powershell
   Copy-Item .env.example .env
   code .env
   ```
   - `SEC_USER_AGENT`: your name and email, e.g. `Jane Doe jane@example.com`. The SEC requires every automated request to identify itself.
   - `LLM_API_KEY`: a Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey). No card is needed on the free tier. On the free tier Google may use what you send to improve its products, so this project only ever sends public data.
4. **Run:**
   ```powershell
   uv run fra ask "Compare Microsoft and Alphabet on revenue growth and operating margin for their latest fiscal year."
   uv run fra ask "Como evoluiu a margem líquida da NVIDIA nos últimos 3 anos?" --lang pt
   ```

On macOS or Linux, the same steps work with `curl -LsSf https://astral.sh/uv/install.sh | sh` and `cp .env.example .env`.

## Commands

| Command | What it does |
|---|---|
| `uv run fra ask "<question>" [--lang en\|pt] [--no-cache]` | Research a question; saves everything in `runs/<timestamp>-…/` |
| `uv run fra trace runs/<run-folder>` | Show a readable timeline of a run: HTTP requests, cache hits, LLM calls, tokens, cost, validation |
| `uv run fra cache clear` | Delete cached SEC responses |
| `uv run python -m pytest` | Offline test suite |
| `uv run python evals/run_evals.py [--case ID] [--repeat N]` | Live evaluation suite; results saved in `evals/results/` |
| `uv run python evals/report.py evals/results/<file>.json` | Per-case breakdown: numbers, grounding, first drafts, calls, retries, latency, cost |
| `uv run fra golden record runs/<run-folder> --name <id>` | Freeze a hand-checked run into an offline regression test |

Each run folder contains:

- `report.md`
- `report.json`
- `plan.json`
- `data.json`
- `written.json`
- `trace.jsonl`

## Switching LLM provider or model

Edit `.env`; no code changes are needed for any OpenAI-compatible API:

| Provider | `LLM_BASE_URL` |
|---|---|
| Gemini (default) | `https://generativelanguage.googleapis.com/v1beta/openai` |
| Groq | `https://api.groq.com/openai/v1` |
| DeepSeek | `https://api.deepseek.com` |
| OpenRouter | `https://openrouter.ai/api/v1` |

Add the model's price to `src/fra/llm/pricing.py` so costs are shown. Before adopting a new model, run the eval suite on both models and compare the results.

## Scope and limitations (Phase 1)

- **Covered:**
  - companies filing XBRL financial statements with the US SEC;
  - US-GAAP figures in USD;
  - annual periods;
  - up to three companies per question.
- **Not covered yet:**
  - IFRS/20-F filers in other currencies;
  - Brazilian CVM filings (planned; the data layer has an interface for it);
  - quarterly data, stock prices, valuation, forecasts;
  - text from filings, such as risk factors.
- **Known data limitations:**
  - The automatic check has known blind spots, listed in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md#known-limitations-phase-1).
  - Tags can differ between years for the same metric.
  - Fiscal-year labels for the oldest years may fall back to the calendar year.

## Roadmap

| Phase | Goal |
|---|---|
| 0 ✅ | Architecture and decisions |
| 1 ✅ | Minimal working prototype (this version), validated live |
| 2 | Tool-calling agent, compared against the Phase 1 workflow on the same evals |
| 3 | More data: FRED macro series, IFRS/20-F filers, a path to Brazilian CVM data |
| 4 | RAG over filing text (for example risk factors), tested against a no-RAG baseline |
| 5 | Evaluation and reliability: larger eval suite, provider comparison, fallbacks |
| 6 | User interface |
| 7 | Portfolio polish: recorded demo, results write-up |

## Documentation

- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md): components, data flow, extension points
- [`docs/decisions/`](docs/decisions/): architecture decision records (the "why")
- [`docs/design/PHASE-2.md`](docs/design/PHASE-2.md): the Phase 2 (agent) design
- [`docs/LEARNING_NOTES.md`](docs/LEARNING_NOTES.md): the concepts behind each part, with self-check questions
- [`docs/PROGRESS.md`](docs/PROGRESS.md): what's done and what's next
- [`CLAUDE.md`](CLAUDE.md): standing rules for AI-assisted development sessions

## Disclaimer

This project is for informational and educational purposes only. It does not provide investment, financial, legal or tax advice. Data comes from public SEC filings and may be amended or restated; the software may contain errors. Verify figures against the cited filings before relying on them.

## License

MIT
