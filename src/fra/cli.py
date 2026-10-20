"""Command-line entry point: `uv run fra ask "question"`, `fra chat`, `fra trace <run>`, `fra cache clear`.

This is also where the pieces are wired together ("composition root"): the only place
that knows which concrete provider and LLM adapter are used. Everything else receives
them as parameters, which is what makes them replaceable and testable with fakes.
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import replace
from pathlib import Path

from fra.agent.chat import MAX_CLARIFICATION_ATTEMPTS, ChatSession, TurnOutcome, run_turn
from fra.config import SUPPORTED_LANGUAGES, Settings, load_settings
from fra.data.edgar.provider import ALLOWED_HOSTS, REQUESTS_PER_SECOND, EdgarProvider
from fra.data.http import HttpClient, ResponseCache
from fra.errors import BudgetExceeded, FraError
from fra.llm.openai_compat import OpenAICompatClient
from fra.llm.pricing import estimate_cost
from fra.llm.types import Usage
from fra.trace import RunTrace, format_trace

read_line = input       # `fra chat` reads its input through this; tests replace it


def _slug(text: str, words: int = 5) -> str:
    return "-".join(re.findall(r"[a-z0-9]+", text.lower())[:words]) or "run"


MODES = ("workflow", "agent")


def build_workflow(settings: Settings, *, lang: str, use_cache: bool, question: str, mode: str = "workflow",
                   http_transport=None, llm_transport=None):
    """Wire the concrete pieces together. The transports are only overridden in tests.

    `mode` picks the research step: the Phase 1 plan + execute, or the Phase 2 agent loop.
    Everything else is the same object graph. The default is "workflow"; the agent is
    selected explicitly (ADR-0008).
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


CHAT_COMMANDS = "Commands: /context, /cancel, /resume, /reset, /exit."


