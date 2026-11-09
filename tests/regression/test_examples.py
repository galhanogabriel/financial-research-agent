"""The recorded examples in examples/ stay consistent with today's code and free of local data.

The examples are copies of real run folders (see examples/SOURCES.md). They are not replayed:
these tests check that each printed timeline still equals what `fra trace` prints, that no file
contains an email address, an API-key shape, an absolute local path or a User-Agent string, and
that the index and the provenance file cover every example. The patterns are generic on purpose:
checks against the owner's real values are run locally, never committed.
"""

import re
from pathlib import Path

import pytest

from fra.trace import format_trace

EXAMPLES = Path(__file__).parents[2] / "examples"
RUNS = sorted(p.parent for p in EXAMPLES.glob("**/trace.jsonl"))
IDS = [p.relative_to(EXAMPLES).as_posix() for p in RUNS]

URL = re.compile(r"https?://\S+")
LEAKS = {
    "email address": re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    "API-key shape": re.compile(r"AIza[0-9A-Za-z_-]{30,}|\bsk-[A-Za-z0-9_-]{16,}|\bBearer\s+\S{8,}"),
    "absolute local path": re.compile(r"\b[A-Za-z]:[\\/]|(?<![\w.])/(?:home|Users|root|mnt)/"),
    "User-Agent": re.compile(r"user[-_ ]?agent", re.IGNORECASE),
}


def test_index_and_provenance_cover_every_example():
    examples = sorted(p.name for p in EXAMPLES.iterdir() if p.is_dir())
    assert len(examples) == 5 and len(RUNS) == 6  # example 05 has one run folder per chat turn
    index = (EXAMPLES / "README.md").read_text(encoding="utf-8")
    sources = (EXAMPLES / "SOURCES.md").read_text(encoding="utf-8")
    for name in examples:
        assert f"]({name}/)" in index, name
    for run in IDS:
        assert f"| `{run}/` |" in sources, run
        for f in sorted((EXAMPLES / run).glob("*")):
            if f.name not in ("trace.txt", "README.md"):
                assert f"| `{run}/{f.name}` |" in sources, f"{run}/{f.name}"


@pytest.mark.parametrize("run_dir", RUNS, ids=IDS)
def test_printed_trace_equals_fra_trace_output(run_dir):
    assert (run_dir / "trace.txt").read_text(encoding="utf-8") == format_trace(run_dir) + "\n"


def leaks(files: list[Path], patterns: dict[str, re.Pattern[str]]) -> list[str]:
    found = []
    for f in files:
        text = URL.sub("", f.read_text(encoding="utf-8"))
        found += [f"{f.relative_to(EXAMPLES).as_posix()}: {what}" for what, p in patterns.items() if p.search(text)]
    return found


@pytest.mark.parametrize("run_dir", RUNS, ids=IDS)
def test_run_files_contain_no_local_data(run_dir):
    assert leaks(sorted(f for f in run_dir.iterdir() if f.is_file()), LEAKS) == []


def test_notes_contain_no_local_data():
    """The notes outside the run folders; they name the User-Agent check, so that pattern is skipped."""
    notes = sorted(f for f in EXAMPLES.rglob("*.md") if f.parent not in RUNS)
    assert len(notes) == 4  # README.md, DEMO.md, SOURCES.md, 05-chat-follow-up/README.md
    assert leaks(notes, {k: v for k, v in LEAKS.items() if k != "User-Agent"}) == []
