# S3 collection runbook (WS2)

*Milestone V, S3 financial-correctness pilot. Workstream WS2, Tier 2, authorised by the owner on 2026-11-23 (plan revision 4, decisions A–F, readings I1–I3). Tool: [`evals/pilot/s3/collect.py`](../../evals/pilot/s3/collect.py) with [`seal.py`](../../evals/pilot/s3/seal.py); sealing backend: [ADR-0010](../decisions/ADR-0010-s3-sealing-backend.md).*

**What this document does not authorise.** Nothing here authorises a run. `collect` makes **live SEC requests** and may be used only under the owner's separate **D7a** authorisation, which fixes the as-of date and its exact UTC bounds. WS2 does not authorise D7, D7a or D7b, does not activate D12, and does not start WS1b, WS3, WS4 or WS5. The deferred matters stay deferred: K-6, K-7, K-8, handling of the existing `.cache/`, the D7a run time and D11.

## 1. What the tool does

| Command | Network | What it does |
|---|---|---|
| `keygen --out <path>` | none | Writes a new Fernet key. Refuses a path inside the repository or an existing file. |
| `collect --key-file … --as-of-date … --utc-start … --utc-end …` | **live SEC (D7a only)** | Requests the 11 companyfacts responses, extracts FRA's 13 metrics for each, seals everything, writes the manifest. All or nothing. |
| `verify <run-folder> [--manifest …] [--key-file …] [--no-raw]` | none | Checks every sealed file against a manifest (ciphertext SHA-256 and size); with the key, also that each file authenticates and that each raw body matches its recorded SHA-256. Prints file names and OK/FAIL only. |
| `unseal <run-folder> --key-file … --freeze-commit … --ground-truth … --ground-truth-sha256 …` | none | After the ground-truth freeze only: writes `extraction.json` and `inventory.json`. Raw responses stay sealed. |

