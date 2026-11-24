"""S3 WS4a: scoring end to end, offline.

A synthetic run is collected with the WS2 collector over `httpx.MockTransport`, a ground
truth and `fy0.csv` are frozen in a temporary git repository, and `score.py score` is run
through its command line. Every figure is synthetic; nothing touches the network.
"""

import csv
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).parents[2] / "evals" / "pilot" / "s3"))

import collect  # noqa: E402
import score  # noqa: E402
import seal  # noqa: E402

from fra.data.edgar.concepts import US_GAAP_CANDIDATES  # noqa: E402
from fra.data.provider import METRICS  # noqa: E402

PLAN = score.load_plan()
HEADER = PLAN.definition["ground_truth_template"]["header"]
TARGETS = collect.select_targets(collect.load_definition(collect.DEFINITION_PATH))
UA = "S3 Synthetic Agent score-test@example.invalid"
WINDOW = ["--as-of-date", "2026-12-05", "--utc-start", "2026-12-05T05:00:00Z", "--utc-end", "2026-12-06T05:00:00Z"]
YEARS = {2025: ("2025-01-01", "2025-12-31", "26", "2026-02-20"), 2021: ("2021-01-01", "2021-12-31", "22", "2022-02-20")}
METRIC_INDEX = {m: i for i, m in enumerate(METRICS)}

# Deliberate deviations from "FRA is right", one per tested path:
SPURIOUS = "jpmorgan:gross_profit:FY0"          # ground truth not_applicable, FRA has a figure
SOURCE_CONFLICT = "boeing:stockholders_equity:FY0"  # printed negative, tagged and extracted positive
AMBIGUOUS = "rivian:capex:FY0"                  # ground truth undeterminable
EQUIVALENT = "target:revenue:FYm4"              # ground truth tagged with an extension concept
FILTER_GAP = "chevron:long_term_debt:FY0"       # only a 10-Q fact: FRA's annual filter drops it


def accession(cik, year):
    return f"{cik:010d}-{YEARS[year][2]}-000001"


def millions(company_index, metric, year):
    return 1000 + company_index * 100 + METRIC_INDEX[metric] + (0 if year == 2025 else 500)


def companyfacts(index, target):
    if target.key == "shell":
        rows = [{"start": "2025-01-01", "end": "2025-12-31", "val": 1, "accn": accession(target.cik, 2025),
                 "fy": 2025, "fp": "FY", "form": "20-F", "filed": "2026-03-10"}]
        return {"cik": target.cik, "entityName": "Shell plc", "facts": {"ifrs-full": {"Revenue": {"units": {"USD": rows}}}}}
    us_gaap = {}
    for metric, definition in METRICS.items():
        tag = US_GAAP_CANDIDATES[metric][0]
        rows = []
        for year, (start, end, _yy, filed) in YEARS.items():
            row = {"end": end, "val": millions(index, metric, year) * 1_000_000, "accn": accession(target.cik, year),
                   "fy": year, "fp": "FY", "form": "10-K", "filed": filed}
            if definition.kind == "duration":
                row["start"] = start
            rows.append(row)
        if f"{target.key}:{metric}:FY0" == FILTER_GAP:
            rows = [{"end": "2025-12-31", "val": 7_000_000, "accn": "0000093410-26-000002", "fy": 2025,
                     "fp": "Q3", "form": "10-Q", "filed": "2026-01-30"}]
        us_gaap[tag] = {"units": {"USD": rows}}
    return {"cik": target.cik, "entityName": f"Synthetic {target.key}", "facts": {"us-gaap": us_gaap}}


BODIES = {t.url: json.dumps(companyfacts(i, t)) for i, t in enumerate(TARGETS)}
INDEX = {t.key: i for i, t in enumerate(TARGETS)}


def transport(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, content=BODIES[str(request.url)].encode("utf-8"),
                          headers={"content-type": "application/json"})


def ground_truth_row(cell):
    year = 2025 if cell.period == "FY0" else 2021
    start, end, _yy, filed = YEARS[year]
    cik = PLAN.ciks[cell.company]
    row = dict.fromkeys(HEADER, "")
    row.update(
        cell_id=cell.id, company_key=cell.company, cik=str(cik), metric=cell.metric, period_key=cell.period,
        period_end=end, filing_form="10-K", filing_accession=accession(cik, year), filing_date=filed,
        statement="face", page="1", line_label="synthetic line", presence="value",
        printed_figure=f"{millions(INDEX[cell.company], cell.metric, year):,}", decimals="0",
        unit_header="(In millions)", ixbrl_concept=f"us-gaap:{US_GAAP_CANDIDATES[cell.metric][0]}",
    )
    if cell.id == SPURIOUS:
        row.update(presence="not_applicable", printed_figure="", decimals="", ixbrl_concept="")
    elif cell.id == SOURCE_CONFLICT:
        row.update(printed_figure=f"({row['printed_figure']})")
    elif cell.id == AMBIGUOUS:
        row.update(presence="undeterminable", printed_figure="", notes="two capex lines, different amounts")
    elif cell.id == EQUIVALENT:
        row.update(ixbrl_concept="tgt:NetSalesSynthetic")
    elif cell.id == FILTER_GAP:
        row.update(ixbrl_concept="us-gaap:LongTermDebtNoncurrent")
    return row


