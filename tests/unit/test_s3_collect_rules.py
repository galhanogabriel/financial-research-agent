"""S3 WS2: the collection rules that need no I/O (decisions B and F, revision 4 counts)."""

import copy
import sys
import tomllib
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[2] / "evals" / "pilot" / "s3"))

import collect  # noqa: E402

FROZEN = tomllib.loads(collect.DEFINITION_PATH.read_text(encoding="utf-8"))


def utc(text):
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


# -- the frozen definition -------------------------------------------------------------

def test_the_frozen_definition_loads_and_yields_exactly_the_11_real_ciks():
    targets = collect.select_targets(collect.load_definition(collect.DEFINITION_PATH))
    assert [(t.key, t.cik) for t in targets] == [
        ("apple", 320193), ("jpmorgan", 19617), ("progressive", 80661), ("realty_income", 726728),
        ("duke_energy", 1326160), ("target", 27419), ("chevron", 93410), ("general_electric", 40545),
        ("boeing", 12927), ("rivian", 1874178), ("shell", 1306965),
    ]
    assert all(t.url == f"https://data.sec.gov/api/xbrl/companyfacts/CIK{t.cik:010d}.json" for t in targets)
    assert "CIK0000000000" not in {t.url for t in targets}
    assert collect.MAX_RETRIES == 3 and len(targets) * (1 + collect.MAX_RETRIES) == 44


def test_the_pinned_hash_matches_the_ws1_test():
    ws1_test = (Path(__file__).parent / "test_s3_pilot_definition.py").read_text(encoding="utf-8")
    assert f'DEFINITION_V1_SHA256 = "{collect.DEFINITION_SHA256}"' in ws1_test


def test_a_modified_definition_is_refused_by_hash(tmp_path):
    copy_path = tmp_path / "definition-v1.toml"
    copy_path.write_bytes(collect.DEFINITION_PATH.read_bytes() + b"\n# edited\n")
    with pytest.raises(collect.Refused, match="hash mismatch"):
        collect.load_definition(copy_path)


def test_a_derived_small_cap_definition_is_refused(tmp_path):
    derived = tmp_path / "definition-v1-utmd.toml"
    derived.write_bytes(collect.DEFINITION_PATH.read_bytes())
    with pytest.raises(collect.Refused, match="derived definitions"):
        collect.load_definition(derived)


def _without(predicate):
    data = copy.deepcopy(FROZEN)
    data["company"] = [c for c in data["company"] if not predicate(c)]
    return data


@pytest.mark.parametrize(
    "definition, message",
    [
        (_without(lambda c: c["key"] == "shell"), "exactly 11 real CIKs"),
        (_without(lambda c: c["key"] == "small_cap_slot"), "exactly one small_cap_slot"),
        ({"company": FROZEN["company"] + [dict(FROZEN["company"][0], key="extra", cik=1)]}, "exactly 11 real CIKs"),
        ({"company": FROZEN["company"] + [dict(FROZEN["company"][10])]}, "exactly one small_cap_slot"),
    ],
)
def test_a_changed_company_list_is_refused_with_its_cause(definition, message):
    with pytest.raises(collect.Refused, match=message):
        collect.select_targets(definition)


# -- the as-of window (decision B) -----------------------------------------------------

@pytest.mark.parametrize(
    "day, start, end",
    [
        ("2026-12-03", "2026-12-03T05:00:00Z", "2026-12-04T05:00:00Z"),  # standard time: 24 h
        ("2026-03-08", "2026-03-08T05:00:00Z", "2026-03-09T04:00:00Z"),  # spring forward: 23 h
        ("2026-11-01", "2026-11-01T04:00:00Z", "2026-11-02T05:00:00Z"),  # fall back: 25 h
    ],
)
def test_valid_windows_are_accepted_exactly_as_supplied(day, start, end):
    window = collect.parse_window(day, start, end)
    assert window.describe() == {"date": day, "utc_start": start, "utc_end": end}