**Scope (frozen `definition-v1.toml`, SHA-256 `1bfa3f77…0aac`; decision F).** Exactly **11** companyfacts requests, one per real CIK: Apple, JPMorgan, Progressive, Realty Income, Duke Energy, Target, Chevron, GE, Boeing, Rivian and **Shell** (the negative control is included). The `small_cap_slot` entry (`cik = 0`) never produces a request. No ticker lookup. At most **44** HTTP attempts: one attempt plus up to three retries per URL (`HttpClient`'s retry policy), at 5 requests per second. A derived `definition-v1-*.toml` (small cap, D7b) is refused; WS2 has no D7b support.

**Refusals (nothing is requested, or nothing is kept):** a definition that is not the frozen file; a definition whose company list is not 11 real CIKs plus one `small_cap_slot`; a key inside the repository; a missing `cryptography` package (no fallback cipher); a working tree that is not clean; a run folder that already exists; bounds that break a rule in §3; the current time outside the window before the first request or before the final rename; any HTTP or format error after retries.

## 2. What is written, and where it is kept (decision A)

A run folder `evals/pilot/s3/runs/d7a-<UTC start>/`:

| File | Form | Git | Contents | Kept until |
|---|---|---|---|---|
| `manifest.json` | plaintext | committed | metadata only (below) | permanently |
| `extraction.sealed` | Fernet | committed | FRA's 13 metric series for the 11 companies: values, tags, provenance | permanently |
| `inventory.sealed` | Fernet | committed | the taxonomy inventory: concepts and units per company, with row counts | permanently |
| `raw/CIK##########.sealed` (11) | Fernet | **git-ignored** (`evals/pilot/s3/.gitignore`, which also re-includes the run folders that the root `.gitignore` would ignore) | each raw companyfacts body | until WS5 is published **and** the owner authorises release; mandatory backup outside the repository |
| key file | secret | outside the repository, never committed | the Fernet key | as long as the raw files, with its own backup |
| `extraction.json`, `inventory.json` | plaintext | committed only after the freeze | written by `unseal` | permanently |

The plaintext raw body is never written to disk. The 13 sealed files are listed in the manifest with their ciphertext SHA-256 and size.

**The manifest contains only** (I1–I3, decision D): the run id; the definition path and SHA-256; the code commit and a clean-tree flag; the backend id (`fernet-v1`); Python, httpx and cryptography versions; the as-of date and both UTC bounds; the run's start and end times; payloads expected and collected; total HTTP attempts and the retry limit; and, per company, its key, CIK, URL, HTTP status, attempts, retry reasons (error class names), `entityName`, raw-body size, **raw-body SHA-256 (D-1: SHA-256 of the decoded response text re-encoded as UTF-8)** and the sealed raw file's path; and, per sealed file, its **ciphertext SHA-256 and size (D-2)**.

**It never contains** FRA figures, XBRL tags, fiscal-year coverage, per-metric status, a plaintext hash of the extraction or the inventory, the SEC User-Agent, key material, or any other text from a response body. Console output follows the same rule; errors print the error class, HTTP status and URL only.

*ADR-0010 says "each sealed artifact records the backend id"; the implementation records it once, in the manifest.*

## 3. Before a D7a run (owner)

1. **D7a authorisation recorded in `docs/PROGRESS.md`**, with `as_of_date`, `as_of_utc_start` and `as_of_utc_end`: midnight to midnight `America/New_York`, written in UTC with `Z`, taken from an authoritative time-zone source (decision B). The script checks the bounds exactly and never computes daylight-saving rules: both end in `Z`; start < end; the span is exactly 23, 24 or 25 hours; the start's UTC date equals the as-of date.
2. The decisions the D7a authorisation must make (deferred, not made by WS2): the run time within the day, and what to do with the existing `.cache/`.
3. `master` checked out at the commit the authorisation names, `git status` clean, `uv sync --locked` done. `SEC_USER_AGENT` set in `.env` (never printed or recorded).
4. The computer's clock synchronised (the window check trusts the local clock).
5. A key generated outside the repository and backed up before the run:

```
uv run python evals/pilot/s3/collect.py keygen --out <path outside the repository>/s3-pilot.key
```

## 4. The run (D7a only)

```
uv run python evals/pilot/s3/collect.py collect --key-file <key> --as-of-date <YYYY-MM-DD> --utc-start <…Z> --utc-end <…Z>
```

Expected output: 11 lines `[nn/11] <key> CIK <cik>: HTTP 200, attempts <n>, <bytes> bytes, sealed`, then `collect: done, 11/11 payloads, <11–44> HTTP attempts, 13 sealed files in <folder>`. Anything else (`refused: …` or `error: …`) means nothing was kept; whether and when to retry is for the D7a authorisation to say.

## 5. After the run

1. `uv run python evals/pilot/s3/collect.py verify <run-folder> --key-file <key>` → `verify: PASS (13 ok, …)`.
2. Commit only `manifest.json`, `extraction.sealed` and `inventory.sealed` (under whatever approval the D7a authorisation gives); check with `git status --ignored` that `raw/` is ignored.
3. **Back up** the whole run folder (with `raw/`) and the key outside the repository.
4. **Verify the backup against the committed manifest before relying on it (decision A),** and again before WS4 classification needs the raw snapshot (X5 `D_FILTER_GAP` and the SOURCE_CONFLICT condition use it):

```
uv run python evals/pilot/s3/collect.py verify <backup copy of the run folder> --manifest evals/pilot/s3/runs/<run>/manifest.json --key-file <key>
```

A fresh clone has no raw files: there, `verify <run-folder> --no-raw` checks the committed sealed files only.

## 6. Unsealing (after the ground-truth freeze only; decision E)

```
uv run python evals/pilot/s3/collect.py unseal <run-folder> --key-file <key> --freeze-commit <sha> --ground-truth <path> --ground-truth-sha256 <hex>
```

All three checks must pass, or nothing is written: (1) the freeze commit is an ancestor of the current HEAD; (2) the ground-truth file at that commit has the given SHA-256; (3) the working copy of that file still has the same SHA-256. The sealed files must also verify against the manifest. The ground-truth file name and the freeze record are WS4's to define; the gate takes them as arguments. `unseal` writes `extraction.json` and `inventory.json` and refuses to overwrite them; raw responses are only ever decrypted in memory.

## 7. Blinding notes

- **The seal is procedural against the owner**, who holds the key; the unseal gate makes the order of events checkable. This limitation is stated in ADR-0010 and must be stated in the results.
- **Shell** is sealed and kept exactly like every other company (decision C). Its negative-control verdict (D5, C5) is evaluated only after unsealing.
- **Apple's 16 cells are non-blind.** Apple figures already appear in plaintext in tracked files that are frozen evidence (examples, golden fixtures, evaluation cases) and in local Phase 1 runs. WS4 records and the WS5 write-up must classify these 16 cells as non-blind; Apple stays excluded from the headline figures as the positive control. The frozen WS1 files are not changed.
- **What the blind covers:** FRA's per-cell values and tag choices. FRA's candidate tag lists and rules are public in `src/fra/data/edgar/concepts.py`.
