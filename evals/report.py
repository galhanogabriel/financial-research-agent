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


# ----------------------------------------------------------------------------------------
# Step 6: campaign files (both modes) and the acceptance criteria
# ----------------------------------------------------------------------------------------
#
# Everything below reads only the result files: no run folder is needed, so the aggregates
# can be reproduced from what was saved. Result files written before step 6 (the baselines)
# are read too, as workflow attempts.

BASELINE_V2 = Path(__file__).parent / "results" / "20261006-1117-d08766d-gemini-3.1-flash-lite.json"
COST_FACTOR = 3.0   # PHASE-2 §7 and §10.2: the agent may cost at most 3x the workflow per completed run
OUTAGE_CLASSES = ("SourceUnavailable", "RequestTimeout", "RateLimited", "QuotaExhausted")
COUNTED = ("completed", "failure")   # outages and evaluation stops are not counted for or against
# Three cost figures, never mixed:
# - the gate cost (§10.2): mean estimated cost per COMPLETED run (outcome "completed": the run
#   finished, whatever its checks said), agent, gate cases. A failed run did not complete, and its
#   partial cost would lower the mean, so it is not in it;
# - the cost of failed attempts: reported beside the gate, never averaged into it;
# - the campaign cost: every attempt of every mode and case, outages and stops included.
# In baseline v2 every non-outage run completed, so its reference mean is the same under any reading.


def load_attempts(files: list[Path]) -> list[dict]:
    """Every attempt in these files, in one shape. Old result files become workflow attempts."""
    attempts = []
    for f in files:
        data = json.loads(f.read_text(encoding="utf-8"))
        if "attempts" in data:
            supplement = (data.get("campaign") or {}).get("supplement")
            for a in data["attempts"]:
                attempts.append({**a, "_file": f.name, "_supplement_of": (supplement or {}).get("parent")})
            continue
        seen: dict[str, int] = defaultdict(int)
        for r in data["results"]:
            seen[r["case_id"]] += 1
            error = r.get("error")
            outcome = "completed" if not error else (
                "outage" if error.split(":")[0] in OUTAGE_CLASSES else "failure")
            attempts.append({
                "case_id": r["case_id"], "mode": "workflow", "gate": True, "attempt": seen[r["case_id"]],
                "supplemental": False, "outcome": outcome, "passed": r["passed"], "checks": r.get("checks", {}),
                "failures": r.get("failures", []), "info": {}, "llm_calls": r.get("llm_calls"),
                "input_tokens": r.get("input_tokens"), "output_tokens": r.get("output_tokens"),
                "cost_usd": r.get("cost_usd"), "latency_ms": None, "retries": None, "llm_fallbacks": [],
                "ending": None, "loop_calls": None, "cells": [], "run_dir": r.get("run_dir", ""),
                "error": {"class": error.split(":")[0], "message": error} if error else None,
                "_file": f.name, "_supplement_of": None,
            })
    return attempts


def _stats(attempts: list[dict]) -> dict:
    counted = [a for a in attempts if a["outcome"] in COUNTED]
    costs = [a["cost_usd"] for a in attempts if a["outcome"] == "completed" and a.get("cost_usd") is not None]
    return {
        "attempts": len(attempts), "completed": len(counted), "passed": sum(bool(a["passed"]) for a in counted),
        "outages": sum(a["outcome"] == "outage" for a in attempts),
        "stopped": sum(a["outcome"] == "stopped" for a in attempts),
        "failures": sum(a["outcome"] == "failure" for a in attempts),
        "grounding_failures": sum(a.get("checks", {}).get("grounding_and_citations") is False for a in counted),
        "mean_cost_usd": statistics.mean(costs) if costs else None,
        "cost_runs": len(costs),
        "failed_attempts_cost_usd": sum(a.get("cost_usd") or 0.0 for a in attempts if a["outcome"] == "failure"),
    }


