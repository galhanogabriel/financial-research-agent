import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[2] / "evals"))
from report import classify_unmatched, summarize  # noqa: E402


def write_run(runs: Path, name: str, events: list[dict]) -> None:
    (runs / name).mkdir(parents=True)
    (runs / name / "trace.jsonl").write_text("\n".join(json.dumps(e) for e in events), encoding="utf-8")


def test_report_breaks_results_down_by_dimension(tmp_path):
    runs = tmp_path / "runs"
    write_run(runs, "r1", [
        {"t_ms": 0, "event": "run_start"},
        {"t_ms": 900, "event": "retry", "url": "x", "attempt": 1, "reason": "SourceUnavailable", "delay_s": 2},
        {"t_ms": 1000, "event": "validation", "attempt": 1, "ok": False,
         "issues": ['Number not found in source data: "30" in summary']},
        {"t_ms": 3000, "event": "validation", "attempt": 2, "ok": True, "issues": []},
    ])
    results = {"model": "m", "git_sha": "abc", "passed": 1, "total": 1, "results": [{
        "case_id": "c1", "passed": True, "checks": {"grounding_and_citations": True}, "failures": [],
        "llm_calls": 3, "cost_usd": 0.003, "run_dir": "C:\\\\x\\\\runs\\\\r1", "error": None}]}
    f = tmp_path / "res.json"
    f.write_text(json.dumps(results), encoding="utf-8")

    text = summarize([f], runs)
    assert "| c1 | 1 | 1/1 | 0 | — | 1/1 | 0/1 | 3.0 | 1 | 3 | 0.0030 |" in text
    assert "| c1 | first draft | integer 1–31 (possible date fragment) | 1 |" in text


def test_classification():
    assert classify_unmatched('Number not found in source data: "12.5 billion" in finding 1') == "other number"
    assert classify_unmatched("Finding 2 cites unknown source(s): S9") == "citation"
