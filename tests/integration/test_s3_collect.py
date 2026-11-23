"""S3 WS2: the sealed collection end to end, offline.

Every SEC response here is synthetic and served by `httpx.MockTransport`; no test touches
the network. Synthetic figures are distinctive numbers (9 100 000 000 000 and up) so the
boundary tests can prove that none of them, and no XBRL tag, reaches the manifest, stdout
or stderr.
"""

import hashlib
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).parents[2] / "evals" / "pilot" / "s3"))

import collect  # noqa: E402
import seal  # noqa: E402

from fra.data.edgar.concepts import US_GAAP_CANDIDATES  # noqa: E402
from fra.data.provider import METRICS  # noqa: E402

UA = "S3 Synthetic Agent ua-sentinel-7f3a@example.invalid"
BODY_SENTINEL = "BODY-SENTINEL-4c1d"
WINDOW = ["--as-of-date", "2026-12-03", "--utc-start", "2026-12-03T05:00:00Z", "--utc-end", "2026-12-04T05:00:00Z"]
INSIDE = "2026-12-03T12:00:00Z"
TARGETS = collect.select_targets(collect.load_definition(collect.DEFINITION_PATH))
YEARS = [(2021, "2020-10-01", "2021-09-30"), (2025, "2024-10-01", "2025-09-30")]


def utc(text):
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def synthetic_value(company_index, metric_index, year):
    return 9_100_000_000_000 + company_index * 10_000_000 + metric_index * 10_000 + year


def entity_name(target):
    if target.key == "shell":
        return "Shell plc"
    if target.key == "progressive":
        return "Synthétique Progressive Corp"  # non-ASCII: exercises the UTF-8 definition of D-1
    return f"Synthetic {target.key} Corp"


def companyfacts(index, target):
    cik = target.cik
    if target.key == "shell":  # the negative control: IFRS only
        rows = [
            {"start": s, "end": e, "val": synthetic_value(index, 0, y), "accn": f"{cik:010d}-{y % 100:02d}-000001",
             "fy": y, "fp": "FY", "form": "20-F", "filed": f"{y}-12-15"}
            for y, s, e in YEARS
        ]
        facts = {"ifrs-full": {"Revenue": {"units": {"USD": rows}}}}
    else:
        us_gaap = {}
        for metric_index, (metric, definition) in enumerate(METRICS.items()):
            rows = []
            for year, start, end in YEARS:
                row = {"end": end, "val": synthetic_value(index, metric_index, year),
                       "accn": f"{cik:010d}-{year % 100:02d}-000001", "fy": year, "fp": "FY",
                       "form": "10-K", "filed": f"{year}-11-15"}
                if definition.kind == "duration":
                    row["start"] = start
                rows.append(row)
            us_gaap[US_GAAP_CANDIDATES[metric][0]] = {"units": {"USD": rows}}
        facts = {"us-gaap": us_gaap}
    return {"cik": cik, "entityName": entity_name(target), "facts": facts}


BODIES = {t.url: json.dumps(companyfacts(i, t), ensure_ascii=False) for i, t in enumerate(TARGETS)}
ALL_VALUES = sorted({v for body in BODIES.values() for v in re.findall(r'"val": (\d+)', body)})
TAG_NAMES = sorted({tag for tags in US_GAAP_CANDIDATES.values() for tag in tags} | {"Revenue"})


class FakeSec:
    """Serves the synthetic bodies; `plan` maps a URL to statuses returned before success."""

    def __init__(self, bodies=None, plan=None, fail_request=None, fail_status=404, fail_body=b""):
        self.bodies = dict(BODIES if bodies is None else bodies)
        self.plan = {url: list(statuses) for url, statuses in (plan or {}).items()}
        self.fail_request = fail_request
        self.fail_status = fail_status
        self.fail_body = fail_body
        self.requests = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.requests.append(url)
        assert request.headers["user-agent"] == UA
        if self.fail_request is not None and len(self.requests) == self.fail_request:
            return httpx.Response(self.fail_status, content=self.fail_body)
        if self.plan.get(url):
            return httpx.Response(self.plan[url].pop(0), content=f"{BODY_SENTINEL} {UA}".encode())
        if url not in self.bodies:
            return httpx.Response(404)
        return httpx.Response(200, content=self.bodies[url].encode("utf-8"),
                              headers={"content-type": "application/json; charset=utf-8"})