def cost_breakdown(attempts: list[dict]) -> dict:
    """Every attempt's estimated cost, by outcome: the campaign's total spend, partial attempts included."""
    by: dict[str, float] = defaultdict(float)
    for a in attempts:
        by[a["outcome"]] += a.get("cost_usd") or 0.0
    return {"total_usd": sum(by.values()), **{f"{k}_usd": v for k, v in sorted(by.items())}}


def gate(reference: list[dict], agent: list[dict], gate_cases: set[str] | None) -> dict:
    """The decision rule of PHASE-2 §7, measured as §10.2 defines it.

    - reference: the workflow's official runs (baseline v2), gate cases only;
    - agent: the agent's runs on the same cases, outages and evaluation stops excluded;
    - accuracy: agent pass rate >= reference pass rate;
    - grounding: no more runs with unmatched numbers, dates or citations than the reference;
    - cost: agent mean estimated cost per completed run <= 3 x the reference mean. "Completed"
      means the run finished; a failed attempt is in the accuracy denominator (as not passed)
      but not in the cost mean, and its cost is reported separately.
    """
    def pick(attempts, mode):
        return [a for a in attempts if a["mode"] == mode and a.get("gate", True)
                and (gate_cases is None or a["case_id"] in gate_cases)]

    ref, ag = _stats(pick(reference, "workflow")), _stats(pick(agent, "agent"))
    ref["cost_limit_usd"] = COST_FACTOR * ref["mean_cost_usd"] if ref["mean_cost_usd"] is not None else None

    def rate(s):
        return s["passed"] / s["completed"] if s["completed"] else None

    accuracy = {"agent_rate": rate(ag), "reference_rate": rate(ref),
                "pass": rate(ag) is not None and rate(ref) is not None and rate(ag) >= rate(ref)}
    grounding = {"agent": ag["grounding_failures"], "reference": ref["grounding_failures"],
                 "pass": ag["completed"] > 0 and ag["grounding_failures"] <= ref["grounding_failures"]}
    cost = {"mean_usd": ag["mean_cost_usd"], "limit_usd": ref["cost_limit_usd"],
            "ratio": (ag["mean_cost_usd"] / ref["mean_cost_usd"]) if ag["mean_cost_usd"] and ref["mean_cost_usd"] else None,
            "pass": ag["mean_cost_usd"] is not None and ref["cost_limit_usd"] is not None
                    and ag["mean_cost_usd"] <= ref["cost_limit_usd"]}
    per_case = defaultdict(int)
    for a in pick(agent, "agent"):
        if a["outcome"] in COUNTED:
            per_case[a["case_id"]] += 1
    cases = gate_cases if gate_cases is not None else {a["case_id"] for a in pick(reference, "workflow")}
    insufficient = sorted(c for c in cases if per_case.get(c, 0) < 2)
    # Whether each criterion had any evidence. Display only: the verdict below is computed as before.
    accuracy["evaluable"] = grounding["evaluable"] = ag["completed"] > 0
    cost["evaluable"] = ag["cost_runs"] > 0
    if ag["completed"] == 0:
        verdict = "NOT EVALUATED"      # nothing measured is not the same as failing
    else:
        verdict = "PASS" if accuracy["pass"] and grounding["pass"] and cost["pass"] else "FAIL"
    return {"reference": ref, "agent": ag, "accuracy": accuracy, "grounding": grounding, "cost": cost,
            "verdict": verdict, "insufficient_cases": insufficient}


def _result(criterion: dict) -> str:
    """PASS or FAIL when there was evidence; NOT EVALUATED when there was none to judge."""
    if not criterion.get("evaluable", True):
        return "NOT EVALUATED"
    return "PASS" if criterion["pass"] else "FAIL"


def _sample(n: int) -> str:
    return "full" if n >= 3 else (f"reduced sample ({n} completed)" if n == 2 else f"insufficient ({n} completed)")


def _money(x) -> str:
    return "—" if x is None else f"${x:.4f}"


