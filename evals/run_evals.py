"""Run an evaluation campaign: `uv run python evals/run_evals.py [--mode workflow|agent|both] [--repeat N] ...`

Uses the real LLM and SEC data (cached), so it needs a working .env. Each case is run in each
requested mode, modes interleaved, and every attempt is written to one file as it finishes
(evals/results/<date>-<git sha>-<model>-<modes>.json). An interrupted campaign keeps what it ran.

Limits (fra.campaign; PHASE-2 §10.10):
- `--budget` (default $0.20) for the whole campaign and `--run-cost-stop` (default $0.01) per
  run are the evaluation's own limits. They are checked before every model call, so a run or
  the campaign can exceed them by at most the cost of one call.
- The application's runtime budget (MAX_COST_PER_RUN_USD) is not changed by any of this.
- Stops: campaign budget, a run over its limit, 3 provider outages in a row, quota exhausted,
  an authentication or configuration error, the same InvalidRequest twice.

Targeted re-runs (owner decision D3 of step 6): `--supplement <parent file> --case ID --mode M
--reason "..."` writes a NEW file whose attempts are marked supplemental. Nothing is replaced.

On a free tier keep `--pause` at several seconds; agent runs make about four model calls.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from fra.campaign import CampaignLimits, order_cases, run_campaign
from fra.cli import build_workflow
from fra.config import load_settings
from fra.evaluation import load_cases
from fra.llm.pricing import PRICES

ROOT = Path(__file__).parent


def git_sha() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "nogit"


def show(a: dict) -> None:
    flag = {"completed": "PASS" if a["passed"] else "FAIL"}.get(a["outcome"], a["outcome"].upper())
    cost = f"${a['cost_usd']:.4f}" if a.get("cost_usd") is not None else "n/a"
    print(f"{flag:<8} {a['case_id']}  {a['mode']}  attempt {a['attempt']}  {a['llm_calls']} calls  {cost}"
          + (f"  ending {a['ending']}" if a.get("ending") else ""))
    for line in a["failures"] + ([f"{a['error']['class']}: {a['error']['message'][:200]}"] if a["error"] else []):
        print(f"      - {line}")


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["workflow", "agent", "both"], default="workflow")
    parser.add_argument("--case", action="append", help="run only this case id (repeatable)")
    parser.add_argument("--gate-only", action="store_true", help="only the cases of the acceptance gate")
    parser.add_argument("--repeat", type=int, default=1, help="runs per case and mode (LLM output varies)")
    parser.add_argument("--pause", type=float, default=5.0, help="seconds between runs (free-tier rate limits)")
    parser.add_argument("--budget", type=float, default=0.20, help="evaluation budget for the whole campaign, USD")
    parser.add_argument("--run-cost-stop", type=float, default=0.01, help="evaluation limit per run, USD")
    parser.add_argument("--supplement", type=Path, help="parent campaign file: this run is a targeted re-run")
    parser.add_argument("--reason", help="why the targeted re-run is needed (required with --supplement)")
    args = parser.parse_args()
    if args.supplement and not (args.case and args.reason):
        parser.error("--supplement needs --case and --reason")

    settings = load_settings()
    if settings.llm_model not in PRICES:
        print(f"Model {settings.llm_model!r} has no price in fra/llm/pricing.py: the evaluation's cost limits "
              "cannot be enforced. Add its price first.")
        return 1
    cases = order_cases([c for c in load_cases(ROOT / "cases")
                         if (not args.case or c["id"] in args.case) and (not args.gate_only or c.get("gate", True))])
    if not cases:
        print("No matching cases.")
        return 1
    modes = ["workflow", "agent"] if args.mode == "both" else [args.mode]

    def build(case, mode):
        return build_workflow(settings, lang=case.get("lang", "en"), use_cache=True, question=case["question"],
                              mode=mode)

    suffix = "-".join(modes) + ("-supplement" if args.supplement else "")
    out = ROOT / "results" / f"{datetime.now():%Y%m%d-%H%M}-{git_sha()}-{settings.llm_model}-{suffix}.json"
    supplement = {"parent": str(args.supplement), "reason": args.reason} if args.supplement else None
    limits = CampaignLimits(campaign_budget_usd=args.budget, run_cost_stop_usd=args.run_cost_stop)
    meta = {"model": settings.llm_model, "git_sha": git_sha(), "reasoning_effort": settings.llm_reasoning_effort,
            "runtime_budget_usd": settings.max_cost_per_run_usd}

    print(f"Campaign: {len(cases)} cases x {args.repeat} x {modes}; budget ${args.budget}, per-run stop "
          f"${args.run_cost_stop}; results -> {out}")
    try:
        doc = run_campaign(cases, modes, args.repeat, build, out, limits=limits, meta=meta, pause=args.pause,
                           supplement=supplement, on_attempt=show,
                           secrets=(settings.llm_api_key, settings.sec_user_agent))
    except KeyboardInterrupt:
        print(f"\nInterrupted. Attempts so far are saved in {out}")
        return 130
    counted = [a for a in doc["attempts"] if a["outcome"] in ("completed", "failure")]
    print(f"\n{sum(a['passed'] for a in counted)}/{len(counted)} counted runs passed · "
          f"{sum(a['outcome'] == 'outage' for a in doc['attempts'])} outages · "
          f"est. ${doc['estimated_cost_usd']:.4f} at paid prices · stopped: {doc['stopped_reason'] or 'no'}")
    print(f"Results saved to {out}\nReport: uv run python evals/report.py {out}")
    return 0 if doc["stopped_reason"] is None else 1


if __name__ == "__main__":
    sys.exit(main())
