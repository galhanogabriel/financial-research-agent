"""Turn one or more eval result files into a per-case report: `uv run python evals/report.py <results.json> ...`

Why this exists: an aggregate pass rate hides *why* runs fail. This report reads each
result file plus the trace of every run it points to, and breaks results down by
dimension: numbers, grounding/citations (first draft and final), unmatched-number
kinds, LLM calls, provider retries, errors, latency and cost. Phase 2 will compare the
workflow and the agent with this same report, so both are measured identically.

Run folders are looked up under ./runs by folder name, so result files recorded on
another machine still work if the runs/ folder is present.

Each result file's evaluator version is shown next to its pass rate (ADR-0007). Files
written before the version was recorded (the Phase 1 baseline v1) show "not recorded";
they were all produced by evaluator 1, the checker that read date digits as numbers.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from collections import defaultdict
from pathlib import Path

DAY_LIKE = re.compile(r'Number not found in source data: "(\d{1,2})" in')


def load_trace(run_dir: str, runs_root: Path) -> list[dict]:
    name = re.split(r"[\\/]", run_dir.rstrip("\\/"))[-1]
    path = runs_root / name / "trace.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def classify_unmatched(issue: str) -> str:
    """Rough bucket for a validation issue.

    - A recognised date that matches no date in the data (evaluator 2+, ADR-0007).
    - Day-of-month-sized integers are flagged as 'possible date fragment'; confirming it
      requires reading the report text. Evaluator 1 produced these for every date; later
      evaluators still can, for date formats they do not recognise (they fail safe).
    """
    if issue.startswith("Date not found in source data"):
        return "date not in source data"
    m = DAY_LIKE.search(issue)
    if m and 1 <= int(m.group(1)) <= 31:
        return "integer 1–31 (possible date fragment)"
    if issue.startswith("Number not found"):
        return "other number"
    return "citation"


def summarize(result_files: list[Path], runs_root: Path) -> str:
    per_case: dict[str, list[dict]] = defaultdict(list)
    meta = []
    for f in result_files:
        data = json.loads(f.read_text(encoding="utf-8"))
        version = data.get("evaluator_version")
        evaluator = f"evaluator {version}" if version is not None else "evaluator version not recorded"
        meta.append(f"{f.name}: {data['passed']}/{data['total']} passed "
                    f"(model {data['model']}, commit {data['git_sha']}, {evaluator})")
        for r in data["results"]:
            trace = load_trace(r["run_dir"], runs_root)
            validations = [e for e in trace if e["event"] == "validation"]
            r["_first_draft_ok"] = validations[0]["ok"] if validations else None
            r["_first_issues"] = validations[0]["issues"] if validations else []
            r["_final_issues"] = validations[-1]["issues"] if validations else []
            r["_retries"] = sum(1 for e in trace if e["event"] == "retry")
            r["_steps"] = [e["step"] for e in trace if e["event"] == "llm_call"]
            r["_latency_s"] = (trace[-1]["t_ms"] / 1000) if trace else None
            r["_file"] = f.name
            per_case[r["case_id"]].append(r)

    out = ["# Eval report", "", *[f"- {m}" for m in meta], ""]
    out += [
        "| Case | Runs | Passed | Errors | Numbers ok | Grounding ok (final) | First draft ok | "
        "LLM calls (avg) | Provider retries | Latency s (median) | Cost $ (avg) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for case, runs in sorted(per_case.items()):
        n = len(runs)
        errors = sum(1 for r in runs if r.get("error"))
        numbers = [r["checks"].get("numbers") for r in runs if "numbers" in r.get("checks", {})]
        grounding = [r["checks"].get("grounding_and_citations") for r in runs if "grounding_and_citations" in r.get("checks", {})]
        first = [r["_first_draft_ok"] for r in runs if r["_first_draft_ok"] is not None]
        calls = [r["llm_calls"] for r in runs if not r.get("error")]
        lat = [r["_latency_s"] for r in runs if r["_latency_s"] is not None and not r.get("error")]
        costs = [r["cost_usd"] for r in runs if r.get("cost_usd") is not None]

        def frac(xs):
            return f"{sum(bool(x) for x in xs)}/{len(xs)}" if xs else "—"

        out.append(
            f"| {case} | {n} | {sum(r['passed'] for r in runs)}/{n} | {errors} | {frac(numbers)} | {frac(grounding)} | "
            f"{frac(first)} | {statistics.mean(calls):.1f} | {sum(r['_retries'] for r in runs)} | "
            f"{statistics.median(lat):.0f} | {statistics.mean(costs):.4f} |"
            if calls and lat and costs else
            f"| {case} | {n} | {sum(r['passed'] for r in runs)}/{n} | {errors} | {frac(numbers)} | {frac(grounding)} | "
            f"{frac(first)} | — | {sum(r['_retries'] for r in runs)} | — | — |"
        )

    out += ["", "## Unmatched numbers, dates and citation problems, by kind", "",
            "| Case | Stage | Kind | Count |", "|---|---|---|---:|"]
    for case, runs in sorted(per_case.items()):
        counts: dict[tuple[str, str], int] = defaultdict(int)
        for r in runs:
            for stage, issues in (("first draft", r["_first_issues"]), ("final report", r["_final_issues"])):
                for issue in issues:
                    counts[(stage, classify_unmatched(issue))] += 1
        for (stage, kind), c in sorted(counts.items()):
            out.append(f"| {case} | {stage} | {kind} | {c} |")

    out += ["", "## Failed runs", ""]
    for case, runs in sorted(per_case.items()):
        for r in runs:
            if not r["passed"]:
                why = r.get("error") or "; ".join(r["failures"])
                out.append(f"- **{case}** ({r['_file']}, run `{re.split(r'[/]', r['run_dir'].replace(chr(92), '/'))[-1]}`): {why}")
    return "\n".join(out) + "\n"


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("results", nargs="+", type=Path)
    parser.add_argument("--runs", type=Path, default=Path("runs"))
    args = parser.parse_args()
    print(summarize(args.results, args.runs))
    return 0


if __name__ == "__main__":
    sys.exit(main())