def _mode_table(attempts: list[dict], mode: str) -> list[str]:
    rows = [a for a in attempts if a["mode"] == mode]
    if not rows:
        return []
    out = [f"## {mode.capitalize()}", "",
           "| Case | Attempts | Completed | Outages | Failures | Stopped | Passed | LLM calls (mean) | "
           "Loop calls (mean) | Tokens in / out (mean) | Cost (mean) | Latency s (median) | Retries | Sample |",
           "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|"]
    by_case = defaultdict(list)
    for a in rows:
        by_case[a["case_id"]].append(a)
    for case, runs in sorted(by_case.items()):
        s = _stats(runs)
        counted = [a for a in runs if a["outcome"] in COUNTED]
        def mean(key):
            xs = [a[key] for a in counted if a.get(key) is not None]
            return statistics.mean(xs) if xs else None
        lat = [a["latency_ms"] / 1000 for a in counted if a.get("latency_ms") is not None]
        calls, loops, tin, tout = mean("llm_calls"), mean("loop_calls"), mean("input_tokens"), mean("output_tokens")
        supplemental = sum(bool(a.get("supplemental")) for a in runs)
        sample = _sample(s["completed"]) + (f" · {supplemental} supplemental" if supplemental else "")
        gate_note = "" if all(a.get("gate", True) for a in runs) else " (outside the gate)"
        out.append(
            f"| {case}{gate_note} | {s['attempts']} | {sum(a['outcome'] == 'completed' for a in runs)} | "
            f"{s['outages']} | {s['failures']} | {s['stopped']} | {s['passed']}/{s['completed']} | "
            f"{'—' if calls is None else f'{calls:.1f}'} | {'—' if loops is None else f'{loops:.1f}'} | "
            f"{'—' if tin is None else f'{tin:,.0f} / {tout:,.0f}'} | {_money(s['mean_cost_usd'])} | "
            f"{'—' if not lat else f'{statistics.median(lat):.0f}'} | "
            f"{sum(a.get('retries') or 0 for a in runs)} | {sample} |")
    if mode == "agent":
        endings = defaultdict(int)
        for a in rows:
            endings[a.get("ending") or "(did not finish)"] += 1
        same_turn = [a["data_tools_same_turn"] for a in rows if a.get("data_tools_same_turn") is not None]
        classify = sum("classify" in (a.get("steps") or []) for a in rows)
        out += ["", "Endings: " + ", ".join(f"{k} {v}" for k, v in sorted(endings.items())) + ". "
                f"Both data tools in one turn: {sum(same_turn)}/{len(same_turn)} runs. "
                f"Runs with a classification call: {classify}."]
    return out + [""]


def _provenance(attempts: list[dict]) -> list[str]:
    """The same (company, metric or formula, year) must have the same value and filing in both modes."""
    seen: dict[tuple, dict[str, tuple]] = defaultdict(dict)
    for a in attempts:
        for company, name, fy, value, accession in a.get("cells") or []:
            seen[(a["case_id"], company, name, fy)].setdefault(a["mode"], (value, accession))
    diffs = [(k, v) for k, v in sorted(seen.items(), key=lambda kv: str(kv[0]))
             if len(v) == 2 and v["workflow"] != v["agent"]]
    compared = sum(len(v) == 2 for v in seen.values())
    out = ["## Provenance: the same cell in both modes (informational; any difference is a defect)", "",
           f"Cells compared: {compared}. Provenance differences: {len(diffs)}."]
    for (case, company, name, fy), v in diffs:
        out.append(f"- {case}: {company} {name} FY{fy}: workflow {v['workflow'][0]} ({v['workflow'][1]}) "
                   f"vs agent {v['agent'][0]} ({v['agent'][1]})")
    return out + [""]


