"""evals/reliability_profile.py on synthetic traces: counting, unfinished runs, fingerprint."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[2] / "evals"))
from reliability_profile import (  # noqa: E402
    evaluation_of,
    fingerprint,
    profile,
    read_trace,
    recorded_errors,
    render,
    run_dirs,
)

LLM = "https://llm.example/v1/chat/completions"
SEC = "https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json"


def write_run(runs: Path, name: str, events: list[dict]) -> None:
    folder = runs / name
    folder.mkdir(parents=True)
    (folder / "trace.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")


def finished_run(mode: str, retries: list[tuple[str, str]]) -> list[dict]:
    events = [{"t_ms": 10, "event": "run_start", "question": "q", "lang": "en", "mode": mode}]
    events += [{"t_ms": 20, "event": "retry", "url": url, "attempt": 1, "reason": reason, "delay_s": 2.5}
               for url, reason in retries]
    events += [{"t_ms": 25, "event": "http_get", "url": SEC, "cache": "hit"},
               {"t_ms": 30, "event": "http_get", "url": SEC, "cache": "miss", "status": 200},
               {"t_ms": 3000, "event": "llm_call", "latency_ms": 2000},
               {"t_ms": 4000, "event": "run_end", "llm_calls": 1, "cost_usd": 0.001}]
    return events


def test_retries_are_counted_by_host_and_reason(tmp_path):
    runs = tmp_path / "runs"
    write_run(runs, "20261001-100000-a", finished_run("workflow", [(LLM, "SourceUnavailable"), (LLM, "RequestTimeout")]))
    write_run(runs, "20261002-100000-b", finished_run("agent", [(SEC, "SourceUnavailable")]))
    write_run(runs, "20261003-100000-c", finished_run("agent", []))

    p = profile([read_trace(d) for d in run_dirs(runs)], {})

    assert p["retries"] == 3
    assert p["retries_by_host"] == {"llm.example": 2, "data.sec.gov": 1}
    assert p["retries_by_reason"] == {"SourceUnavailable": 2, "RequestTimeout": 1}
    assert p["runs_with_retry"] == 2
    assert p["planned_backoff_s"] == 7.5
    assert p["data_gets_cache_hits"] == 3 and p["data_gets_network_by_status"] == {"200": 3}
    assert p["by_mode"]["agent"] == {"runs": 2, "finished": 2, "runs_with_retry": 1, "retries": 1}
    assert p["llm_latency_s"]["median"] == 2.0 and p["finished_elapsed_s"]["max"] == 4.0
    assert (p["first_date"], p["last_date"]) == ("20261001", "20261003")


def test_unfinished_runs_and_missing_run_start_are_reported_separately(tmp_path):
    runs = tmp_path / "runs"
    results = tmp_path / "results"
    results.mkdir()
    write_run(runs, "20261001-100000-done", finished_run("workflow", []))
    write_run(runs, "20261001-100100-outage", [
        {"t_ms": 10, "event": "run_start", "question": "q", "lang": "en", "chat": {"turn": 1}},
        *[{"t_ms": 20, "event": "retry", "url": LLM, "attempt": n, "reason": "SourceUnavailable", "delay_s": 2.0}
          for n in (1, 2, 3)],
    ])
    write_run(runs, "20261001-100200-probe", [{"t_ms": 5, "event": "llm_call", "latency_ms": 1000}])
    (runs / "20261001-100300-no-trace").mkdir()  # a folder without a trace is not a run
    write_run(runs, "20261001-100400-old-format", [{"t_ms": 10, "event": "run_start", "question": "q", "lang": "en"}])
    (results / "campaign.json").write_text(json.dumps({"attempts": [{
        "run_dir": "runs\\20261001-100100-outage", "outcome": "outage",
        "error": {"class": "SourceUnavailable", "message": "HTTP 503 from x", "status": 503}}]}), encoding="utf-8")
    (results / "phase1.json").write_text(json.dumps({"results": [{
        "run_dir": "runs\\20261001-100400-old-format", "error": "SourceUnavailable: HTTP 503 from x"}]}),
        encoding="utf-8")

    p = profile([read_trace(d) for d in run_dirs(runs)], evaluation_of(results), recorded_errors(results))

    assert (p["runs"], p["with_run_start"], p["finished"], p["unfinished"]) == (4, 3, 1, 3)
    assert p["finished_cost_usd"]["n"] == 1  # unfinished runs never enter the cost or elapsed-time figures
    assert p["unfinished_runs"] == [
        {"folder": "20261001-100100-outage", "mode": "chat", "run_start": True, "retries": 3,
         "reasons": {"SourceUnavailable": 3}, "recorded_error": "SourceUnavailable (HTTP 503)"},
        {"folder": "20261001-100200-probe", "mode": "not recorded", "run_start": False, "retries": 0, "reasons": {},
         "recorded_error": None},
        {"folder": "20261001-100400-old-format", "mode": "not recorded", "run_start": True, "retries": 0,
         "reasons": {}, "recorded_error": "SourceUnavailable (HTTP 503)"},
    ]
    assert p["by_evaluation"]["campaign.json"]["runs"] == 1
    assert p["by_evaluation"]["not in a recorded evaluation"]["runs"] == 2
    table = render(p, "f" * 64)
    assert "| 20261001-100100-outage | chat | yes | 3 | SourceUnavailable: 3 | SourceUnavailable (HTTP 503) |" in table
    assert "| 20261001-100200-probe | not recorded | no | 0 | none | not recorded |" in table


def test_fingerprint_changes_only_when_the_sample_changes(tmp_path):
    runs = tmp_path / "runs"
    write_run(runs, "20261001-100000-a", finished_run("workflow", []))
    write_run(runs, "20261002-100000-b", finished_run("agent", []))
    first = fingerprint(run_dirs(runs))

    assert fingerprint(run_dirs(runs)) == first
    (runs / "20261002-100000-b" / "trace.jsonl").write_text("{}\n", encoding="utf-8")
    assert fingerprint(run_dirs(runs)) != first