def cmd_chat(args: argparse.Namespace) -> int:
    """Several questions in one session; follow-ups use the previous turn's context (ADR-0009).

    Each turn is an agent run built exactly as for `fra ask --mode agent`, with a run budget
    no larger than what is left of the session. Limits are on estimated cost, not on a bill.
    A clarification waits for the next message as its answer (`/cancel` sets it aside).
    """
    settings = load_settings()
    lang = args.lang or settings.report_language
    if estimate_cost(settings.llm_model, Usage()) is None:
        print(f"fra chat cannot enforce its limits: the model {settings.llm_model!r} has no list price in "
              "fra/llm/pricing.py.", file=sys.stderr)
        return 1
    _utf8_input(sys.stdin)
    session = ChatSession()
    print(f"fra chat · agent mode · {settings.llm_model}\n"
          f"Limits: {session.max_turns} turns and a ${session.budget_usd:.2f} session budget of estimated cost "
          f"(list prices; the provider's bill may differ). {CHAT_COMMANDS}", file=sys.stderr)

    while True:
        if session.pending is not None:
            print(f"[pending: {session.pending.asked} · your next message answers it; /cancel sets it aside]",
                  file=sys.stderr)
        try:
            text = read_line("fra> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not text:
            continue
        if text.startswith("/"):
            if _chat_command(text, session):
                continue
            break
        refusal = session.refusal()     # before anything is built: a refused turn sends nothing and costs nothing
        if refusal:
            print(refusal, file=sys.stderr)
            break
        if session.pending is None and session.context is not None:
            print(f"[context from the previous question: {_company_labels(session.context.companies)} · "
                  "/reset clears it]", file=sys.stderr)
        limit = session.turn_limit(settings.max_cost_per_run_usd)
        research = build_workflow(replace(settings, max_cost_per_run_usd=limit), lang=lang,
                                  use_cache=not args.no_cache, question=text, mode="agent")
        try:
            _print_turn(run_turn(session, research, text), session, research.trace.dir)
        except KeyboardInterrupt:
            print("Turn interrupted. The estimated cost of the model responses already received is counted; "
                  f"a call still in flight is not. Partial trace: {research.trace.dir}", file=sys.stderr)
        except BudgetExceeded:
            if limit < settings.max_cost_per_run_usd:
                why = (f"the turn limit of ${limit:.4f}, which is what remained of the ${session.budget_usd:.2f} "
                       "session budget")
            else:
                why = f"the per-run limit (MAX_COST_PER_RUN_USD, ${limit:.4f})"
            print(f"Turn stopped: its estimated cost reached {why}. Partial trace: {research.trace.dir}",
                  file=sys.stderr)
        except FraError as exc:
            print(f"Turn failed ({type(exc).__name__}): {exc}\nThe conversation context is unchanged. "
                  f"Partial trace: {research.trace.dir}", file=sys.stderr)
        finally:
            _close_turn(research)
        print(f"[session: turn {session.turns} of {session.max_turns} · estimated cost recorded "
              f"${session.spent_usd:.4f} of the ${session.budget_usd:.2f} session budget]", file=sys.stderr)

    n = session.turns
    print(f"[session ended: {n} turn{'' if n == 1 else 's'} · estimated cost recorded ${session.spent_usd:.4f} "
          "(list-price estimate; the provider's bill may differ)]", file=sys.stderr)
    unresolved = session.unresolved()
    if unresolved:
        print("Unresolved questions (not saved; ask them again in a new session):", file=sys.stderr)
        for question in unresolved:
            print(f"- {question}", file=sys.stderr)
    return 0


def _chat_command(text: str, session: ChatSession) -> bool:
    """Run a /command. False means the session ends."""
    command = text.lower()
    if command in ("/exit", "/quit"):
        return False
    if command == "/context":
        context = session.context
        if context is None:
            print("No context.", file=sys.stderr)
        else:
            shown = ", ".join([*context.metrics, *context.formulas]) or "none"
            years = ", ".join(str(y) for y in context.fiscal_years) or "none"
            print(f"Context: {_company_labels(context.companies)} · data: {shown} · fiscal years: {years}",
                  file=sys.stderr)
        if session.pending is not None:
            print(f"Pending: {session.pending.original_question} · asked: {session.pending.asked} · "
                  f"attempts: {session.pending.attempts} of {MAX_CLARIFICATION_ATTEMPTS}", file=sys.stderr)
        if session.parked is not None:
            print(f"Parked: {session.parked.original_question} · /resume returns to it", file=sys.stderr)
    elif command == "/cancel":
        cancelled, replaced = session.cancel()
        if cancelled is None:
            print("Nothing is pending.", file=sys.stderr)
        else:
            print(f"Set aside: {cancelled.original_question} · /resume returns to it.", file=sys.stderr)
            _print_replaced(replaced)
    elif command == "/resume":
        refused = session.resume()
        if refused:
            print(refused, file=sys.stderr)
        else:
            pending = session.pending
            candidates = _company_labels(pending.candidates) or "none listed"
            print(f"Resumed: {pending.original_question}\nThe question was: {pending.asked}\n"
                  f"Candidates: {candidates}", file=sys.stderr)
    elif command == "/reset":
        had_clarifications = bool(session.unresolved())
        session.reset()
        print(f"Context cleared. Session limits are unchanged: turn {session.turns} of {session.max_turns}, "
              f"estimated cost recorded ${session.spent_usd:.4f} of the ${session.budget_usd:.2f} session budget."
              + (" Pending and parked questions were cleared too." if had_clarifications else ""),
              file=sys.stderr)
    else:
        print(f"Unknown command {text!r}. {CHAT_COMMANDS}", file=sys.stderr)
    return True


def _print_turn(outcome: TurnOutcome, session: ChatSession, run_dir: Path) -> None:
    result = outcome.result
    if result is None:
        print(f"[saved to {run_dir}]", file=sys.stderr)
    else:
        print(result.markdown)
        t = result.trace
        cost = f"${t.cost_usd:.4f}" if t.cost_known else "unknown"
        status = "not run" if result.validation is None else ("passed" if result.validation.ok else "WARNINGS")
        n = result.loop.model_calls if result.loop else 0
        print(f"\n[{t.llm_calls} LLM calls · {t.input_tokens:,} in / {t.output_tokens:,} out tokens · est. {cost} "
              f"at paid prices · validation {status}]\n[saved to {result.run_dir}]\n"
              f"[mode agent · research ended: {outcome.ending} after {n} loop call{'' if n == 1 else 's'}]",
              file=sys.stderr)

    pending, parked = session.pending, session.parked
    attempts = f"{pending.attempts} of {MAX_CLARIFICATION_ATTEMPTS} attempts" if pending else ""
    transition = outcome.transition
    if transition is None and outcome.ending == "clarification":
        print("Answer the question above in your next message, or /cancel to set it aside.", file=sys.stderr)
    elif transition is None and outcome.context_update == "unchanged":
        print("[the conversation context was not updated: the research ended early or the report has warnings]",
              file=sys.stderr)
    elif transition == "T3":
        print("[the pending question is answered]", file=sys.stderr)
    elif transition == "T3i":
        why = "the research ended early" if outcome.ending != "finished" else "the report has validation warnings"
        names = ", ".join(c.company.name for c in result.data.companies)
        print(f"This reply identified {names}, but the question was not completed ({why}). It is still pending "
              f"({attempts}): reply again to retry, or /cancel.", file=sys.stderr)
    elif transition == "T4":
        print(f"The question is still pending ({attempts}). Answer it, or /cancel.", file=sys.stderr)
    elif transition == "T5":
        candidates = _company_labels(pending.candidates) or "a company"
        print(f"Your reply did not identify one of: {candidates}. The question is still pending ({attempts}): "
              f"{pending.asked} Reply with a name or ticker, or /cancel.", file=sys.stderr)
    elif transition == "T6":
        print(f"Your reply was answered as a new question. The earlier question was set aside: "
              f"{parked.original_question} · /resume returns to it.", file=sys.stderr)
    elif transition == "T6b":
        print(f"Your reply raised a new clarification (answer it, or /cancel). The earlier question was set aside: "
              f"{parked.original_question} · /resume returns to it.", file=sys.stderr)
    elif transition == "T8":
        print(f"No reply resolved the question after {MAX_CLARIFICATION_ATTEMPTS} attempts. It was set aside: "
              f"{parked.original_question} · /resume tries again.", file=sys.stderr)
    _print_replaced(outcome.replaced_parked)
    if outcome.precedence_review:
        print(f"[check: this answer used {_company_labels(outcome.usage.used)} from the earlier context together "
              f"with {_company_labels(outcome.usage.new)}, but the question has no comparison wording. "
              "If that was not intended, /reset clears the context.]", file=sys.stderr)


def _print_replaced(replaced) -> None:
    if replaced is not None:
        print(f"(This replaced an earlier set-aside question, which is now dropped: {replaced.original_question})",
              file=sys.stderr)


def _company_labels(companies) -> str:
    return "; ".join(f"{c.name} ({c.ticker})" if c.ticker else c.name for c in companies)


def _close_turn(research) -> None:
    """Close the clients `build_workflow` opened for one turn (a long session would otherwise leak them)."""
    llm = getattr(research, "llm", None)
    http = getattr(getattr(research, "provider", None), "http", None)
    for owner in (llm, http, getattr(http, "cache", None)):
        close = getattr(owner, "close", None)
        if close is not None:
            close()


def _utf8_input(stream) -> None:
    """Read chat input as UTF-8 where the stream allows it; otherwise leave it as it is (S2-b)."""
    reconfigure = getattr(stream, "reconfigure", None)
    if reconfigure is None:
        return
    try:
        reconfigure(encoding="utf-8")
    except (OSError, ValueError, AttributeError, TypeError):
        pass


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

    chat = sub.add_parser("chat", help="ask follow-up questions in one session (agent mode)")
    chat.add_argument("--lang", choices=SUPPORTED_LANGUAGES, help="report language (default from REPORT_LANGUAGE)")
    chat.add_argument("--no-cache", action="store_true", help="ignore cached SEC data and fetch fresh copies")
    chat.set_defaults(func=cmd_chat)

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