def write_csv(path, header, rows):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=header, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return path


def git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


def head(repo):
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True).stdout.decode().strip()


@pytest.fixture(scope="module")
def pilot(tmp_path_factory):
    """One synthetic collection run, a key, and a repository with the frozen ground truth."""
    base = tmp_path_factory.mktemp("s3score")
    (base / "keys").mkdir()
    key = seal.write_new_key(base / "keys" / "pilot.key")
    lines = []
    deps = collect.Deps(
        transport=httpx.MockTransport(transport),
        clock=lambda: datetime(2026, 12, 5, 15, 0, tzinfo=timezone.utc), sleep=lambda _s: None,
        git_state=lambda: collect.GitState("b" * 40, True), user_agent=lambda: UA,
        out=lines.append, err=lines.append,
    )
    assert collect.main(["collect", "--key-file", str(key), *WINDOW, "--runs-dir", str(base / "runs")], deps) == 0, lines
    run_dir = next((base / "runs").iterdir())

    repo = base / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "test@example.invalid")
    git(repo, "config", "user.name", "Test")
    write_csv(repo / "ground_truth.csv", HEADER, [ground_truth_row(c) for c in PLAN.headline])
    write_csv(repo / "fy0.csv", score.FY0_HEADER,
              [{"company_key": k, "fy0": "2025", "fy0_source": "dei"} for k in sorted({c.company for c in PLAN.headline})])
    git(repo, "add", "ground_truth.csv", "fy0.csv")
    git(repo, "commit", "-q", "-m", "freeze ground truth")
    write_csv(base / "judgments.csv", score.JUDGMENT_HEADER,
              [{"cell_id": EQUIVALENT, "d": "D_EQUIVALENT", "misfit_subtype": "",
                "reason": "the extension tags the same consolidated net sales total"}])
    return {"base": base, "key": key, "run": run_dir, "repo": repo, "commit": head(repo),
            "sha": seal.sha256_hex((repo / "ground_truth.csv").read_bytes())}


def run_score(pilot, out, *extra, commit=None, sha=None):
    lines = []
    deps = collect.Deps(repo_root=pilot["repo"], out=lines.append, err=lines.append)
    argv = ["score", str(pilot["run"]), "--key-file", str(pilot["key"]), "--freeze-commit", commit or pilot["commit"],
            "--ground-truth", "ground_truth.csv", "--ground-truth-sha256", sha or pilot["sha"],
            "--fy0", "fy0.csv", "--out", str(out), *extra]
    return score.main(argv, deps), lines


def test_scoring_end_to_end_gives_the_expected_classes_and_measures(pilot):
    out = pilot["base"] / "results-judged"
    code, lines = run_score(pilot, out, "--judgments", str(pilot["base"] / "judgments.csv"))
    assert code == 0, lines
    assert sorted(p.name for p in out.iterdir()) == ["results.json", "results.md"]  # no raw plaintext
    results = json.loads((out / "results.json").read_text(encoding="utf-8"))
    cells = {c["cell_id"]: c for c in results["cells"]}
    assert len(cells) == 144

    assert cells[SPURIOUS]["summary"] == "DEFINITION_MISMATCH" and cells[SPURIOUS]["n"] == "N_SPURIOUS"
    assert cells[SOURCE_CONFLICT]["summary"] == "SOURCE_CONFLICT"
    assert cells[SOURCE_CONFLICT]["n_subtype"] == "sign"
    assert all(cells[SOURCE_CONFLICT]["source_conflict_conditions"].values())
    assert cells[AMBIGUOUS]["summary"] == "AMBIGUOUS"
    assert (cells[EQUIVALENT]["d"], cells[EQUIVALENT]["summary"]) == ("D_EQUIVALENT", "CORRECT")
    assert (cells[FILTER_GAP]["case"], cells[FILTER_GAP]["d"]) == ("B2", "D_FILTER_GAP")
    others = set(cells) - {SPURIOUS, SOURCE_CONFLICT, AMBIGUOUS, EQUIVALENT, FILTER_GAP}
    assert {cells[c]["summary"] for c in others} == {"CORRECT"} and len(others) == 139

    m = results["measures"]
    assert (m["cells"], m["scorable"], m["excluded"]) == (144, 142, 2)
    assert m["numeric"]["point"]["fraction"] == "140/142"
    assert m["strict"]["point"]["fraction"] == "140/142"
    assert m["strict"]["lower"]["fraction"] == "140/144" and m["strict"]["upper"]["fraction"] == "142/144"
    assert results["negative_control"]["verdict"] == "OUT_OF_SCOPE_OK"
    assert results["recheck"] == sorted([SPURIOUS, SOURCE_CONFLICT, AMBIGUOUS, FILTER_GAP])
    assert results["equivalence_judged"] == [EQUIVALENT]
    assert results["judgment_pending"] == [SPURIOUS]  # only its misfit subtype is open; the class is fixed
    assert results["inputs"]["ground_truth_sha256"] == pilot["sha"]
    assert results["inputs"]["definition_sha256"] == collect.DEFINITION_SHA256
    assert len(results["per_company"]) == 9 and len(results["per_metric"]) == 13
    report = (out / "results.md").read_text(encoding="utf-8")
    assert "140/142" in report and "OUT_OF_SCOPE_OK" in report