class Clock:
    def __init__(self, *times):
        self.times = [utc(t) for t in (times or (INSIDE,))]

    def __call__(self):
        return self.times.pop(0) if len(self.times) > 1 else self.times[0]


def make_deps(sec, *, clock=None, clean=True, repo_root=None, capture=True):
    lines = []
    kwargs = {}
    if capture:
        kwargs = {"out": lines.append, "err": lines.append}
    deps = collect.Deps(
        transport=httpx.MockTransport(sec), clock=clock or Clock(), sleep=lambda _s: None,
        git_state=lambda: collect.GitState("a" * 40, clean), user_agent=lambda: UA,
        repo_root=repo_root or collect.PROJECT_ROOT, **kwargs,
    )
    return deps, lines


@pytest.fixture
def key(tmp_path):
    (tmp_path / "keys").mkdir()
    return seal.write_new_key(tmp_path / "keys" / "pilot.key")


def run_collect(tmp_path, key, sec, **deps_kwargs):
    deps, lines = make_deps(sec, **deps_kwargs)
    code = collect.main(["collect", "--key-file", str(key), *WINDOW, "--runs-dir", str(tmp_path / "runs")], deps)
    return code, lines


def only_run(tmp_path):
    entries = list((tmp_path / "runs").iterdir())
    assert len(entries) == 1, entries
    return entries[0]


def assert_nothing_kept(tmp_path):
    runs = tmp_path / "runs"
    assert not runs.exists() or list(runs.iterdir()) == []


def key_paths(value, prefix=""):
    if isinstance(value, dict):
        return {p for k, v in value.items() for p in key_paths(v, f"{prefix}.{k}" if prefix else k)}
    if isinstance(value, list):
        return {p for item in value for p in key_paths(item, f"{prefix}[]")} or {f"{prefix}[]"}
    return {prefix}


# -- collection -------------------------------------------------------------------------

def test_collects_exactly_11_payloads_and_seals_13_files(tmp_path, key):
    sec = FakeSec()
    code, lines = run_collect(tmp_path, key, sec)
    assert code == 0, lines
    assert sec.requests == [t.url for t in TARGETS]  # 11, in definition order, Shell included
    assert len(sec.requests) == 11 and all(u.startswith("https://data.sec.gov/api/xbrl/companyfacts/") for u in sec.requests)
    assert not any("CIK0000000000" in u or "company_tickers" in u for u in sec.requests)

    run = only_run(tmp_path)
    assert run.name == "d7a-20261203T120000Z"
    assert sorted(p.relative_to(run).as_posix() for p in run.rglob("*") if p.is_file()) == sorted(
        ["manifest.json", "extraction.sealed", "inventory.sealed"] + [t.raw_path for t in TARGETS]
    )
    manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["run"]["payloads_expected"] == manifest["run"]["payloads_collected"] == 11
    assert manifest["run"]["http_attempts_total"] == 11
    assert [c["key"] for c in manifest["companies"]] == [t.key for t in TARGETS]
    assert all(c["http_status"] == 200 and c["http_attempts"] == 1 for c in manifest["companies"])
    assert [a["name"] for a in manifest["artifacts"]] == ["extraction", "inventory"] + [f"raw:{t.key}" for t in TARGETS]
    assert [a["git"] for a in manifest["artifacts"]] == ["committed"] * 2 + ["ignored"] * 11
    assert manifest["as_of"] == {"date": "2026-12-03", "utc_start": "2026-12-03T05:00:00Z", "utc_end": "2026-12-04T05:00:00Z"}
    assert manifest["seal"] == {"backend_id": "fernet-v1"}
    assert {c["key"]: c["entity_name"] for c in manifest["companies"]} == {t.key: entity_name(t) for t in TARGETS}
    assert lines[-1].startswith("collect: done, 11/11 payloads, 11 HTTP attempts, 13 sealed files")