def _coverage(attempts: list[dict]) -> list[str]:
    out = ["## Requested versus shown (informational; the score keeps the literal rule)", ""]
    lines = []
    for a in attempts:
        info = a.get("info") or {}
        for kind in ("metrics", "formulas"):
            asked = info.get(f"requested_{kind}_missing") or []
            shown = set(info.get(f"shown_{kind}_missing") or [])
            differently = [x for x in asked if x not in shown]
            if differently:
                lines.append(f"- {a['case_id']} ({a['mode']}, attempt {a['attempt']}): not requested, "
                             f"asked differently, shown in the data: {', '.join(differently)}")
            if shown:
                lines.append(f"- {a['case_id']} ({a['mode']}, attempt {a['attempt']}): required {kind} missing from "
                             f"the data too: {', '.join(sorted(shown))}")
    return out + (lines or ["None."]) + [""]


def _problems(attempts: list[dict]) -> list[str]:
    out = ["## Failed, interrupted and outage attempts, and llm_fallback events", ""]
    for a in attempts:
        if a["outcome"] == "completed" and a["passed"] and not a.get("llm_fallbacks"):
            continue
        run = re.split(r"[/]", (a.get("run_dir") or "").replace(chr(92), "/"))[-1]
        tag = f"{a['case_id']} · {a['mode']} · attempt {a['attempt']}" + (" · supplemental" if a.get("supplemental") else "")
        if a["outcome"] == "completed" and not a["passed"]:
            out.append(f"- **{tag}** (`{run}`): failed checks: {'; '.join(a['failures'])}")
        elif a["outcome"] != "completed":
            e = a.get("error") or {}
            detail = f"{e.get('class')}: {e.get('message', '')[:300]}"
            if e.get("status"):
                detail += f" (HTTP {e['status']})"
            if e.get("body"):
                detail += f" body: {e['body'][:300]}"
            out.append(f"- **{tag}** (`{run}`): {a['outcome']}: {detail}")
        if a.get("llm_fallbacks"):
            out.append(f"- **{tag}** (`{run}`): llm_fallback: {'; '.join(a['llm_fallbacks'])}. "
                       "Cost counted; not like for like until reviewed.")
    return out + ([] if len(out) > 2 else ["None."]) + [""]


