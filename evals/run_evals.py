"""Run the live eval suite: `uv run python evals/run_evals.py [--case ID] [--repeat N] [--pause S]`.

Uses the real LLM and SEC data (cached), so it needs a working .env. On a free tier,
keep --pause at a few seconds to stay under per-minute limits.
Results are written to evals/results/<date>-<git sha>-<model>.json for comparison over time,
with the evaluator version that scored them (`fra.evaluation.EVALUATOR_VERSION`, ADR-0007).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from fra.cli import build_workflow
from fra.config import load_settings
from fra.errors import FraError
from fra.evaluation import EVALUATOR_VERSION, CaseResult, check_case, load_cases

ROOT = Path(__file__).parent


def git_sha() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "nogit"


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", help="run only the case with this id")
    parser.add_argument("--repeat", type=int, default=1, help="runs per case (LLM output varies between runs)")
    parser.add_argument("--pause", type=float, default=5.0, help="seconds between runs (free-tier rate limits)")
    args = parser.parse_args()

    settings = load_settings()
    cases = [c for c in load_cases(ROOT / "cases") if not args.case or c["id"] == args.case]
    if not cases:
        print("No matching cases.")
        return 1

    results: list[CaseResult] = []
    for case in cases:
        for i in range(args.repeat):
            lang = case.get("lang", "en")
            workflow = build_workflow(settings, lang=lang, use_cache=True, question=case["question"])
            try:
                res = check_case(case, workflow.run(case["question"]))
            except FraError as exc:
                res = CaseResult(case_id=case["id"], passed=False, error=f"{type(exc).__name__}: {exc}",
                                 run_dir=str(workflow.trace.dir), verified=bool(case.get("verified")))
            results.append(res)
            flag = "PASS" if res.passed else "FAIL"
            note = "" if res.verified else "  (expected values not yet hand-verified)"
            print(f"{flag}  {case['id']}  run {i + 1}/{args.repeat}{note}")
            for f in res.failures + ([res.error] if res.error else []):
                print(f"      - {f}")
            time.sleep(args.pause)

    passed = sum(r.passed for r in results)
    known = [r.cost_usd for r in results if r.cost_usd is not None]
    print(f"\n{passed}/{len(results)} passed · est. cost ${sum(known):.4f} at paid prices")

    out = ROOT / "results" / f"{datetime.now():%Y%m%d-%H%M}-{git_sha()}-{settings.llm_model}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({
        "model": settings.llm_model, "git_sha": git_sha(), "evaluator_version": EVALUATOR_VERSION,
        "timestamp": datetime.now().isoformat(),
        "passed": passed, "total": len(results), "results": [asdict(r) for r in results],
    }, indent=2), encoding="utf-8")
    print(f"Results saved to {out}")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