def test_manifest_holds_exactly_the_approved_metadata_fields(tmp_path, key):
    assert run_collect(tmp_path, key, FakeSec())[0] == 0
    manifest = json.loads((only_run(tmp_path) / "manifest.json").read_text(encoding="utf-8"))
    assert key_paths(manifest) == {
        "schema", "schema_version", "run_id", "definition.path", "definition.sha256",
        "code.commit", "code.working_tree_clean", "seal.backend_id",
        "versions.python", "versions.httpx", "versions.cryptography",
        "as_of.date", "as_of.utc_start", "as_of.utc_end",
        "run.started_utc", "run.finished_utc", "run.payloads_expected", "run.payloads_collected",
        "run.http_attempts_total", "run.max_retries_per_url", "raw_body_sha256_definition",
        "companies[].key", "companies[].cik", "companies[].url", "companies[].http_status",
        "companies[].http_attempts", "companies[].retry_reasons[]", "companies[].entity_name",
        "companies[].raw_body_utf8_bytes", "companies[].raw_body_sha256", "companies[].sealed_raw_path",
        "artifacts[].name", "artifacts[].path", "artifacts[].ciphertext_sha256", "artifacts[].bytes", "artifacts[].git",
    }


def test_raw_body_hash_is_sha256_of_the_decoded_text_as_utf8(tmp_path, key):
    assert run_collect(tmp_path, key, FakeSec())[0] == 0
    run = only_run(tmp_path)
    manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    backend = seal.load_backend(key)
    for company in manifest["companies"]:
        body = BODIES[company["url"]].encode("utf-8")
        assert company["raw_body_sha256"] == hashlib.sha256(body).hexdigest()
        assert company["raw_body_utf8_bytes"] == len(body)
        assert backend.unseal((run / company["sealed_raw_path"]).read_bytes()) == body
    progressive = next(c for c in manifest["companies"] if c["key"] == "progressive")
    assert len(BODIES[progressive["url"]].encode("utf-8")) > len(BODIES[progressive["url"]])  # non-ASCII present


def test_retries_are_counted_per_url_and_in_total(tmp_path, key):
    urls = [t.url for t in TARGETS]
    sec = FakeSec(plan={urls[1]: [503], urls[4]: [503, 502], urls[10]: [429]})
    code, lines = run_collect(tmp_path, key, sec)
    assert code == 0, lines
    manifest = json.loads((only_run(tmp_path) / "manifest.json").read_text(encoding="utf-8"))
    attempts = {c["key"]: c["http_attempts"] for c in manifest["companies"]}
    assert attempts[TARGETS[1].key] == 2 and attempts[TARGETS[4].key] == 3 and attempts["shell"] == 2
    assert manifest["run"]["http_attempts_total"] == len(sec.requests) == 15 <= 44
    reasons = {c["key"]: c["retry_reasons"] for c in manifest["companies"]}
    assert reasons[TARGETS[4].key] == ["SourceUnavailable", "SourceUnavailable"] and reasons["shell"] == ["RateLimited"]


def test_a_persistent_failure_stops_after_four_attempts_and_keeps_nothing(tmp_path, key):
    url = TARGETS[3].url
    sec = FakeSec(plan={url: [503, 503, 503, 503]})
    code, lines = run_collect(tmp_path, key, sec)
    assert code == 3
    assert sec.requests.count(url) == 4 and len(sec.requests) == 3 + 4 <= 44
    assert_nothing_kept(tmp_path)
    assert lines[-1].startswith("error: SourceUnavailable (HTTP status 503)")


def test_a_failure_on_request_7_keeps_nothing(tmp_path, key):
    sec = FakeSec(fail_request=7, fail_status=404)
    code, lines = run_collect(tmp_path, key, sec)
    assert code == 3 and len(sec.requests) == 7
    assert_nothing_kept(tmp_path)
    assert "NotFound" in lines[-1] and "nothing was kept" in lines[-1]


