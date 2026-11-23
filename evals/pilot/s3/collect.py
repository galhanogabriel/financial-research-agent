"""S3 WS2: sealed D7a collection, verification and gated unsealing for the correctness pilot.

Run from the repository root (runbook: docs/pilot/S3-COLLECTION.md):

    uv run python evals/pilot/s3/collect.py keygen --out <path outside the repository>
    uv run python evals/pilot/s3/collect.py collect --key-file <key> --as-of-date YYYY-MM-DD \
        --utc-start YYYY-MM-DDTHH:MM:SSZ --utc-end YYYY-MM-DDTHH:MM:SSZ
    uv run python evals/pilot/s3/collect.py verify <run-folder> [--manifest <manifest.json>] [--key-file <key>] [--no-raw]
    uv run python evals/pilot/s3/collect.py unseal <run-folder> --key-file <key> --freeze-commit <sha> \
        --ground-truth <path> --ground-truth-sha256 <hex>

`collect` makes LIVE SEC requests (11 companyfacts URLs). It may be run only under the
owner's separate D7a authorisation, with the exact UTC bounds recorded there. Nothing in
this file authorises a run. The offline tests drive it through a fake transport.

What `collect` does, and the rules it enforces (S3 WS2 plan, revision 4; decisions A-F, I1-I3):
- Accepts only the frozen `definition-v1.toml` (by name and SHA-256); a derived small-cap
  definition (D7b) is refused. Requests exactly the 11 real CIKs; the `small_cap_slot`
  entry (`cik = 0`) never produces a request.
- Checks the as-of window exactly as supplied: both bounds end in `Z`, start < end, the span
  is exactly 23, 24 or 25 hours, the start's UTC date is the as-of date, and
  `start <= now < end` before the first request and again before the final rename.
- All HTTP goes through `fra.data.http.HttpClient` (allowlist, rate limit, retries). Bodies are
  captured in memory; no cache file is read or written.
- Seals FRA's extraction (13 metrics, full series, 11 companies), the taxonomy inventory and
  each raw response into a staging folder, then renames it atomically. Any failure deletes the
  staging folder: nothing partial survives.
- The plaintext manifest holds metadata only: no FRA value, no tag, no per-metric status and no
  plaintext hash of the extraction or inventory. It records the SHA-256 of each raw body
  (decoded text re-encoded as UTF-8; D-1), the SHA-256 and size of each sealed file (D-2) and
  each response's `entityName` (I3).
- Output and errors never include response bodies, exception messages, the User-Agent or key
  material.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from importlib.metadata import version as package_version
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))

import seal  # noqa: E402  (the sibling sealing module)

from fra.config import load_settings  # noqa: E402
from fra.data.edgar.provider import (  # noqa: E402
    ALLOWED_HOSTS,
    COMPANYFACTS_URL,
    REQUESTS_PER_SECOND,
    EdgarProvider,
    extract_annual_metrics,
)
from fra.data.http import HttpClient, ResponseCache  # noqa: E402
from fra.data.provider import METRICS, Company  # noqa: E402
from fra.errors import FraError, HttpError  # noqa: E402

HERE = Path(__file__).resolve().parent
PROJECT_ROOT = seal.PROJECT_ROOT
DEFINITION_PATH = HERE / "definition-v1.toml"
DEFINITION_NAME = "definition-v1.toml"
DEFINITION_SHA256 = "1bfa3f777ea316478e28e57c80af6ec47806dd4677b92622a835b172505d0aac"
DEFAULT_RUNS_DIR = HERE / "runs"

EXPECTED_REAL_CIKS = 11
SLOT_KEY = "small_cap_slot"
MAX_RETRIES = 3  # one attempt plus up to three retries per URL: at most 44 attempts

MANIFEST_SCHEMA = "fra-s3-collection-manifest"
MANIFEST_VERSION = 1
RAW_BODY_SHA256_DEFINITION = "SHA-256 of the decoded response text (httpx Response.text) re-encoded as UTF-8"
EXTRACTION_FILE = "extraction.sealed"
INVENTORY_FILE = "inventory.sealed"
UNSEALED_EXTRACTION = "extraction.json"
UNSEALED_INVENTORY = "inventory.json"

ALLOWED_WINDOW_SPANS = {timedelta(hours=h) for h in (23, 24, 25)}
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_UTC_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
_SHA256_RE = re.compile(r"[0-9a-f]{64}")
_COMMIT_RE = re.compile(r"[0-9a-f]{7,40}")


class Refused(Exception):
    """A rule of the collection protocol refused the operation. Messages are written here only."""


# --------------------------------------------------------------------------------------
# The as-of window (decision B)
# --------------------------------------------------------------------------------------

@dataclass(frozen=True)
class AsOfWindow:
    as_of_date: date
    start: datetime
    end: datetime

    def describe(self) -> dict[str, str]:
        return {"date": self.as_of_date.isoformat(), "utc_start": _utc_text(self.start), "utc_end": _utc_text(self.end)}


def _utc_text(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_utc(text: str, label: str) -> datetime:
    if not _UTC_RE.fullmatch(text):
        raise Refused(f"{label} must be a UTC timestamp written as YYYY-MM-DDTHH:MM:SSZ")
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        raise Refused(f"{label} is not a valid date and time") from None


def parse_window(as_of_date: str, utc_start: str, utc_end: str) -> AsOfWindow:
    """Validate the D7a bounds exactly as supplied. These checks can only refuse, never widen."""
    if not _DATE_RE.fullmatch(as_of_date):
        raise Refused("the as-of date must be written as YYYY-MM-DD")
    try:
        day = date.fromisoformat(as_of_date)
    except ValueError:
        raise Refused("the as-of date is not a valid date") from None
    start = _parse_utc(utc_start, "--utc-start")
    end = _parse_utc(utc_end, "--utc-end")
    if not start < end:
        raise Refused("the window start must be earlier than its end")
    if end - start not in ALLOWED_WINDOW_SPANS:
        raise Refused("the window must last exactly 23, 24 or 25 hours")
    if start.date() != day:
        raise Refused("the UTC date of the window start must equal the as-of date")
    return AsOfWindow(day, start, end)


def require_inside(window: AsOfWindow, now: datetime, stage: str) -> None:
    if now.tzinfo is None:
        raise Refused("the clock must return a time-zone-aware UTC time")
    if not window.start <= now < window.end:
        raise Refused(f"the current UTC time is outside the as-of window ({stage}); nothing was kept")


# --------------------------------------------------------------------------------------
# The frozen definition (decision F)
# --------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Target:
    key: str
    cik: int
    company: Company

    @property
    def cik10(self) -> str:
        return self.company.source_company_id

    @property
    def url(self) -> str:
        return COMPANYFACTS_URL.format(cik=self.cik10)

    @property
    def raw_path(self) -> str:
        return f"raw/CIK{self.cik10}.sealed"


def load_definition(path: str | Path) -> dict[str, Any]:
    path = Path(path)
    if path.name != DEFINITION_NAME:
        raise Refused("only the frozen definition-v1.toml is accepted; derived definitions (D7b) are out of scope")
    data = path.read_bytes()
    if seal.sha256_hex(data) != DEFINITION_SHA256:
        raise Refused("definition hash mismatch: definition-v1.toml is not the frozen file")
    return tomllib.loads(data.decode("utf-8"))


def select_targets(definition: dict[str, Any]) -> list[Target]:
    """The 11 real CIKs, in definition order; the small-cap slot (cik = 0) is excluded."""
    entries = definition.get("company", [])
    slots = [e for e in entries if e.get("cik") == 0]
    real = [e for e in entries if e.get("cik") != 0]
    if len(slots) != 1 or slots[0].get("key") != SLOT_KEY:
        raise Refused("the definition must contain exactly one small_cap_slot entry with cik = 0")
    if len(real) != EXPECTED_REAL_CIKS:
        raise Refused(f"the definition must contain exactly {EXPECTED_REAL_CIKS} real CIKs")
    targets: list[Target] = []
    for entry in real:
        cik = entry.get("cik")
        if not isinstance(cik, int) or cik <= 0:
            raise Refused("every real company entry needs a positive integer CIK")
        company = Company(source=EdgarProvider.name, source_company_id=f"{cik:010d}", name=entry["name"])
        targets.append(Target(key=entry["key"], cik=cik, company=company))
    if len({t.key for t in targets}) != len(targets) or len({t.cik for t in targets}) != len(targets):
        raise Refused("company keys and CIKs must be unique")
    return targets


# --------------------------------------------------------------------------------------
# Collection
# --------------------------------------------------------------------------------------

@dataclass(frozen=True)
class GitState:
    commit: str
    clean: bool


def read_git_state(root: Path) -> GitState:
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True)
    status = subprocess.run(["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True, check=True)
    return GitState(commit=head.stdout.strip(), clean=status.stdout.strip() == "")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _default_user_agent() -> str:
    return load_settings(env_file=PROJECT_ROOT / ".env", require_llm=False).sec_user_agent


def _stderr(line: str) -> None:
    print(line, file=sys.stderr)


@dataclass
class Deps:
    """What the commands need from the outside world; the tests replace each of these."""

    transport: httpx.BaseTransport | None = None  # None = the real network (D7a only)
    clock: Callable[[], datetime] = _utc_now
    sleep: Callable[[float], None] = time.sleep
    git_state: Callable[[], GitState] | None = None  # None = read the repository
    user_agent: Callable[[], str] = _default_user_agent
    repo_root: Path = PROJECT_ROOT
    out: Callable[[str], None] = print
    err: Callable[[str], None] = field(default=_stderr)


class _CaptureCache(ResponseCache):
    """Keeps each response body in memory. Used with `use_cache=False`, so it is never read."""

    def __init__(self) -> None:  # no SQLite file
        self.bodies: dict[str, str] = {}

    def get(self, url: str, ttl_seconds: float | None) -> str | None:
        return None

    def put(self, url: str, body: str) -> None:
        self.bodies[url] = body

    def clear(self) -> int:
        count = len(self.bodies)
        self.bodies.clear()
        return count

    def close(self) -> None:
        pass


def taxonomy_inventory(facts_json: dict[str, Any]) -> dict[str, dict[str, dict[str, int]]]:
    """Which concepts and units the response contains, with the number of fact rows of each."""
    facts = facts_json.get("facts")
    if not isinstance(facts, dict):
        return {}
    inventory: dict[str, dict[str, dict[str, int]]] = {}
    for taxonomy, tags in sorted(facts.items()):
        if not isinstance(tags, dict):
            continue
        per_tag: dict[str, dict[str, int]] = {}
        for tag, data in sorted(tags.items()):
            units = data.get("units", {}) if isinstance(data, dict) else {}
            per_tag[tag] = {unit: len(rows) for unit, rows in sorted(units.items()) if isinstance(rows, list)}
        inventory[taxonomy] = per_tag
    return inventory


def _canonical_json(data: Any) -> bytes:
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _versions() -> dict[str, str]:
    return {
        "python": platform.python_version(),
        "httpx": package_version("httpx"),
        "cryptography": package_version("cryptography"),
    }


def run_collection(
    *,
    window: AsOfWindow,
    key_file: str | Path,
    deps: Deps,
    definition_path: str | Path = DEFINITION_PATH,
    runs_dir: str | Path = DEFAULT_RUNS_DIR,
) -> Path:
    """Collect, extract and seal the 11 companies. Returns the run folder; all or nothing."""
    definition = load_definition(definition_path)
    targets = select_targets(definition)
    backend = seal.load_backend(key_file, root=deps.repo_root)
    git = deps.git_state() if deps.git_state is not None else read_git_state(deps.repo_root)
    if not git.clean:
        raise Refused("the working tree is not clean; a D7a run must start from a committed state")

    started = deps.clock()
    require_inside(window, started, "before the first request")
    runs_dir = Path(runs_dir)
    run_id = "d7a-" + started.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = runs_dir / run_id
    staging = runs_dir / f".staging-{run_id}"
    if run_dir.exists() or staging.exists():
        raise Refused("a run folder with this id already exists")
    user_agent = deps.user_agent()

    runs_dir.mkdir(parents=True, exist_ok=True)
    staging.mkdir()
    (staging / "raw").mkdir()
    committed = False
    try:
        cache = _CaptureCache()
        events: list[dict[str, Any]] = []
        http = HttpClient(
            user_agent=user_agent,
            allowed_hosts=ALLOWED_HOSTS,
            requests_per_second=REQUESTS_PER_SECOND,
            cache=cache,
            use_cache=False,
            max_retries=MAX_RETRIES,
            transport=deps.transport,
            sleep=deps.sleep,
            on_event=events.append,
        )
        provider = EdgarProvider(http)
        extraction: dict[str, Any] = {}
        inventory: dict[str, Any] = {}
        companies: list[dict[str, Any]] = []
        artifacts: list[dict[str, Any]] = []
        try:
            for index, target in enumerate(targets, start=1):
                facts_json = provider.companyfacts(target.company)
                body = cache.bodies.pop(target.url, None)
                if body is None or not isinstance(facts_json, dict):
                    raise Refused(f"no captured response body for {target.key}; nothing was kept")
                raw = body.encode("utf-8")
                series = extract_annual_metrics(facts_json, target.company, list(METRICS))
                extraction[target.key] = {
                    "cik": target.cik,
                    "metrics": {name: s.model_dump(mode="json") for name, s in series.items()},
                }
                inventory[target.key] = {"cik": target.cik, "taxonomies": taxonomy_inventory(facts_json)}

                sealed_raw = backend.seal(raw)
                (staging / target.raw_path).write_bytes(sealed_raw)
                artifacts.append(_artifact(f"raw:{target.key}", target.raw_path, sealed_raw, committed=False))

                gets = [e for e in events if e.get("event") == "http_get" and e.get("url") == target.url]
                retries = [e for e in events if e.get("event") == "retry" and e.get("url") == target.url]
                entity_name = facts_json.get("entityName")
                companies.append(
                    {
                        "key": target.key,
                        "cik": target.cik,
                        "url": target.url,
                        "http_status": gets[-1].get("status") if gets else None,
                        "http_attempts": 1 + len(retries),
                        "retry_reasons": [str(e.get("reason")) for e in retries],
                        "entity_name": entity_name if isinstance(entity_name, str) else None,
                        "raw_body_utf8_bytes": len(raw),
                        "raw_body_sha256": seal.sha256_hex(raw),
                        "sealed_raw_path": target.raw_path,
                    }
                )
                deps.out(
                    f"[{index:02d}/{len(targets)}] {target.key} CIK {target.cik10}: HTTP {companies[-1]['http_status']}, "
                    f"attempts {companies[-1]['http_attempts']}, {len(raw)} bytes, sealed"
                )
        finally:
            http.close()

        for name, filename, data in (("extraction", EXTRACTION_FILE, extraction), ("inventory", INVENTORY_FILE, inventory)):
            sealed = backend.seal(_canonical_json(data))
            (staging / filename).write_bytes(sealed)
            artifacts.insert(0 if name == "extraction" else 1, _artifact(name, filename, sealed, committed=True))
        del extraction, inventory

        finished = deps.clock()
        require_inside(window, finished, "before the final rename")
        manifest = {
            "schema": MANIFEST_SCHEMA,
            "schema_version": MANIFEST_VERSION,
            "run_id": run_id,
            "definition": {"path": "evals/pilot/s3/definition-v1.toml", "sha256": DEFINITION_SHA256},
            "code": {"commit": git.commit, "working_tree_clean": git.clean},
            "seal": {"backend_id": backend.backend_id},
            "versions": _versions(),
            "as_of": window.describe(),
            "run": {
                "started_utc": _utc_text(started),
                "finished_utc": _utc_text(finished),
                "payloads_expected": len(targets),
                "payloads_collected": len(companies),
                "http_attempts_total": sum(c["http_attempts"] for c in companies),
                "max_retries_per_url": MAX_RETRIES,
            },
            "raw_body_sha256_definition": RAW_BODY_SHA256_DEFINITION,
            "companies": companies,
            "artifacts": artifacts,
        }
        (staging / "manifest.json").write_bytes(
            json.dumps(manifest, indent=2, ensure_ascii=False).encode("utf-8") + b"\n"
        )
        os.replace(staging, run_dir)
        committed = True
    finally:
        if not committed:
            shutil.rmtree(staging, ignore_errors=True)

    deps.out(
        f"collect: done, {len(companies)}/{len(targets)} payloads, "
        f"{sum(c['http_attempts'] for c in companies)} HTTP attempts, {len(artifacts)} sealed files in {run_dir}"
    )
    return run_dir


def _artifact(name: str, path: str, sealed: bytes, *, committed: bool) -> dict[str, Any]:
    return {
        "name": name,
        "path": path,
        "ciphertext_sha256": seal.sha256_hex(sealed),
        "bytes": len(sealed),
        "git": "committed" if committed else "ignored",
    }


# --------------------------------------------------------------------------------------
# Verification (decision A: also used on the external backup)
# --------------------------------------------------------------------------------------

def _load_manifest(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise Refused("manifest not found")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if manifest.get("schema") != MANIFEST_SCHEMA or manifest.get("schema_version") != MANIFEST_VERSION:
        raise Refused("not an S3 collection manifest of a known version")
    return manifest


def _safe_relative(path_text: str) -> Path:
    path = Path(path_text)
    if path.is_absolute() or ".." in path.parts:
        raise Refused("the manifest names a path outside the run folder")
    return path


def verify_run(
    run_dir: str | Path,
    *,
    deps: Deps,
    manifest_path: str | Path | None = None,
    key_file: str | Path | None = None,
    include_raw: bool = True,
) -> bool:
    """Check every sealed file against the manifest; with the key, also check authentication.

    Prints one line per file (OK, FAIL or SKIP and the file name) and never any content.
    """
    run_dir = Path(run_dir)
    manifest = _load_manifest(Path(manifest_path) if manifest_path else run_dir / "manifest.json")
    backend = seal.load_backend(key_file, root=deps.repo_root) if key_file else None
    raw_hashes = {c["sealed_raw_path"]: c["raw_body_sha256"] for c in manifest["companies"]}
    passed = failed = skipped = 0
    for artifact in manifest["artifacts"]:
        relative = _safe_relative(artifact["path"])
        is_raw = artifact["name"].startswith("raw:")
        if is_raw and not include_raw:
            deps.out(f"SKIP {relative.as_posix()}")
            skipped += 1
            continue
        problem = _check_artifact(run_dir / relative, artifact, backend, raw_hashes.get(artifact["path"]) if is_raw else None)
        if problem:
            deps.out(f"FAIL {relative.as_posix()}: {problem}")
            failed += 1
        else:
            deps.out(f"OK   {relative.as_posix()}")
            passed += 1
    verdict = "PASS" if failed == 0 else "FAIL"
    mode = "ciphertext hashes, sizes and authentication" if backend else "ciphertext hashes and sizes"
    deps.out(f"verify: {verdict} ({passed} ok, {failed} failed, {skipped} skipped; checked {mode})")
    return failed == 0


def _check_artifact(path: Path, artifact: dict[str, Any], backend: seal.SealBackend | None, raw_sha256: str | None) -> str | None:
    if not path.is_file():
        return "missing"
    data = path.read_bytes()
    if len(data) != artifact["bytes"]:
        return "size differs from the manifest"
    if seal.sha256_hex(data) != artifact["ciphertext_sha256"]:
        return "ciphertext SHA-256 differs from the manifest"
    if backend is not None:
        try:
            plaintext = backend.unseal(data)
        except seal.SealError:
            return "authentication failed (wrong key or modified file)"
        if raw_sha256 is not None and seal.sha256_hex(plaintext) != raw_sha256:
            return "raw-body SHA-256 differs from the manifest"
        del plaintext
    return None


# --------------------------------------------------------------------------------------
# Unsealing (decision E): only after the ground-truth freeze
# --------------------------------------------------------------------------------------

def _git(repo_root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(["git", *args], cwd=repo_root, capture_output=True)


def check_freeze_gate(*, repo_root: Path, freeze_commit: str, ground_truth: str | Path, expected_sha256: str) -> None:
    """The three freeze checks. Any missing or failed check refuses."""
    if not _COMMIT_RE.fullmatch(freeze_commit or ""):
        raise Refused("--freeze-commit must be a hexadecimal commit id")
    if not _SHA256_RE.fullmatch(expected_sha256 or ""):
        raise Refused("--ground-truth-sha256 must be 64 lower-case hexadecimal characters")
    resolved = _git(repo_root, "rev-parse", "--verify", "--quiet", f"{freeze_commit}^{{commit}}")
    if resolved.returncode != 0:
        raise Refused("the freeze commit does not exist in this repository")
    commit = resolved.stdout.decode().strip()

    # 1. The freeze commit is an ancestor of (or equal to) the current HEAD.
    if _git(repo_root, "merge-base", "--is-ancestor", commit, "HEAD").returncode != 0:
        raise Refused("the freeze commit is not an ancestor of the current HEAD")

    gt_path = Path(ground_truth)
    gt_abs = gt_path if gt_path.is_absolute() else (repo_root / gt_path)
    if not seal.is_inside(gt_abs, repo_root):
        raise Refused("the ground-truth file must be inside the repository")
    relative = gt_abs.resolve().relative_to(Path(repo_root).resolve()).as_posix()

    # 2. The ground-truth file at the freeze commit matches the expected hash.
    shown = _git(repo_root, "show", f"{commit}:{relative}")
    if shown.returncode != 0:
        raise Refused("the ground-truth file does not exist at the freeze commit")
    if seal.sha256_hex(shown.stdout) != expected_sha256:
        raise Refused("the ground-truth file at the freeze commit does not match the expected SHA-256")

    # 3. The current working copy still matches the same hash.
    if not gt_abs.is_file() or seal.sha256_hex(gt_abs.read_bytes()) != expected_sha256:
        raise Refused("the working copy of the ground-truth file does not match the expected SHA-256")


def unseal_run(
    run_dir: str | Path,
    *,
    deps: Deps,
    key_file: str | Path,
    freeze_commit: str,
    ground_truth: str | Path,
    ground_truth_sha256: str,
) -> list[Path]:
    run_dir = Path(run_dir)
    check_freeze_gate(
        repo_root=Path(deps.repo_root), freeze_commit=freeze_commit,
        ground_truth=ground_truth, expected_sha256=ground_truth_sha256,
    )
    targets = [run_dir / UNSEALED_EXTRACTION, run_dir / UNSEALED_INVENTORY]
    if any(t.exists() for t in targets):
        raise Refused("unsealed files already exist in the run folder")
    if not verify_run(run_dir, deps=deps, key_file=key_file, include_raw=False):
        raise Refused("the sealed files do not verify against the manifest")
    backend = seal.load_backend(key_file, root=deps.repo_root)
    for sealed_name, target in ((EXTRACTION_FILE, targets[0]), (INVENTORY_FILE, targets[1])):
        data = json.loads(backend.unseal((run_dir / sealed_name).read_bytes()))
        target.write_bytes(json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False).encode("utf-8") + b"\n")
    deps.out(f"unseal: wrote {UNSEALED_EXTRACTION} and {UNSEALED_INVENTORY}; raw responses stay sealed")
    return targets


# --------------------------------------------------------------------------------------
# Command line
# --------------------------------------------------------------------------------------

def _cmd_keygen(args: argparse.Namespace, deps: Deps) -> int:
    seal.write_new_key(args.out, root=deps.repo_root)
    deps.out("keygen: new key written; back it up outside the repository before any run")
    return 0


def _cmd_collect(args: argparse.Namespace, deps: Deps) -> int:
    window = parse_window(args.as_of_date, args.utc_start, args.utc_end)
    run_collection(window=window, key_file=args.key_file, deps=deps, definition_path=args.definition, runs_dir=args.runs_dir)
    return 0


def _cmd_verify(args: argparse.Namespace, deps: Deps) -> int:
    ok = verify_run(args.run_dir, deps=deps, manifest_path=args.manifest, key_file=args.key_file, include_raw=not args.no_raw)
    return 0 if ok else 1


def _cmd_unseal(args: argparse.Namespace, deps: Deps) -> int:
    unseal_run(
        args.run_dir, deps=deps, key_file=args.key_file, freeze_commit=args.freeze_commit,
        ground_truth=args.ground_truth, ground_truth_sha256=args.ground_truth_sha256,
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="collect.py", description="S3 WS2 sealed collection (see docs/pilot/S3-COLLECTION.md)")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("keygen", help="write a new sealing key outside the repository")
    p.add_argument("--out", required=True)
    p.set_defaults(func=_cmd_keygen)

    p = sub.add_parser("collect", help="LIVE: the D7a collection run (only under a D7a authorisation)")
    p.add_argument("--key-file", required=True)
    p.add_argument("--as-of-date", required=True)
    p.add_argument("--utc-start", required=True)
    p.add_argument("--utc-end", required=True)
    p.add_argument("--definition", default=str(DEFINITION_PATH), help=argparse.SUPPRESS)
    p.add_argument("--runs-dir", default=str(DEFAULT_RUNS_DIR), help=argparse.SUPPRESS)
    p.set_defaults(func=_cmd_collect)

    p = sub.add_parser("verify", help="check sealed files against a manifest (also for the backup)")
    p.add_argument("run_dir")
    p.add_argument("--manifest", help="the committed manifest to check against (default: the folder's own)")
    p.add_argument("--key-file", help="also check that every file authenticates with this key")
    p.add_argument("--no-raw", action="store_true", help="skip the git-ignored raw files")
    p.set_defaults(func=_cmd_verify)

    p = sub.add_parser("unseal", help="write the plaintext extraction and inventory after the ground-truth freeze")
    p.add_argument("run_dir")
    p.add_argument("--key-file", required=True)
    p.add_argument("--freeze-commit", required=True)
    p.add_argument("--ground-truth", required=True)
    p.add_argument("--ground-truth-sha256", required=True)
    p.set_defaults(func=_cmd_unseal)
    return parser


def main(argv: list[str] | None = None, deps: Deps | None = None) -> int:
    deps = deps or Deps()
    args = build_parser().parse_args(argv)
    try:
        return args.func(args, deps)
    except (Refused, seal.SealError) as exc:  # our own messages, which never contain data
        deps.err(f"refused: {exc}")
        return 2
    except HttpError as exc:  # the message may quote a response body: print only safe fields
        deps.err(f"error: {type(exc).__name__} (HTTP status {exc.status}) for {exc.url}; nothing was kept")
        return 3
    except FraError as exc:
        deps.err(f"error: {type(exc).__name__}; details suppressed to protect sealed data; nothing was kept")
        return 3
    except Exception as exc:  # noqa: BLE001 - deliberately broad: no message or traceback may leak
        deps.err(f"error: {type(exc).__name__}; details suppressed to protect sealed data")
        return 4


if __name__ == "__main__":
    sys.exit(main())