@pytest.mark.parametrize(
    "day, start, end, message",
    [
        ("2026-12-03", "2026-12-03T05:00:00", "2026-12-04T05:00:00Z", "UTC timestamp"),
        ("2026-12-03", "2026-12-03T05:00:00+00:00", "2026-12-04T05:00:00Z", "UTC timestamp"),
        ("2026-12-03", "2026-12-03T05:00:00Z", "2026-12-04T05:00:00z", "UTC timestamp"),
        ("2026-12-03", "2026-12-04T05:00:00Z", "2026-12-03T05:00:00Z", "earlier than its end"),
        ("2026-12-03", "2026-12-03T05:00:00Z", "2026-12-03T05:00:00Z", "earlier than its end"),
        ("2026-12-03", "2026-12-03T05:00:00Z", "2026-12-04T07:00:00Z", "exactly 23, 24 or 25 hours"),
        ("2026-12-03", "2026-12-03T05:00:00Z", "2026-12-04T05:00:01Z", "exactly 23, 24 or 25 hours"),
        ("2026-12-03", "2026-12-03T05:00:00Z", "2026-12-04T03:00:00Z", "exactly 23, 24 or 25 hours"),
        ("2026-12-04", "2026-12-03T05:00:00Z", "2026-12-04T05:00:00Z", "must equal the as-of date"),
        ("2026-12-3", "2026-12-03T05:00:00Z", "2026-12-04T05:00:00Z", "YYYY-MM-DD"),
        ("2026-02-30", "2026-02-30T05:00:00Z", "2026-03-01T05:00:00Z", "not a valid date"),
        ("2026-12-03", "2026-12-03T25:00:00Z", "2026-12-04T05:00:00Z", "not a valid date and time"),
    ],
)
def test_invalid_windows_are_refused(day, start, end, message):
    with pytest.raises(collect.Refused, match=message):
        collect.parse_window(day, start, end)


def test_the_window_includes_its_start_and_excludes_its_end():
    window = collect.parse_window("2026-12-03", "2026-12-03T05:00:00Z", "2026-12-04T05:00:00Z")
    collect.require_inside(window, utc("2026-12-03T05:00:00Z"), "test")
    collect.require_inside(window, utc("2026-12-04T04:59:59Z"), "test")
    for outside in ("2026-12-03T04:59:59Z", "2026-12-04T05:00:00Z", "2026-12-05T00:00:00Z"):
        with pytest.raises(collect.Refused, match="outside the as-of window"):
            collect.require_inside(window, utc(outside), "test")


def test_a_naive_clock_is_refused():
    window = collect.parse_window("2026-12-03", "2026-12-03T05:00:00Z", "2026-12-04T05:00:00Z")
    with pytest.raises(collect.Refused, match="time-zone-aware"):
        collect.require_inside(window, datetime(2026, 12, 3, 12), "test")


# -- git retention (decision A) ----------------------------------------------------------

@pytest.mark.parametrize(
    "path, ignored",
    [
        ("evals/pilot/s3/runs/d7a-20261203T120000Z/raw/CIK0000320193.sealed", True),
        ("evals/pilot/s3/runs/.staging-d7a-20261203T120000Z/manifest.json", True),
        ("evals/pilot/s3/pilot.key", True),
        ("evals/pilot/s3/runs/d7a-20261203T120000Z/manifest.json", False),
        ("evals/pilot/s3/runs/d7a-20261203T120000Z/extraction.sealed", False),
        ("evals/pilot/s3/runs/d7a-20261203T120000Z/inventory.sealed", False),
        ("runs/20261016-161232/report.json", True),  # the root rule for local FRA runs still applies
    ],
)
def test_git_ignores_raw_files_staging_and_keys_but_not_the_committed_evidence(path, ignored):
    import subprocess

    result = subprocess.run(["git", "check-ignore", "-q", "--no-index", path], cwd=collect.PROJECT_ROOT)
    assert result.returncode in (0, 1)
    assert (result.returncode == 0) is ignored


# -- the taxonomy inventory ------------------------------------------------------------

def test_inventory_counts_rows_per_concept_and_unit():
    facts = {"facts": {"us-gaap": {"Assets": {"units": {"USD": [{}, {}]}}}, "dei": {"X": {"units": {"shares": [{}]}}}}}
    assert collect.taxonomy_inventory(facts) == {"dei": {"X": {"shares": 1}}, "us-gaap": {"Assets": {"USD": 2}}}
    assert collect.taxonomy_inventory({}) == {}