def test_a_malformed_response_keeps_nothing_and_quotes_none_of_it(tmp_path, key):
    bodies = dict(BODIES)
    bad = json.loads(bodies[TARGETS[5].url])
    first_tag = next(iter(bad["facts"]["us-gaap"].values()))
    first_tag["units"]["USD"][0]["val"] = f"{BODY_SENTINEL}-not-a-number"
    bodies[TARGETS[5].url] = json.dumps(bad)
    code, lines = run_collect(tmp_path, key, FakeSec(bodies=bodies))
    assert code == 3
    assert_nothing_kept(tmp_path)
    assert lines[-1].startswith("error: SourceFormatError;")
    assert BODY_SENTINEL not in "\n".join(lines)


# -- refusals before any request --------------------------------------------------------

@pytest.mark.parametrize("now", ["2026-12-03T04:59:59Z", "2026-12-04T05:00:00Z", "2026-12-10T00:00:00Z"])
def test_outside_the_window_nothing_is_requested(tmp_path, key, now):
    sec = FakeSec()
    code, lines = run_collect(tmp_path, key, sec, clock=Clock(now))
    assert code == 2 and sec.requests == []
    assert "outside the as-of window (before the first request)" in lines[-1]
    assert_nothing_kept(tmp_path)


def test_the_window_closing_during_the_run_keeps_nothing(tmp_path, key):
    sec = FakeSec()
    code, lines = run_collect(tmp_path, key, sec, clock=Clock(INSIDE, "2026-12-04T05:00:00Z"))
    assert code == 2 and len(sec.requests) == 11
    assert "before the final rename" in lines[-1]
    assert_nothing_kept(tmp_path)


def test_invalid_bounds_are_refused_before_any_request(tmp_path, key):
    sec = FakeSec()
    deps, lines = make_deps(sec)
    bad = ["--as-of-date", "2026-12-03", "--utc-start", "2026-12-03T05:00:00Z", "--utc-end", "2026-12-04T07:00:00Z"]
    assert collect.main(["collect", "--key-file", str(key), *bad, "--runs-dir", str(tmp_path / "runs")], deps) == 2
    assert sec.requests == [] and "23, 24 or 25 hours" in lines[-1]


def test_a_key_inside_the_repository_is_refused_before_any_request(tmp_path):
    inside = collect.PROJECT_ROOT / "evals" / "pilot" / "s3" / "never-created.key"
    sec = FakeSec()
    code, lines = run_collect(tmp_path, inside, sec)
    assert code == 2 and sec.requests == [] and not inside.exists()
    assert "inside the repository" in lines[-1]


def test_a_dirty_working_tree_is_refused_before_any_request(tmp_path, key):
    sec = FakeSec()
    code, lines = run_collect(tmp_path, key, sec, clean=False)
    assert code == 2 and sec.requests == [] and "not clean" in lines[-1]


def test_an_existing_run_folder_is_refused_before_any_request(tmp_path, key):
    (tmp_path / "runs" / "d7a-20261203T120000Z").mkdir(parents=True)
    sec = FakeSec()
    code, lines = run_collect(tmp_path, key, sec)
    assert code == 2 and sec.requests == [] and "already exists" in lines[-1]


def test_a_derived_definition_is_refused_before_any_request(tmp_path, key):
    derived = tmp_path / "definition-v1-smallcap.toml"
    derived.write_bytes(collect.DEFINITION_PATH.read_bytes())
    sec = FakeSec()
    deps, lines = make_deps(sec)
    argv = ["collect", "--key-file", str(key), *WINDOW, "--runs-dir", str(tmp_path / "runs"), "--definition", str(derived)]
    assert collect.main(argv, deps) == 2 and sec.requests == [] and "derived definitions" in lines[-1]


def test_missing_cryptography_refuses_before_any_request(tmp_path, key, monkeypatch):
    monkeypatch.setattr(seal, "_Fernet", None)
    sec = FakeSec()
    code, lines = run_collect(tmp_path, key, sec)
    assert code == 2 and sec.requests == [] and "no fallback" in lines[-1]


# -- the sealing boundary ---------------------------------------------------------------

