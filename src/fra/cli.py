"""Command-line entry point: `uv run fra ask "question"`, `fra trace <run>`, `fra cache clear`.

This is also where the pieces are wired together ("composition root"): the only place
that knows which concrete provider and LLM adapter are used. Everything else receives
them as parameters, which is what makes them replaceable and testable with fakes.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from fra.config import SUPPORTED_LANGUAGES, Settings, load_settings
from fra.data.edgar.provider import ALLOWED_HOSTS, REQUESTS_PER_SECOND, EdgarProvider
from fra.data.http import HttpClient, ResponseCache
from fra.errors import FraError
from fra.llm.openai_compat import OpenAICompatClient
from fra.trace import RunTrace, format_trace


def _slug(text: str, words: int = 5) -> str:
    return "-".join(re.findall(r"[a-z0-9]+", text.lower())[:words]) or "run"


MODES = ("workflow", "agent")


def build_workflow(settings: Settings, *, lang: str, use_cache: bool, question: str, mode: str = "workflow",
                   http_transport=None, llm_transport=None):
    """Wire the concrete pieces together. The transports are only overridden in tests.

    `mode` picks the research step: the Phase 1 plan + execute, or the Phase 2 agent loop.
    Everything else is the same object graph. The default stays "workflow" until the evals
    decide otherwise (PHASE-2 §9).
    """
    from fra.agent.loop import AgentResearch
    from fra.agent.workflow import ResearchWorkflow

    if mode not in MODES:
        raise ValueError(f"Unknown mode {mode!r}; expected one of {MODES}.")

    trace = RunTrace(settings.runs_dir, label=_slug(question))
    http = HttpClient(
        user_agent=settings.sec_user_agent,
        allowed_hosts=ALLOWED_HOSTS,
        requests_per_second=REQUESTS_PER_SECOND,
        cache=ResponseCache(settings.cache_path),
        use_cache=use_cache,
        on_event=trace.event,
        transport=http_transport,
    )
    llm = OpenAICompatClient(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        model=settings.llm_model,
        structured_output=settings.llm_structured_output,
        reasoning_effort=settings.llm_reasoning_effort,
        timeout_seconds=settings.llm_timeout_seconds,
        on_event=trace.event,
        transport=llm_transport,
    )
    research = AgentResearch if mode == "agent" else ResearchWorkflow
    return research(provider=EdgarProvider(http), llm=llm, trace=trace, lang=lang,
                    max_cost_usd=settings.max_cost_per_run_usd)


def cmd_ask(args: argparse.Namespace) -> int:
    settings = load_settings()
    lang = args.lang or settings.report_language
    workflow = build_workflow(settings, lang=lang, use_cache=not args.no_cache, question=args.question,
                              mode=args.mode)
    print(f"Researching with {settings.llm_model} … (trace: {workflow.trace.dir})", file=sys.stderr)
    try:
        result = workflow.run(args.question)
    except FraError:
        print(f"Run failed. Partial trace: {workflow.trace.dir}", file=sys.stderr)
        raise

    print(result.markdown)
    t = result.trace
    cost = f"${t.cost_usd:.4f}" if t.cost_known else "unknown"
    status = "not run" if result.validation is None else ("passed" if result.validation.ok else "WARNINGS")
    print(
        f"\n[{t.llm_calls} LLM calls · {t.input_tokens:,} in / {t.output_tokens:,} out tokens · "
        f"est. {cost} at paid prices · validation {status}]\n[saved to {result.run_dir}]",
        file=sys.stderr,
    )
    if result.loop is not None:   # agent mode only; the workflow summary is unchanged
        n = result.loop.model_calls
        print(f"[mode agent · research ended: {result.loop.ending} after {n} loop call{'' if n == 1 else 's'}]",
              file=sys.stderr)
    return 0 if result.validation is None or result.validation.ok else 2


def cmd_trace(args: argparse.Namespace) -> int:
    print(format_trace(args.run_dir))
    return 0


def cmd_cache(args: argparse.Namespace) -> int:
    path = Path(".cache/http_cache.sqlite3")
    if not path.exists():
        print("No cache yet.")
        return 0
    cache = ResponseCache(path)
    print(f"Deleted {cache.clear()} cached responses.")
    cache.close()
    return 0


def cmd_golden(args: argparse.Namespace) -> int:
    """Freeze a validated run into an offline regression test (see fra/golden.py)."""
    from fra import golden

    settings = load_settings(require_llm=False)
    http = HttpClient(user_agent=settings.sec_user_agent, allowed_hosts=ALLOWED_HOSTS,
                      requests_per_second=REQUESTS_PER_SECOND, cache=ResponseCache(settings.cache_path))
    # ttl_seconds=None: reuse the exact cached bytes the run used, if they are still cached.
    out = golden.record(args.run_dir, args.name, lambda url: http.get_json(url, ttl_seconds=None))
    print(f"Recorded and verified: {out}\nCommit this folder; `uv run pytest` now replays it offline.")
    return 0


def main(argv: list[str] | None = None) -> int:
    # Windows consoles may default to a legacy encoding; reports contain accents and symbols.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(prog="fra", description="Financial Research Agent")
    sub = parser.add_subparsers(dest="command", required=True)

    ask = sub.add_parser("ask", help="research a question")
    ask.add_argument("question")
    ask.add_argument("--lang", choices=SUPPORTED_LANGUAGES, help="report language (default from REPORT_LANGUAGE)")
    ask.add_argument("--no-cache", action="store_true", help="ignore cached SEC data and fetch fresh copies")
    ask.add_argument("--mode", choices=MODES, default="workflow",
                     help="research step: the fixed plan (workflow, default) or the tool-calling agent")
    ask.set_defaults(func=cmd_ask)

    trace = sub.add_parser("trace", help="print the timeline of a run")
    trace.add_argument("run_dir")
    trace.set_defaults(func=cmd_trace)

    cache = sub.add_parser("cache", help="manage the HTTP cache")
    cache.add_argument("action", choices=["clear"])
    cache.set_defaults(func=cmd_cache)

    golden = sub.add_parser("golden", help="developer tool: record a validated run as a regression test")
    golden_sub = golden.add_subparsers(dest="golden_command", required=True)
    rec = golden_sub.add_parser("record", help="record runs/<folder> into tests/fixtures/golden/<name>")
    rec.add_argument("run_dir")
    rec.add_argument("--name", required=True, help="short id, e.g. apple_revenue_margin_5y")
    rec.set_defaults(func=cmd_golden)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except FraError as exc:
        print(f"Error ({type(exc).__name__}): {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