def campaign_report(result_files: list[Path], *, baseline: Path = BASELINE_V2) -> str:
    attempts = load_attempts(result_files)
    reference = load_attempts([baseline])
    gate_cases = {a["case_id"] for a in reference}
    out = ["# Eval report: workflow and agent", ""]
    for f in result_files:
        data = json.loads(f.read_text(encoding="utf-8"))
        camp = data.get("campaign") or {}
        supplement = camp.get("supplement")
        out.append(f"- {f.name}: model {data.get('model')}, commit {data.get('git_sha')}, evaluator "
                   f"{data.get('evaluator_version', 'not recorded')}, estimated cost "
                   f"{_money(data.get('estimated_cost_usd'))}, stopped: {data.get('stopped_reason') or 'no'}"
                   + (f"; supplemental to {supplement['parent']} ({supplement.get('reason')})" if supplement else ""))
    out += [f"- Reference: {baseline.name} (baseline v2, the official Phase 1 reference)", ""]
    out += _mode_table(attempts, "workflow") + _mode_table(attempts, "agent")

    g = gate(reference, attempts, gate_cases)
    ref, ag = g["reference"], g["agent"]
    out += ["## Acceptance criteria (PHASE-2 §7, §10.2)", "",
            f"Gate cases: the {len(gate_cases)} cases of baseline v2. Counted runs: completed or failed; "
            "provider outages and evaluation stops are excluded and reported above.", "",
            "| Criterion | Agent | Reference (baseline v2) | Result |", "|---|---|---|---|",
            f"| Accuracy: pass rate at least the workflow's | {ag['passed']}/{ag['completed']} | "
            f"{ref['passed']}/{ref['completed']} | {_result(g['accuracy'])} |",
            f"| Grounding: no added runs with unmatched numbers, dates or citations | {ag['grounding_failures']} | "
            f"{ref['grounding_failures']} | {_result(g['grounding'])} |",
            f"| Cost: mean per completed run at most {COST_FACTOR:g}x ({ag['cost_runs']} completed runs) | "
            f"{_money(ag['mean_cost_usd'])}"
            f"{'' if g['cost']['ratio'] is None else f' ({g['cost']['ratio']:.2f}x)'} | {_money(ref['mean_cost_usd'])}, "
            f"limit {_money(ref['cost_limit_usd'])} | {_result(g['cost'])} |",
            "", f"**Verdict: {g['verdict']}**"
            + (f" (provisional: fewer than 2 counted agent runs for {', '.join(g['insufficient_cases'])})"
               if g["insufficient_cases"] and g["verdict"] != "NOT EVALUATED" else "")
            + (" (no counted agent run on a gate case)" if g["verdict"] == "NOT EVALUATED" else ""), ""]
    spend = cost_breakdown(attempts)
    out += ["Costs, kept apart (estimated, list prices):",
            f"- Gate cost: agent mean per completed gate-case run: {_money(ag['mean_cost_usd'])} "
            f"over {ag['cost_runs']} runs.",
            f"- Failed attempts (gate cases, agent): {ag['failures']} attempts, "
            f"{_money(ag['failed_attempts_cost_usd'])} in total; counted as not passed, not in the gate mean.",
            "- Campaign cost, every attempt of every mode and case: " + _money(spend["total_usd"]) + " ("
            + ", ".join(f"{k[:-4]} {_money(v)}" for k, v in spend.items() if k != "total_usd") + ").", ""]
    same_day = _stats([a for a in attempts if a["mode"] == "workflow" and a.get("gate", True)
                       and a["case_id"] in gate_cases])
    if same_day["completed"] and ag["mean_cost_usd"] and same_day["mean_cost_usd"]:
        out += [f"Same-session workflow (informational, not the reference): {same_day['passed']}/{same_day['completed']} "
                f"passed, mean {_money(same_day['mean_cost_usd'])}; agent / same-session workflow = "
                f"{ag['mean_cost_usd'] / same_day['mean_cost_usd']:.2f}x.", ""]
    ref_case = defaultdict(list)
    for a in reference:
        if a["outcome"] in COUNTED and a.get("cost_usd") is not None:
            ref_case[a["case_id"]].append(a["cost_usd"])
    ag_case = defaultdict(list)
    for a in attempts:
        if a["mode"] == "agent" and a["outcome"] in COUNTED and a.get("cost_usd") is not None:
            ag_case[a["case_id"]].append(a["cost_usd"])
    if ag_case:
        out += ["| Case | Agent mean | Baseline v2 mean | Ratio |", "|---|---:|---:|---:|"]
        for case in sorted(ag_case):
            base = statistics.mean(ref_case[case]) if ref_case.get(case) else None
            mean = statistics.mean(ag_case[case])
            out.append(f"| {case} | {_money(mean)} | {_money(base)} | "
                       f"{'—' if not base else f'{mean / base:.2f}x'} |")
        out.append("")
    out += _coverage([a for a in attempts if a["mode"] == "agent"]) + _provenance(attempts) + _problems(attempts)
    return "\n".join(out)


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("results", nargs="+", type=Path)
    parser.add_argument("--runs", type=Path, default=Path("runs"))
    parser.add_argument("--baseline", type=Path, default=BASELINE_V2,
                        help="the official workflow reference for the acceptance criteria (default: baseline v2)")
    args = parser.parse_args()
    campaigns = [f for f in args.results if "attempts" in json.loads(f.read_text(encoding="utf-8"))]
    if campaigns:
        print(campaign_report(args.results, baseline=args.baseline))
    else:   # result files written before step 6: the report exactly as before
        print(summarize(args.results, args.runs))
    return 0


if __name__ == "__main__":
    sys.exit(main())