def test_no_value_tag_user_agent_or_body_text_leaks(tmp_path, key, capsys):
    """Runs through the real print paths: a successful run, then a failing one."""
    deps, _ = make_deps(FakeSec(), capture=False)
    assert collect.main(["collect", "--key-file", str(key), *WINDOW, "--runs-dir", str(tmp_path / "runs")], deps) == 0
    failing, _ = make_deps(FakeSec(fail_request=3, fail_status=400, fail_body=f"{BODY_SENTINEL} {UA} 9100000000001".encode()),
                           capture=False, clock=Clock("2026-12-03T13:00:00Z"))
    assert collect.main(["collect", "--key-file", str(key), *WINDOW, "--runs-dir", str(tmp_path / "runs")], failing) == 3
    captured = capsys.readouterr()

    run = only_run(tmp_path)
    manifest_text = (run / "manifest.json").read_text(encoding="utf-8")
    exposed = "\n".join([captured.out, captured.err, manifest_text])
    assert "InvalidRequest" in captured.err

    assert ALL_VALUES and not [v for v in ALL_VALUES if v in exposed]
    assert not [v for v in ALL_VALUES if f"{float(v)}" in exposed]
    assert not [t for t in TAG_NAMES if re.search(rf"\b{t}\b", exposed)]
    for forbidden in ("us-gaap", "ifrs-full", "not_reported", "concepts_tried", UA, BODY_SENTINEL, "ua-sentinel"):
        assert forbidden not in exposed, forbidden

    manifest = json.loads(manifest_text)
    allowed_hashes = (
        {collect.DEFINITION_SHA256}
        | {c["raw_body_sha256"] for c in manifest["companies"]}
        | {a["ciphertext_sha256"] for a in manifest["artifacts"]}
    )
    assert set(re.findall(r"[0-9a-f]{64}", exposed)) <= allowed_hashes
    assert len({a["ciphertext_sha256"] for a in manifest["artifacts"]}) == 13

    backend = seal.load_backend(key)
    for sealed_name in ("extraction.sealed", "inventory.sealed"):
        plaintext = backend.unseal((run / sealed_name).read_bytes())
        assert hashlib.sha256(plaintext).hexdigest() not in exposed  # no pre-freeze plaintext hash
    for path in run.rglob("*.sealed"):
        assert not [v for v in ALL_VALUES if v.encode() in path.read_bytes()]


def test_unexpected_errors_print_only_the_class_name(tmp_path, key):
    def explode():
        raise RuntimeError(f"{BODY_SENTINEL} secret detail")

    deps, lines = make_deps(FakeSec())
    deps.git_state = explode
    code = collect.main(["collect", "--key-file", str(key), *WINDOW, "--runs-dir", str(tmp_path / "runs")], deps)
    assert code == 4 and lines == ["error: RuntimeError; details suppressed to protect sealed data"]


# -- verify (decision A: the backup is checked against the committed manifest) ------------

@pytest.fixture
def run_dir(tmp_path, key):
    assert run_collect(tmp_path, key, FakeSec())[0] == 0
    return only_run(tmp_path)


def verify(argv, **kwargs):
    deps, lines = make_deps(FakeSec(), **kwargs)
    return collect.main(["verify", *argv], deps), lines


def test_verify_passes_with_and_without_the_key(run_dir, key):
    code, lines = verify([str(run_dir)])
    assert code == 0 and lines[-1].startswith("verify: PASS (13 ok, 0 failed, 0 skipped; checked ciphertext hashes and sizes)")
    code, lines = verify([str(run_dir), "--key-file", str(key)])
    assert code == 0 and "authentication" in lines[-1]


def test_the_backup_copy_verifies_against_the_committed_manifest(run_dir, key, tmp_path):
    backup = tmp_path / "external-backup" / run_dir.name
    shutil.copytree(run_dir, backup)
    (backup / "manifest.json").unlink()  # the backup is checked against the committed manifest
    code, lines = verify([str(backup), "--manifest", str(run_dir / "manifest.json"), "--key-file", str(key)])
    assert code == 0, lines


