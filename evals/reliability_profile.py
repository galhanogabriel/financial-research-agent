"""Reliability profile of recorded runs, offline: `uv run python evals/reliability_profile.py`.

Reads only the saved traces (`runs/*/trace.jsonl`) and, to say which evaluation a run belonged
to, the names in `evals/results/*.json`. No model call, no network, writes nothing: the profile
is printed as Markdown. Used for docs/reviews/RELIABILITY-PROFILE-2026-11.md (Milestone V, S2).

What the traces record, and therefore what this can measure: retry events (host, reason,
planned delay), each LLM call's client-side latency, the run's elapsed time at its last event,
the number of LLM calls and the cost estimated at run time from the pricing table. They do not
record HTTP status codes, the cause of an unfinished run, or wall-clock dates (the date comes
from the run folder's name).

The input fingerprint is a sha256 over the sorted run-folder names and the sha256 of each
trace file, so a later run can show it profiled exactly the same sample.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).parent


@dataclass
class RunSummary:
    folder: str
    mode: str                     # "workflow", "agent", "chat" or "not recorded"
    started: bool                 # has a run_start event
    finished: bool                # has a run_end event
    elapsed_s: float              # time of the last event
    llm_latencies_s: list[float] = field(default_factory=list)
    retries: list[dict] = field(default_factory=list)   # {"host", "reason", "delay_s"}
    data_gets: list[tuple[str, str]] = field(default_factory=list)   # (cache "hit"/"miss", HTTP status) per http_get
    llm_calls: int | None = None
    cost_usd: float | None = None


def read_trace(run_dir: Path) -> RunSummary:
    events = [json.loads(line) for line in (run_dir / "trace.jsonl").read_text(encoding="utf-8").splitlines()
              if line.strip()]
    start = next((e for e in events if e.get("event") == "run_start"), None)
    end = [e for e in events if e.get("event") == "run_end"]
    if start is None:
        mode = "not recorded"
    elif start.get("chat"):
        mode = "chat"
    else:
        mode = start.get("mode") or "not recorded"
    summary = RunSummary(
        folder=run_dir.name,
        mode=mode,
        started=start is not None,
        finished=bool(end),
        elapsed_s=max((e.get("t_ms") or 0 for e in events), default=0) / 1000,
    )
    for e in events:
        if e.get("event") == "retry":
            summary.retries.append({"host": urlparse(str(e.get("url", ""))).hostname or "unknown",
                                    "reason": e.get("reason") or "unknown", "delay_s": e.get("delay_s") or 0.0})
        elif e.get("event") == "http_get":
            summary.data_gets.append((str(e.get("cache") or "unknown"), str(e.get("status") or "-")))
        elif e.get("event") == "llm_call" and e.get("latency_ms") is not None:
            summary.llm_latencies_s.append(e["latency_ms"] / 1000)
    if end:
        summary.llm_calls = end[-1].get("llm_calls")
        summary.cost_usd = end[-1].get("cost_usd")
    return summary


def run_dirs(runs: Path) -> list[Path]:
    return sorted(p for p in runs.iterdir() if (p / "trace.jsonl").is_file())


def fingerprint(dirs: list[Path]) -> str:
    digest = hashlib.sha256()
    for d in dirs:
        digest.update(d.name.encode("utf-8") + b"\0")
        digest.update(hashlib.sha256((d / "trace.jsonl").read_bytes()).hexdigest().encode("ascii") + b"\n")
    return digest.hexdigest()


def evaluation_of(results: Path) -> dict[str, str]:
    """Run folder name -> the result file that mentions it (the first, in name order)."""
    owner: dict[str, str] = {}
    if not results.is_dir():
        return owner
    for path in sorted(results.glob("*.json")):
        text = path.read_text(encoding="utf-8")
        owner.update({name: path.name for name in _folder_names(text) if name not in owner})
    return owner


def recorded_errors(results: Path) -> dict[str, str]:
    """Run folder name -> the final error an evaluation file recorded for it (traces do not record it)."""
    found: dict[str, str] = {}
    if not results.is_dir():
        return found

    def walk(node) -> None:
        if isinstance(node, dict):
            run_dir = node.get("run_dir")
            if isinstance(run_dir, str) and (node.get("error") or node.get("outcome") in ("outage", "error")):
                name = run_dir.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
                found.setdefault(name, _describe_error(node))
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    for path in sorted(results.glob("*.json")):
        walk(json.loads(path.read_text(encoding="utf-8")))
    return found


def _describe_error(record: dict) -> str:
    error = record.get("error")
    if isinstance(error, dict):
        status = error.get("status")
        return f"{error.get('class')} (HTTP {status})" if status else str(error.get("class"))
    if isinstance(error, str):
        head, _, rest = error.partition(": ")
        status = rest.split()[1] if rest.startswith("HTTP ") and len(rest.split()) > 1 else None
        return f"{head} (HTTP {status})" if status else head
    return " / ".join(str(record[k]) for k in ("outcome", "category") if record.get(k))


def _folder_names(text: str) -> set[str]:
    # Run folders are named YYYYMMDD-HHMMSS-<slug>; result files store them as strings or path tails.
    names: set[str] = set()
    for piece in text.replace("\\\\", "/").replace("\\", "/").split('"'):
        tail = piece.rstrip("/").rsplit("/", 1)[-1]
        if len(tail) > 16 and tail[:8].isdigit() and tail[8] == "-" and tail[9:15].isdigit() and tail[15] == "-":
            names.add(tail)
    return names


def quantile(values: list[float], p: int) -> float:
    """p-th percentile, statistics.quantiles(n=100) (exclusive method); one value is its own percentile."""
    if len(values) < 2:
        return values[0] if values else 0.0
    return statistics.quantiles(values, n=100)[p - 1]


def profile(summaries: list[RunSummary], owners: dict[str, str], errors: dict[str, str] | None = None) -> dict:
    errors = errors or {}
    finished = [s for s in summaries if s.finished]
    retries = [r for s in summaries for r in s.retries]
    latencies = [x for s in summaries for x in s.llm_latencies_s]
    costs = [s.cost_usd for s in finished if s.cost_usd is not None]
    calls = [s.llm_calls for s in finished if s.llm_calls is not None]
    groups: dict[str, list[RunSummary]] = {}
    for s in summaries:
        groups.setdefault(owners.get(s.folder, "not in a recorded evaluation"), []).append(s)
    by_mode: dict[str, list[RunSummary]] = {}
    for s in summaries:
        by_mode.setdefault(s.mode, []).append(s)
    dates = sorted(s.folder[:8] for s in summaries)
    return {
        "runs": len(summaries),
        "with_run_start": sum(s.started for s in summaries),
        "finished": len(finished),
        "unfinished": len(summaries) - len(finished),
        "first_date": dates[0] if dates else None,
        "last_date": dates[-1] if dates else None,
        "retries": len(retries),
        "retries_by_host": dict(Counter(r["host"] for r in retries).most_common()),
        "retries_by_reason": dict(Counter(r["reason"] for r in retries).most_common()),
        "runs_with_retry": sum(bool(s.retries) for s in summaries),
        "data_gets_cache_hits": sum(c == "hit" for s in summaries for c, _ in s.data_gets),
        "data_gets_network_by_status": dict(Counter(st for s in summaries for c, st in s.data_gets
                                                    if c != "hit").most_common()),
        "planned_backoff_s": sum(r["delay_s"] for r in retries),
        "llm_calls_timed": len(latencies),
        "llm_latency_s": _spread(latencies),
        "finished_elapsed_s": _spread([s.elapsed_s for s in finished]),
        "finished_cost_usd": _spread(costs),
        "llm_calls_per_finished_run": {"median": statistics.median(calls) if calls else None,
                                       "max": max(calls) if calls else None},
        "by_mode": {m: _group(g) for m, g in sorted(by_mode.items())},
        "by_evaluation": {k: _group(g) for k, g in sorted(groups.items())},
        "unfinished_runs": [{"folder": s.folder, "mode": s.mode, "run_start": s.started, "retries": len(s.retries),
                             "reasons": dict(Counter(r["reason"] for r in s.retries)),
                             "recorded_error": errors.get(s.folder)}
                            for s in summaries if not s.finished],
    }


def _spread(values: list[float]) -> dict:
    if not values:
        return {"n": 0, "median": None, "p90": None, "max": None}
    return {"n": len(values), "median": statistics.median(values), "p90": quantile(values, 90), "max": max(values)}


def _group(runs: list[RunSummary]) -> dict:
    return {"runs": len(runs), "finished": sum(s.finished for s in runs),
            "runs_with_retry": sum(bool(s.retries) for s in runs), "retries": sum(len(s.retries) for s in runs)}


def render(p: dict, fp: str) -> str:
    def num(x, fmt):
        return "n/a" if x is None else format(x, fmt)

    lines = [
        "# Reliability profile of recorded runs",
        "",
        f"Input: {p['runs']} run folders with a trace, {p['first_date']} to {p['last_date']} (from folder names).",
        f"Input fingerprint (sha256): `{fp}`",
        "",
        "| Measure | Value |",
        "|---|---|",
        f"| Runs with a `run_start` event | {p['with_run_start']} |",
        f"| Finished runs (`run_end` present) | {p['finished']} |",
        f"| Unfinished runs (no `run_end`) | {p['unfinished']} |",
        f"| Retries, total | {p['retries']} |",
        f"| Retries by host | {_pairs(p['retries_by_host'])} |",
        f"| Retries by reason | {_pairs(p['retries_by_reason'])} |",
        f"| Runs with at least one retry | {p['runs_with_retry']} of {p['runs']} |",
        f"| Planned backoff, total | {p['planned_backoff_s']:.0f} s |",
        f"| Data requests (`http_get`) served from cache | {p['data_gets_cache_hits']} |",
        f"| Data requests sent over the network, by status | {_pairs(p['data_gets_network_by_status'])} |",
    ]
    for label, key, fmt, unit in (("LLM call latency", "llm_latency_s", ".1f", " s"),
                                  ("Elapsed time, finished runs", "finished_elapsed_s", ".1f", " s"),
                                  ("Estimated cost, finished runs", "finished_cost_usd", ".5f", "")):
        s = p[key]
        prefix = "$" if not unit else ""
        lines.append(f"| {label} (n={s['n']}) | median {prefix}{num(s['median'], fmt)}{unit}, "
                     f"p90 {prefix}{num(s['p90'], fmt)}{unit}, max {prefix}{num(s['max'], fmt)}{unit} |")
    c = p["llm_calls_per_finished_run"]
    lines.append(f"| LLM calls per finished run | median {num(c['median'], 'g')}, max {num(c['max'], 'g')} |")
    for title, key in (("By mode (as recorded in `run_start`)", "by_mode"),
                       ("By evaluation (the result file that lists the run)", "by_evaluation")):
        lines += ["", f"## {title}", "", "| Group | Runs | Finished | Runs with a retry | Retries |",
                  "|---|---|---|---|---|"]
        lines += [f"| {name} | {g['runs']} | {g['finished']} | {g['runs_with_retry']} | {g['retries']} |"
                  for name, g in p[key].items()]
    lines += ["", "## Unfinished runs (no `run_end`)", "",
              "| Run folder | Mode | `run_start` | Retries | Reasons | Final error recorded by an evaluation |",
              "|---|---|---|---|---|---|"]
    lines += [f"| {u['folder']} | {u['mode']} | {'yes' if u['run_start'] else 'no'} | {u['retries']} | "
              f"{_pairs(u['reasons'])} | {u['recorded_error'] or 'not recorded'} |" for u in p["unfinished_runs"]]
    return "\n".join(lines) + "\n"


def _pairs(counts: dict) -> str:
    return ", ".join(f"{k}: {v}" for k, v in counts.items()) or "none"


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", type=Path, default=Path("runs"))
    parser.add_argument("--results", type=Path, default=ROOT / "results")
    args = parser.parse_args(argv)
    if not args.runs.is_dir():
        print(f"No run folder at {args.runs}; recorded runs are local and not in the repository.", file=sys.stderr)
        return 1
    dirs = run_dirs(args.runs)
    summaries = [read_trace(d) for d in dirs]
    p = profile(summaries, evaluation_of(args.results), recorded_errors(args.results))
    print(render(p, fingerprint(dirs)), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
