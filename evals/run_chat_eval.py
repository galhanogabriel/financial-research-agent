"""Live conversational evaluation of `fra chat`: `uv run python evals/run_chat_eval.py [--dry-run] ...`

Phase 2.5, Step 4 (ADR-0009 Decision 7). Uses the real LLM and SEC data (cached), so it needs
the benchmark configuration in the environment. `--dry-run` makes no call of any kind: it
checks the cases file and prints the scope and the estimated cost.

Each conversation of evals/chat_cases.toml runs in a fresh chat session, through the same
`run_turn` as `fra chat`. One file is written as it goes
(evals/results/<date>-<git sha>-<model>-chat.json); an interrupted evaluation keeps what it ran.

Limits (fra.chat_eval; the evaluation's own, reusing fra.campaign.CostGuard):
- `--budget` (default $0.15) for the whole evaluation, the health check included, and
  `--turn-cost-stop` (default $0.01) per turn. Both are checked before every model call, so the
  evaluation or a turn can end above its limit by the cost of one call, never more.
- The chat session's own limits (20 turns, $0.10) and MAX_COST_PER_RUN_USD stay active inside.
- The focused cases run only if the core part spent at most `--focused-threshold` ($0.13).
- Stops: the budget, a turn over its limit, 3 outages in a row, quota exhausted, an
  authentication or configuration error, the same InvalidRequest twice, any plumbing failure,
  any grounding failure.

Targeted re-runs: `--supplement <parent file> --case ID [--repeat N] --reason "..."` writes a NEW
file whose conversations are marked supplemental. Nothing is replaced.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from fra.campaign import CampaignLimits
from fra.chat_eval import FOCUSED_THRESHOLD_USD, estimate_scope, load_conversations, run_chat_evaluation
from fra.llm.pricing import PRICES

ROOT = Path(__file__).parent
CASES = ROOT / "chat_cases.toml"


def git_sha() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "nogit"


def show(t: dict) -> None:
    cost = f"${t['guard_cost']:.4f}"
    print(f"{(t['category'] or '?').upper():<22} {t['conversation_id']}  run {t['run']}  turn {t['turn']}  "
          f"{t.get('llm_calls', 0)} calls  {cost}" + (f"  {t['transition']}" if t.get("transition") else ""))
    for line in (t.get("plumbing_failures") or []) + (t.get("behaviour_failures") or []):
        print(f"      - {line}")
    if t.get("error"):
        print(f"      - {t['error']['class']}: {t['error'].get('message', '')[:200]}")


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="check the cases and print the scope; no calls")
    parser.add_argument("--case", action="append", help="run only this conversation id (repeatable)")
    parser.add_argument("--repeat", type=int, help="override the runs per selected conversation")
    parser.add_argument("--no-focused", action="store_true", help="run the core conversations only")
    parser.add_argument("--pause", type=float, default=10.0, help="seconds between turns (free-tier rate limits)")
    parser.add_argument("--budget", type=float, default=0.15, help="evaluation budget, health check included, USD")
    parser.add_argument("--turn-cost-stop", type=float, default=0.01, help="evaluation limit per turn, USD")
    parser.add_argument("--focused-threshold", type=float, default=FOCUSED_THRESHOLD_USD,
                        help="run the focused cases only if the core part spent at most this, USD")
    parser.add_argument("--supplement", type=Path, help="parent result file: this run is a targeted re-run")
    parser.add_argument("--reason", help="why the targeted re-run is needed (required with --supplement)")
    args = parser.parse_args(argv)
    if args.supplement and not (args.case and args.reason):
        parser.error("--supplement needs --case and --reason")

    conversations, digest = load_conversations(CASES)
    if args.case:
        conversations = [c for c in conversations if c["id"] in args.case]
        if not conversations:
            print("No matching conversations.")
            return 1
    if args.repeat:
        conversations = [{**c, "repeat": args.repeat} for c in conversations]
    scope = estimate_scope(conversations)
    for kind, part in scope.items():
        print(f"{kind:<8} {part['conversations']:>3} conversations  {part['turns']:>3} turns  "
              f"est. ${part['estimated_usd']:.4f}")
    print(f"health   1 call · budget ${args.budget} (health check included) · per-turn stop ${args.turn_cost_stop} · "
          f"cases sha256 {digest[:12]}")
    if args.dry_run:
        return 0

    from fra.cli import _close_turn, build_workflow
    from fra.config import load_settings
    from fra.llm.openai_compat import OpenAICompatClient

    settings = load_settings()
    if settings.llm_model not in PRICES:
        print(f"Model {settings.llm_model!r} has no price in fra/llm/pricing.py: the cost limits cannot be enforced.")
        return 1
    if settings.llm_reasoning_effort:
        print("LLM_REASONING_EFFORT is set; the approved benchmark configuration leaves it unset.")
        return 1

    def build(conv, text, turn_limit):
        return build_workflow(replace(settings, max_cost_per_run_usd=turn_limit), lang=conv.get("lang", "en"),
                              use_cache=True, question=text, mode="agent")

    def health():
        return OpenAICompatClient(base_url=settings.llm_base_url, api_key=settings.llm_api_key,
                                  model=settings.llm_model, structured_output=settings.llm_structured_output,
                                  reasoning_effort=settings.llm_reasoning_effort,
                                  timeout_seconds=settings.llm_timeout_seconds)

    suffix = "chat" + ("-supplement" if args.supplement else "")
    out = ROOT / "results" / f"{datetime.now():%Y%m%d-%H%M}-{git_sha()}-{settings.llm_model}-{suffix}.json"
    meta = {"model": settings.llm_model, "git_sha": git_sha(), "reasoning_effort": settings.llm_reasoning_effort,
            "structured_output": settings.llm_structured_output, "runtime_budget_usd": settings.max_cost_per_run_usd,
            "cases_file": str(CASES.relative_to(ROOT.parent)), "cases_sha256": digest}
    supplement = {"parent": str(args.supplement), "reason": args.reason} if args.supplement else None
    limits = CampaignLimits(campaign_budget_usd=args.budget, run_cost_stop_usd=args.turn_cost_stop)
    print(f"Results -> {out}")
    try:
        doc = run_chat_evaluation(conversations, build, out, limits=limits, meta=meta, pause=args.pause,
                                  health=health, focused=not args.no_focused,
                                  focused_threshold=args.focused_threshold, supplement=supplement,
                                  secrets=(settings.llm_api_key, settings.sec_user_agent),
                                  per_run_limit=settings.max_cost_per_run_usd, close=_close_turn, on_turn=show)
    except KeyboardInterrupt:
        print(f"\nInterrupted. Turns so far are saved in {out}")
        return 130
    verdicts = [c["verdict"] for c in doc["conversations"]]
    print(f"\n{verdicts.count('pass')} passed · {verdicts.count('fail')} failed · {verdicts.count('excluded')} "
          f"excluded · est. ${doc['estimated_cost_usd']:.4f} at list prices · stopped: {doc['stopped_reason'] or 'no'}")
    print(f"Report: uv run python evals/chat_report.py {out}")
    return 0 if doc["stopped_reason"] is None else 1


if __name__ == "__main__":
    sys.exit(main())