def test_a_damaged_backup_fails(run_dir, key, tmp_path):
    backup = tmp_path / "backup"
    shutil.copytree(run_dir, backup)
    raw_files = sorted((backup / "raw").iterdir())
    data = bytearray(raw_files[0].read_bytes())
    data[50] ^= 0x01
    raw_files[0].write_bytes(bytes(data))
    code, lines = verify([str(backup), "--manifest", str(run_dir / "manifest.json")])
    assert code == 1 and any(line.startswith(f"FAIL raw/{raw_files[0].name}") for line in lines)


def test_swapped_raw_files_fail(run_dir, tmp_path):
    backup = tmp_path / "backup"
    shutil.copytree(run_dir, backup)
    a, b = sorted((backup / "raw").iterdir())[:2]
    a_bytes, b_bytes = a.read_bytes(), b.read_bytes()
    a.write_bytes(b_bytes)
    b.write_bytes(a_bytes)
    code, lines = verify([str(backup), "--manifest", str(run_dir / "manifest.json")])
    assert code == 1 and sum(line.startswith("FAIL raw/") for line in lines) == 2


def test_a_wrong_key_fails_verification(run_dir, tmp_path):
    other = seal.write_new_key(tmp_path / "keys" / "other.key")
    code, lines = verify([str(run_dir), "--key-file", str(other)])
    assert code == 1 and sum("authentication failed" in line for line in lines) == 13


def test_a_clone_without_raw_files_verifies_with_no_raw_only(run_dir):
    shutil.rmtree(run_dir / "raw")
    assert verify([str(run_dir), "--no-raw"])[0] == 0
    code, lines = verify([str(run_dir)])
    assert code == 1 and sum(line.endswith(": missing") for line in lines) == 11


def test_verify_prints_no_content(run_dir, key):
    _, lines = verify([str(run_dir), "--key-file", str(key)])
    text = "\n".join(lines)
    assert not [v for v in ALL_VALUES if v in text] and "us-gaap" not in text


# -- unseal (decision E) ----------------------------------------------------------------

def git(repo, *args):
    subprocess.run(
        ["git", "-c", "user.name=S3 Test", "-c", "user.email=s3-test@example.invalid", "-c", "core.autocrlf=false",
         "-c", "commit.gpgsign=false", *args],
        cwd=repo, check=True, capture_output=True,
    )


def head(repo):
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def frozen_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    content = b"cell_id,printed_figure\nsynthetic-1,42\n"
    (repo / "ground_truth.csv").write_bytes(content)
    git(repo, "add", "ground_truth.csv")
    git(repo, "commit", "-q", "-m", "freeze ground truth")
    return repo, head(repo), hashlib.sha256(content).hexdigest()


def unseal(run_dir, key, repo, commit, sha, path="ground_truth.csv"):
    deps, lines = make_deps(FakeSec(), repo_root=repo)
    argv = ["unseal", str(run_dir), "--key-file", str(key), "--freeze-commit", commit,
            "--ground-truth", path, "--ground-truth-sha256", sha]
    return collect.main(argv, deps), lines


def assert_still_sealed(run_dir):
    assert not (run_dir / "extraction.json").exists() and not (run_dir / "inventory.json").exists()


def test_unseal_succeeds_only_after_all_three_freeze_checks(run_dir, key, frozen_repo):
    repo, commit, sha = frozen_repo
    code, lines = unseal(run_dir, key, repo, commit, sha)
    assert code == 0, lines
    extraction = json.loads((run_dir / "extraction.json").read_text(encoding="utf-8"))
    inventory = json.loads((run_dir / "inventory.json").read_text(encoding="utf-8"))
    assert sorted(extraction) == sorted(t.key for t in TARGETS) and all(len(c["metrics"]) == 13 for c in extraction.values())
    apple_revenue = extraction["apple"]["metrics"]["revenue"]
    assert [v["value"] for v in apple_revenue["values"]] == [synthetic_value(0, 0, 2021), synthetic_value(0, 0, 2025)]
    assert apple_revenue["values"][0]["concept"] == "us-gaap:Revenues"
    assert {m["status"] for m in extraction["shell"]["metrics"].values()} == {"not_reported"}  # D5 evaluable now
    assert list(inventory["shell"]["taxonomies"]) == ["ifrs-full"]
    assert not list((run_dir / "raw").glob("*.json"))  # raw responses stay sealed
    assert lines[-1].startswith("unseal: wrote extraction.json and inventory.json")


