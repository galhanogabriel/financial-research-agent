"""Replay recorded real runs offline and require identical results.

Each folder in tests/fixtures/golden/ was recorded from a live run the owner checked by
hand (`uv run fra golden record runs/<folder> --name <name>`). If a code change alters any
company, value, indicator, cited filing, validation result or number of LLM calls for
those runs, these tests fail and show exactly what changed.

The first test below checks the golden machinery itself on synthetic data, so it runs
even before any real run has been recorded.
"""

import json
import shutil
from pathlib import Path

import pytest

from fra import golden
from tests.conftest import TICKERS_JSON, build_example_companyfacts
from tests.integration.test_workflow import GOOD_REPORT, plan, run

GOLDEN = golden.golden_dirs(Path(__file__).parents[1] / "fixtures" / "golden")


@pytest.mark.parametrize("golden_dir", GOLDEN, ids=[p.name for p in GOLDEN])
def test_recorded_run_replays_identically(golden_dir):
    case = json.loads((golden_dir / "case.json").read_text(encoding="utf-8"))
    problems = golden.compare(case["expected"], golden.replay(golden_dir))
    assert not problems, "\n".join(problems)


def test_real_golden_runs_are_recorded():
    if not GOLDEN:
        pytest.skip("No golden runs recorded yet — see docs/PROGRESS.md for the three commands.")
    assert len(GOLDEN) >= 3


def test_record_and_replay_machinery(tmp_path):
    """Record a (synthetic) run exactly as `fra golden record` would, then replay it."""
    result, _ = run(tmp_path / "runs", [plan(), GOOD_REPORT])

    def fake_fetch(url):
        if url.endswith("company_tickers.json"):
            return TICKERS_JSON
        facts = build_example_companyfacts()
        facts["facts"]["us-gaap"]["SomeUnusedTag"] = {"units": {"USD": []}}  # must be trimmed away
        return facts

    out = golden.record(result.run_dir, "synthetic_case", fake_fetch, out_root=tmp_path / "golden")
    trimmed = json.loads((out / "companyfacts" / "CIK0001234567.json").read_text())
    assert "SomeUnusedTag" not in trimmed["facts"]["us-gaap"]
    assert set(json.loads((out / "tickers.json").read_text())) == {"4"}  # only rows that could match "EXMP"

    # A deliberate regression: change a recorded value and the comparison must catch it.
    case = json.loads((out / "case.json").read_text())
    case["expected"]["metrics"]["0001234567"]["revenue"]["2024"] = 1.0
    problems = golden.compare(case["expected"], golden.replay(out))
    assert any("metrics differ" in p for p in problems)
    shutil.rmtree(out)


def test_no_company_run_is_recordable(tmp_path):
    result, _ = run(tmp_path / "runs", [plan(companies=[])])
    out = golden.record(result.run_dir, "no_company", lambda url: TICKERS_JSON, out_root=tmp_path / "golden")
    case = json.loads((out / "case.json").read_text())
    assert case["expected"]["llm_calls"] == 1 and case["expected"]["companies"] == []