def test_without_the_judgment_the_extension_cell_is_a_pending_coincidental_match(pilot):
    out = pilot["base"] / "results-unjudged"
    code, lines = run_score(pilot, out)
    assert code == 0, lines
    results = json.loads((out / "results.json").read_text(encoding="utf-8"))
    assert results["judgment_pending"] == sorted([SPURIOUS, EQUIVALENT])
    assert results["measures"]["strict"]["point"]["fraction"] == "139/142"
    assert results["measures"]["numeric"]["point"]["fraction"] == "140/142"


def test_score_refuses_a_wrong_ground_truth_hash(pilot):
    code, lines = run_score(pilot, pilot["base"] / "never-1", sha="0" * 64)
    assert code == 2 and "does not match the expected SHA-256" in lines[-1]
    assert not (pilot["base"] / "never-1").exists()


def test_score_refuses_fy0_changed_after_the_freeze(pilot):
    path = pilot["repo"] / "fy0.csv"
    original = path.read_bytes()
    try:
        path.write_bytes(original.replace(b"target,2025", b"target,2024"))
        code, lines = run_score(pilot, pilot["base"] / "never-2")
        assert code == 2 and "fy0 file is not unchanged since the freeze commit" in lines[-1]
    finally:
        path.write_bytes(original)


def test_score_refuses_fy0_that_was_not_in_the_freeze_commit(pilot):
    git(pilot["repo"], "rm", "-q", "--cached", "fy0.csv")
    git(pilot["repo"], "commit", "-q", "-m", "drop fy0")
    try:
        code, lines = run_score(pilot, pilot["base"] / "never-3", commit=head(pilot["repo"]))
        assert code == 2 and "fy0 file is not unchanged" in lines[-1]
    finally:
        git(pilot["repo"], "add", "fy0.csv")
        git(pilot["repo"], "commit", "-q", "-m", "restore fy0")


def test_score_refuses_an_existing_output_folder(pilot):
    out = pilot["base"] / "exists"
    out.mkdir()
    code, lines = run_score(pilot, out)
    assert code == 2 and "already exists" in lines[-1] and list(out.iterdir()) == []


def test_score_refuses_a_run_collected_under_another_definition(pilot, tmp_path):
    import shutil

    copy = tmp_path / "run"
    shutil.copytree(pilot["run"], copy)
    manifest = json.loads((copy / "manifest.json").read_text(encoding="utf-8"))
    manifest["definition"]["sha256"] = "f" * 64
    (copy / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    code, lines = run_score(dict(pilot, run=copy), tmp_path / "out")
    assert code == 2 and "different definition" in lines[-1]


def test_score_refuses_a_tampered_sealed_file(pilot, tmp_path):
    import shutil

    copy = tmp_path / "run"
    shutil.copytree(pilot["run"], copy)
    sealed = copy / collect.EXTRACTION_FILE
    data = bytearray(sealed.read_bytes())
    data[-3] ^= 1
    sealed.write_bytes(bytes(data))
    code, lines = run_score(dict(pilot, run=copy), tmp_path / "out")
    assert code == 2 and "does not verify" in lines[-1] and not (tmp_path / "out").exists()


def check(argv):
    lines = []
    code = score.main(["check", *argv], collect.Deps(out=lines.append, err=lines.append))
    return code, lines


def test_check_validates_before_the_freeze_without_any_sealed_data(pilot):
    code, lines = check(["--ground-truth", str(pilot["repo"] / "ground_truth.csv"), "--fy0", str(pilot["repo"] / "fy0.csv")])
    assert code == 0 and lines[-1].startswith("check: OK, 144 ground-truth rows")


def test_check_reports_the_cell_and_field_of_an_input_error(pilot, tmp_path):
    rows = [ground_truth_row(c) for c in PLAN.headline]
    rows[0]["unit_header"] = "(in millions of euros)"
    path = write_csv(tmp_path / "gt.csv", HEADER, rows)
    code, lines = check(["--ground-truth", str(path), "--fy0", str(pilot["repo"] / "fy0.csv")])
    assert code == 2 and lines[-1] == f"input error: ground truth {rows[0]['cell_id']}: unit_header names a currency other than USD"