def test_unseal_refuses_a_wrong_hash(run_dir, key, frozen_repo):
    repo, commit, _ = frozen_repo
    code, lines = unseal(run_dir, key, repo, commit, "0" * 64)
    assert code == 2 and "at the freeze commit does not match" in lines[-1]
    assert_still_sealed(run_dir)


def test_unseal_refuses_a_commit_that_is_not_an_ancestor_of_head(run_dir, key, frozen_repo):
    repo, base, _ = frozen_repo
    git(repo, "checkout", "-q", "-b", "side")
    changed = b"cell_id,printed_figure\nsynthetic-1,43\n"
    (repo / "ground_truth.csv").write_bytes(changed)
    git(repo, "commit", "-q", "-am", "side change")
    side = head(repo)
    git(repo, "checkout", "-q", base)
    code, lines = unseal(run_dir, key, repo, side, hashlib.sha256(changed).hexdigest())
    assert code == 2 and "not an ancestor" in lines[-1]
    assert_still_sealed(run_dir)


def test_unseal_refuses_a_modified_working_copy(run_dir, key, frozen_repo):
    repo, commit, sha = frozen_repo
    (repo / "ground_truth.csv").write_bytes(b"cell_id,printed_figure\nsynthetic-1,99\n")
    code, lines = unseal(run_dir, key, repo, commit, sha)
    assert code == 2 and "working copy" in lines[-1]
    assert_still_sealed(run_dir)


@pytest.mark.parametrize(
    "commit, sha, path, message",
    [
        ("deadbeef", None, "ground_truth.csv", "does not exist in this repository"),
        (None, None, "missing.csv", "does not exist at the freeze commit"),
        ("not-hex!", None, "ground_truth.csv", "hexadecimal commit"),
        (None, "ABC", "ground_truth.csv", "64 lower-case"),
    ],
)
def test_unseal_refuses_unknown_or_malformed_freeze_evidence(run_dir, key, frozen_repo, commit, sha, path, message):
    repo, real_commit, real_sha = frozen_repo
    code, lines = unseal(run_dir, key, repo, commit or real_commit, sha or real_sha, path)
    assert code == 2 and message in lines[-1]
    assert_still_sealed(run_dir)


def test_unseal_requires_every_freeze_argument(run_dir, key, frozen_repo):
    repo, commit, sha = frozen_repo
    deps, _ = make_deps(FakeSec(), repo_root=repo)
    with pytest.raises(SystemExit) as info:
        collect.main(["unseal", str(run_dir), "--key-file", str(key), "--freeze-commit", commit], deps)
    assert info.value.code == 2
    assert_still_sealed(run_dir)


def test_unseal_refuses_tampered_sealed_files(run_dir, key, frozen_repo):
    repo, commit, sha = frozen_repo
    data = bytearray((run_dir / "extraction.sealed").read_bytes())
    data[60] ^= 0x01
    (run_dir / "extraction.sealed").write_bytes(bytes(data))
    code, lines = unseal(run_dir, key, repo, commit, sha)
    assert code == 2 and "do not verify" in lines[-1]
    assert_still_sealed(run_dir)


def test_unseal_does_not_overwrite_existing_plaintext(run_dir, key, frozen_repo):
    repo, commit, sha = frozen_repo
    assert unseal(run_dir, key, repo, commit, sha)[0] == 0
    code, lines = unseal(run_dir, key, repo, commit, sha)
    assert code == 2 and "already exist" in lines[-1]


def test_keygen_writes_outside_the_repository_only(tmp_path):
    deps, lines = make_deps(FakeSec())
    assert collect.main(["keygen", "--out", str(tmp_path / "new.key")], deps) == 0
    assert (tmp_path / "new.key").is_file() and "back it up" in lines[-1]
    inside = collect.PROJECT_ROOT / "never-created.key"
    assert collect.main(["keygen", "--out", str(inside)], deps) == 2 and not inside.exists()
