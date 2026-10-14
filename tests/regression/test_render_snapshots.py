"""Phase 1 pages and traces, frozen before step 5 changed the renderer and the trace formatter.

The golden replays compare data, sources, validation and call counts, not the Markdown. These
snapshots pin the Markdown of workflow mode: each scenario is rendered by today's code and must
equal, byte for byte, the page the unchanged Step 4 code (`c7acf18`) produced. Only the
"Generated" timestamp is normalised; it is a clock reading.

The snapshots were written once, from `c7acf18`, by `write_snapshots()`. If one differs,
investigate: never regenerate a snapshot to make this test pass without the owner's approval.

The trace fixtures are two real Phase 1 traces from the owner's runs (public SEC data and
token counts only), with their `fra trace` output as printed by the Step 4 formatter.
"""

import re
from pathlib import Path

import pytest

from fra.trace import format_trace
from tests.integration.test_workflow import BAD_REPORT, GOOD_REPORT, plan, run

RENDER = Path(__file__).parents[1] / "fixtures" / "render"
TRACES = Path(__file__).parents[1] / "fixtures" / "trace"

REPORT_PT = {
    "title": "Example Corp: receita e rentabilidade",
    "summary": "A receita chegou a US$ 1,80 bilhões no ano fiscal de 2024, com margem líquida de 15,00%.",
    "findings": [{"text": "A receita de 2023 foi reapresentada para US$ 1,45 bilhões.", "source_ids": ["S2"]}],
}
QUESTION = "How did Example Corp's revenue and margin evolve?"

# name -> (answers, lang, question). All are workflow mode.
SCENARIOS = {
    "happy_path": ([plan(), GOOD_REPORT], "en", QUESTION),
    "portuguese": ([plan(), REPORT_PT], "pt", QUESTION),
    "advice": ([plan(is_advice_request=True), GOOD_REPORT], "en", "Should I buy EXMP?"),
    "not_found": ([plan(companies=["XYZQ"])], "en", "What was the revenue of XYZQ?"),
    "ambiguous": ([plan(companies=["Acme"])], "en", "How did Acme's revenue evolve?"),
    "corrected": ([plan(), BAD_REPORT, GOOD_REPORT], "en", QUESTION),
}
# Captured too, but expected to change in exactly one sentence (owner decision D2, step 5).
FOUND_WITHOUT_DATA = ([plan(companies=["ACU"])], "en", "How did Acme United's revenue evolve?")

_GENERATED = re.compile(r"^(- (?:Generated|Gerado em): ).*$", re.MULTILINE)


def normalise(markdown: str) -> str:
    return _GENERATED.sub(r"\g<1><generated>", markdown)


def render(tmp_path, answers, lang, question) -> str:
    result, _ = run(tmp_path, list(answers), lang=lang, question=question)
    return normalise(result.markdown)


def write_snapshots(tmp_path) -> None:   # pragma: no cover - used once, on c7acf18
    for name, scenario in {**SCENARIOS, "found_without_data": FOUND_WITHOUT_DATA}.items():
        (RENDER / f"{name}.md").write_text(render(tmp_path / name, *scenario), encoding="utf-8", newline="\n")
    for trace in TRACES.glob("*.jsonl"):
        trace.with_suffix(".txt").write_text(format_trace_file(trace), encoding="utf-8", newline="\n")


def format_trace_file(path: Path) -> str:
    folder = path.parent / f"_{path.stem}"
    folder.mkdir(exist_ok=True)
    (folder / "trace.jsonl").write_bytes(path.read_bytes())
    try:
        return format_trace(folder)
    finally:
        (folder / "trace.jsonl").unlink()
        folder.rmdir()


@pytest.mark.parametrize("name", SCENARIOS)
def test_workflow_pages_are_unchanged(tmp_path, name):
    expected = (RENDER / f"{name}.md").read_text(encoding="utf-8")
    assert render(tmp_path, *SCENARIOS[name]) == expected


def test_snapshots_hold_what_they_claim():
    pages = {name: (RENDER / f"{name}.md").read_text(encoding="utf-8") for name in SCENARIOS}
    assert "| Revenue | $1.20 billion | $1.45 billion | $1.80 billion |" in pages["happy_path"]
    assert "Este relatório é gerado automaticamente" in pages["portuguese"]
    assert "does not give investment advice" in pages["advice"]
    assert "No company could be identified" in pages["not_found"] + pages["ambiguous"]
    assert "matches several companies" in pages["ambiguous"]
    assert "600 million" not in pages["corrected"] and "✅" in pages["corrected"]
    assert all("<generated>" in page for page in pages.values())


@pytest.mark.parametrize("trace", sorted(p.stem for p in TRACES.glob("*.jsonl")))
def test_historical_traces_print_as_before(trace):
    expected = (TRACES / f"{trace}.txt").read_text(encoding="utf-8")
    assert format_trace_file(TRACES / f"{trace}.jsonl") == expected
