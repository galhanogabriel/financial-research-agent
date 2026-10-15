"""Re-score a recorded result file offline, with today's evaluator: `uv run python evals/rescore.py <file>`.

No model call and no network: each run is rebuilt from its saved folder under ./runs (plan,
data, written report, trace), today's validator runs on the written report, and today's
`check_case` scores it in workflow mode. The recorded verdict, checks, failures and counts
must come out the same. Used in step 6 to show that evaluator 3 scores the workflow exactly as
evaluator 2 did on baseline v2, as evaluator 2 was shown against evaluator 1 (ADR-0007).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from fra.campaign import rescore_file
from fra.evaluation import load_cases

ROOT = Path(__file__).parent


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("result_file", type=Path)
    parser.add_argument("--runs", type=Path, default=Path("runs"))
    parser.add_argument("--out", type=Path, help="write the full re-score record here (JSON)")
    args = parser.parse_args()

    cases = {c["id"]: c for c in load_cases(ROOT / "cases")}
    report = rescore_file(args.result_file, cases, args.runs)
    rescored = [r for r in report["records"] if r["rescored"]]
    mismatched = [r for r in rescored if not r["validation_matches_saved_report"]]
    print(f"{args.result_file.name}: recorded with evaluator {report['recorded_evaluator_version']}, "
          f"re-scored with evaluator {report['evaluator_version']}")
    print(f"  re-scored: {len(rescored)}, identical: {report['reproduced']}, different: {len(report['differences'])}, "
          f"not re-scorable: {report['not_rescorable']}")
    print(f"  validator output equal to the saved report.json: {len(rescored) - len(mismatched)}/{len(rescored)}")
    for r in report["records"]:
        if not r["rescored"]:
            print(f"  not re-scorable: {r['case_id']} {r['run']}: {r['reason']}")
    for d in report["differences"]:
        print(f"  DIFFERENT: {d['case_id']} {d['run']}\n    recorded: {d['recorded']}\n    now:      {d['now']}")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
        print(f"Written to {args.out}")
    return 0 if not report["differences"] and not mismatched else 1


if __name__ == "__main__":
    sys.exit(main())
