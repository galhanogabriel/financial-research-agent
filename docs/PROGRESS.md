# Progress log

Update at the end of every working session: what was done, what's next, open issues.

---

## 2026-10-23 — Milestone V (Validation and Portfolio Readiness), S0: README and public-readiness review

After Phase 2.5, a strategic review (owner-approved with adjustments) chose a validation and presentation milestone instead of Phase 3. Goals: know and state where the FRA's figures can be trusted, present the project accurately, and build the owner's hands-on understanding. Zero additional spending; no live LLM calls; the repository stays private.

### Milestone V plan
- **S0** README and public-readiness review (this entry) · **S1** minimal offline CI (GitHub Actions, free allowance) · **S2** curated example reports and an offline replay demo · **S3** financial-correctness pilot on about 12 stratified companies (SEC data only; company list, method and classification rules approved before collection) · **S4** attribution investigation on recorded reports (no validator change) · **S5** results write-up.
- **Learning** is built into the stages: short predict, break and diagnose exercises on traces, financial data and common failures.
- **Out of scope:** new agent features, persistent sessions, a web UI or hosting, new financial data types, CVM, RAG, validator or evaluator changes, paid API use, live evaluation re-runs, publishing `runs/` or release archives.

### Review process (owner-approved, 2026-10-23)
| Tier | Covers | Process |
|---|---|---|
| 1, low | Documentation, presentation, examples index, learning notes | One approval covers plan, diff, commit, push and fast-forward; lightweight checks (scope, links, line endings, sensitive data, test collection) |
| 2, medium | CI configuration, new scripts or tests that do not change runtime behaviour, published artifacts | Approve a short plan; one review of the result (offline suite and CI green), which also authorises commit, push and merge |
| 3, high | Runtime behaviour, data mapping, validator or evaluator, prompts, frozen artifacts and baselines, security remediation, publication, any live call | Design and alternatives first, explicit approval, regression gate, ADR where a hard rule is involved, learning note |

Always: frozen artifacts and tags untouched without Tier 3 approval; hard rules; one branch per stage; fast-forward merges only; escalate when a change exceeds its tier.

### S0 done (branch `milestone-v/s0-readme`)
- **README rewritten:** current status, three entry points, exact scope (13 metrics, 10 indicators, annual US-GAAP USD), how it works, the live evaluation evidence and what it does not show (data retrieved live for seven large companies only; one model on the free tier; small samples), limitations, setup, commands, the AI-assisted development process, roadmap with Milestone V.
- **Public-readiness review** (`docs/reviews/PUBLIC-READINESS-2026-10.md`), inspection only: all 43 commits on every ref scanned without printing values. No real key, SEC User-Agent value, `.env`, database, cache or run folder in history; the local `runs/` and `.cache/` hold neither. Open findings: **F1** personal email address in the metadata of the first 20 commits (options: accept, or a fresh public repository; rewriting history is not recommended because it breaks the frozen tags); **F3** synthetic key-shaped strings in the redaction test may trip public scanners. F2 (a redundant bundle file in history) accepted; F7 (GitHub settings) not checked.
- No source, test, case, result, baseline or tag changed; 829 tests collected offline.

### Next
- S1 proposal for owner approval. Publication decisions (F1, F3, license holder, provider terms, GitHub settings) remain open and separate.

### S1 (branch `milestone-v/s1-ci`): minimal offline CI, 2026-11-04/05 — done; merged into `master` by fast-forward at `192b235`, CI green on `master`
- **Workflow** `.github/workflows/tests.yml`: Ubuntu 24.04; on pushes to `master` and `milestone-v/*`, pull requests and manual dispatch; `permissions: contents: read`; no secrets. `actions/checkout` v7.0.1 and `astral-sh/setup-uv` v10.3.0 pinned to full commit SHAs (both at least two weeks old), `uv` 0.12.19 (the local version). `uv sync --locked` fails if `uv.lock` does not match `pyproject.toml`; the test step runs `uv run --no-sync` with `UV_OFFLINE=1`.
- **Network guard (defence in depth, not isolation):** the test step points the upper-case proxy variables at a closed local port (Python reads them in either case on Linux; a first version that also set the lower-case names was rejected by GitHub before any job ran, because workflow `env` names are compared case-insensitively), so clients that honour them (httpx, urllib) fail instead of reaching the network. Code that opens sockets directly or ignores proxy variables is not blocked; the guarantee still rests on the rule that tests use fakes.
- **Skip classification:** the suite has one skip path, `tests/regression/test_golden_runs.py` when no golden fixtures exist. The fixtures are committed, and it did not fire in CI (0 skipped). Every other `runs` reference uses pytest's `tmp_path`. No test reads `runs/`, `.cache/`, `.env` or real credentials (`test_config` sets fake values with `monkeypatch`). One test needs git history: `test_evaluator_v3.py::test_workflow_expect_tables_are_byte_identical_to_83e0332` reads `evals/cases` at commit `83e0332`.
- **Local simulation** (fresh clone, no `runs/`, `.cache/` or `.env`, API key and User-Agent variables removed, proxy guard on, uv offline from its cache): 829 passed, 0 skipped, 40 s of tests, 47 s in all. `uv lock --check` consistent. Windows only: WSL is not installed, so the first CI run is also the suite's first run on Linux.
- **Validation:** stdlib structural checks (indentation, top-level keys, full-SHA pins, read-only permissions, no secrets, LF). `actionlint` was not run (downloading it was blocked as external code); GitHub's own parser validates the file on the first push.
- **CI runs (results read by the owner from the GitHub Actions logs):**
  - `1b4f29e`: rejected before any job ran ("invalid workflow file": the lower-case proxy names duplicated the upper-case ones). Fixed in `284abef`.
  - `284abef`: 828 passed, 1 failed. The test above failed with git exit 128: `actions/checkout` fetches one commit by default, so `83e0332` was absent. Reproduced locally with a depth-1 clone; a full clone passed. Fixed in `2a4c438` with `fetch-depth: 0` (the full history is about 570 KiB). Not a Linux compatibility issue: the other 828 tests passed on Linux at the first attempt.
  - **`2a4c438`, green:** job `offline-tests` succeeded; pytest `829 passed in 3.61s` (pytest's own timing of the test session), **total job duration 12 s** (checkout, uv and Python setup, locked install and tests); no failures, no skips.
  - **Deliberate-failure check:** temporary branch `milestone-v/s1-ci-failcheck` (`bb1d618`, one `assert False` test) — CI failed as intended: `1 failed, 829 passed in 4.46s`, exit code 1, the only failure `test_ci_reports_this_failure`. The branch was deleted locally and on `origin`; it was never merged.
  - **`master` at `192b235`** (after the fast-forward merge, owner-approved): workflow succeeded; pytest `829 passed in 4.86s`; no failures. The first CI result on the default branch.
- **Lessons:** a workflow file can be valid YAML and still be rejected by GitHub's own rules, and a local fresh clone is not a CI checkout: it has full history, CI does not by default. Both were found by the first real runs, not by local checks.
- No README badge (the repository is private). No source, test, case, result, baseline or tag changed.

### S2: example reports, offline demo and evidence work, 2026-11-05/10 — WS1 done; WS2 done; WS3 done
- **Scope (owner-approved, option C):** the recorded S2 (curated examples and an offline demo) plus two evidence items. Three workstreams, each on its own branch with its own review checkpoint: **WS1** reliability profile (`milestone-v/s2-reliability`), **WS2** five examples and the offline demo (`milestone-v/s2-examples`), **WS3** targeted tests for untested error paths (`milestone-v/s2-targeted-tests`). All three are done, each merged into `master` by fast-forward (records below). Tier 2 throughout; $0; no runtime change.
- **Preflight (2026-11-06):** `master` = `origin/master` = `a1da969`, clean tree; tags unchanged (`phase1-baseline-v1` `87fabce`, `phase1-baseline-v2` `7e6f461`, `phase2.5-complete` → `157dc8a`); no frozen path changed since `157dc8a`. CI on `master` at `a1da969` (the docs-only commit), read by the owner: success, `829 passed in 3.74s`.
- **Assessment evidence (offline, not committed):** line coverage of `src/fra` 96.7% (3,874 of 4,008 lines), measured with the standard library's `sys.monitoring` because a coverage package would be a new dependency.
- **Corrections made while planning:** the 253 outage retries are `SourceUnavailable` in the trace, which covers both 5xx responses and network errors (the retry event records no status), so they are not all known to be 503s; the calendar-year fallback of fiscal-year labelling is already tested, and the untested branches are the near-match within 7 days (52/53-week years) and the empty-labels fallback.
- **WS1:** `evals/reliability_profile.py` (offline, stdlib only, prints Markdown, writes nothing) and its tests; `docs/reviews/RELIABILITY-PROFILE-2026-11.md`, every figure printed by the script, each labelled measured, inferred or estimated. Main facts: 184 run folders (2026-09-28 to 2026-10-20); 256 retries, all on the LLM endpoint; only 33 SEC requests went to the network (all 200; 277 came from the cache), so "no SEC retries" is a small sample; 16 runs unfinished, of which 3 are probes and 12 of the other 13 ended on HTTP 503 as recorded by their evaluation; costs are estimates (the free tier billed nothing). Input fingerprint `dee31b6b…ea26b`.
- **WS1 done:** commits `f7d2a8f`, `b99548b`, `635aa54`, merged into `master` by fast-forward at `635aa54` (owner-approved). CI on `master`, read by the owner: run `42632599209`, workflow "master tests", success, `832 passed in 4.09s`. Tags, frozen paths and the local `runs/` unchanged.
- **WS2 (branch `milestone-v/s2-examples`, from `635aa54`):** `examples/` holds five examples in six run folders (example 05 has one folder per chat turn), copied from the local `runs/` with CRLF replaced by LF and nothing else changed: workflow in English (`20261016-161232`) and Portuguese (`20261016-162356`), an advice request (`20261016-164636`), an agent clarification (`20261016-170334`), all from the Phase 2 campaign at `df1b49a`; a chat follow-up (`20261020-161621`, `20261020-161715`) from the Phase 2.5 evaluation at `ae0a9de`. Each run folder adds `trace.txt` (the `fra trace` output) and each example a `README.md`; `examples/README.md` (index), `SOURCES.md` (provenance and the SHA-256 of each original and copy) and `DEMO.md` (offline walkthrough). `tests/regression/test_examples.py` (14 tests): each `trace.txt` equals `format_trace`, no file contains an email, key shape, absolute path or User-Agent string (generic patterns only; checks against the owner's real values were run locally and not committed), and the index and provenance cover every example. README: one link to `examples/`, and the stale offline test count (829) corrected to 846 (owner-authorised).
  - **Owner decisions (D1–D5):** keep the reports' "Generated" line with its time-zone name ("Hora oficial do Brasil") and document it; the examples stay recorded outputs, not golden fixtures (the demo's re-execution is the golden replay); committed redaction tests use generic patterns only; this entry records WS1; copies are LF-normalised with both hashes recorded.
  - Not re-executed: the examples come from older code and are not replayed; they are a selection of passing runs, and the index points to the full evaluation results.
- **WS2 done:** commits `8707478`, `f0def0d`, `a6b1239`, `50f1d53`, merged into `master` by fast-forward at `50f1d53` (owner-approved, 2026-11-10; no merge commit). CI on the branch: run `42683160300`, success, `846 passed in 3.35s`. CI on `master`: run `42825442402`, workflow "tests", success, `846 passed in 4.77s`. Tags, frozen paths and the local `runs/` unchanged; branch `milestone-v/s2-examples` kept.
- **WS3 (branch `milestone-v/s2-targeted-tests`, from `54d93bf`), owner-approved with the optional configuration tests:** 15 tests added to four existing files, no production code changed. `test_http.py` +5: a timeout retried then successful; timeouts ending in `RequestTimeout` after 4 attempts; network errors retried then `SourceUnavailable` with no status; a `Retry-After` HTTP date falling back to the normal backoff; invalid JSON raising `SourceFormatError` and not being cached. `test_edgar_normalize.py` +5: companyfacts without `facts`; a malformed fact row naming its tag; a malformed date skipped when labelling fiscal years; the empty-labels fallback; a period end within 7 days of a fiscal-year end taking that year's label across a calendar-year boundary (52/53-week years). `test_validate.py` +1: an unknown source cited in the summary. `test_config.py` +4: the `SEC_USER_AGENT`, `LLM_API_KEY`, invalid-choice and non-numeric-limit errors, using `monkeypatch` and `env_file=None`.
  - **Results:** the four files 41 → 56 tests; offline suite 846 → 861 passed. Line coverage of `src/fra` (stdlib `sys.monitoring`, not committed) 96.7% → 97.4%; every targeted line is covered; `normalize.py` 100%. Each test failed against a deliberate break of its branch (17 mutants, in a throwaway clone; `src/` here never edited). No test revealed a defect.
  - **Excluded:** S2-F1 (no numeric `Retry-After` case of any kind: negative, zero, `nan`, infinity); the five uncovered areas outside the approved list (`http.py` rate-limiter wait and cache clear, two validator branches, `config.llm_host`), left for a separate decision.
- **WS3 done:** commits `1d57d39`, `93934bd`, `62d7671`, `ac6bd7d`, `0702b74`, merged into `master` by fast-forward at `0702b74` (owner-approved, 2026-11-10; no merge commit). CI on the branch: run `42867288555`, success, `861 passed in 5.90s`. CI on `master`: run `42879778080`, workflow "tests", success, `861 passed in 4.03s`. Tags, frozen paths and the local `runs/` unchanged; branch `milestone-v/s2-targeted-tests` kept.
- **Open finding S2-F1 (owner decision: record only; no test, no fix in S2):** `fra.data.http.backoff_delay` passes a `Retry-After` value of a negative number or `nan` straight to `time.sleep`, which raises `ValueError` for both, so such a header would end a request with an untyped error instead of a retry. Found by reading the code and checked in plain Python; low severity (no recorded run contains such a header). Any fix is a runtime change (Tier 3) and needs a separate decision.

### S3 planning decisions (owner-approved 2026-11-12 and 2026-11-13) — planning complete; execution not started
S3 is part of Milestone V, not Phase 3. The owner approved D1–D6, D8–D10 and D12 below; **D12 is approved but not active** (no manual SEC browsing is authorised yet). **D7 and D11 are open.** These are planning decisions only: they authorise no implementation, data collection, browsing by anyone, runtime change or spending. Each execution workstream needs its own authorisation at its own tier.

- **D1 Sample, 12 companies (CIKs read from the local SEC ticker cache fetched 2026-10-20):** Apple 320193 (positive control, excluded from the headline figures), JPMorgan Chase 19617 (bank), Progressive 80661 (insurer), Realty Income 726728 (REIT), Duke Energy 1326160 (utility), Target 27419 (52/53-week year ending in January), **Chevron 93410** (energy, NCI; replaces ExxonMobil), General Electric 40545 (spin-offs and recasts), Boeing 12927 (negative equity), Rivian 1874178 (losses), one small cap (not yet selected), Shell plc 1306965 (negative control: 20-F, IFRS).
  - **Small cap:** selected only after the owner has verified every eligibility criterion; no candidate is selected yet. Candidates: Utah Medical Products 706698, Escalade 33488, Ultralife 875657, Lakeland Industries 798081 (CIKs verified; criteria 2–6 unverified for all four). Criteria: (1) domestic 10-K filer, US-GAAP in USD, in the SEC ticker file; (2) filer category "Accelerated" or "Non-accelerated" on the latest 10-K cover, not "Large accelerated"; (3) at least five consecutive timely annual 10-Ks, no restatement in progress, no going-concern doubt; (4) operating company with a classified balance sheet, not a SPAC, fund or shell company; (5) a sector not covered by the other 11; (6) inclusion implies no view of the company and no conflicting holding of the owner.
- **D2 Depth:** full depth, 176 cells (11 in-scope companies × (13 metrics for the latest fiscal year + revenue, net income and operating cash flow for the oldest of the last five fiscal years)), plus Shell's 13 out-of-scope cells. Estimated owner workload about 13–16 hours.
- **D3 Ground truth:** the figure in the most recent annual 10-K or 10-K/A presenting the period, filed on or before the as-of date; face statements first, then notes; 8-K recasts excluded.
- **D4 Method:**
  - **Two independent dimensions per cell.** N (numeric extraction): `N_MATCH`, `N_MISMATCH` (subtype, first that fits: scale, sign, sign_scale, year_label, vintage, unexplained), `N_CORRECT_ABSENT`, `N_FALSE_ABSENT` (subtype zero), `N_SPURIOUS`, `N_NA`. D (definition fit, decided from FRA's concept regardless of N): `D_FIT` (FRA's concept is exactly the concept of the ground-truth line's fact, in a context without dimensions), `D_EQUIVALENT` (different concept with identical scope, owner's written reason required; default `D_MISFIT`), `D_MISFIT` (subtypes nci_included, current_portion_included, partial_revenue, dimensional_context, other; always for `N_SPURIOUS`), `D_CANDIDATE_GAP`, `D_FILTER_GAP`, `D_NA`. A numerical match never establishes definition fit.
  - **Summary class, a fixed function of (N, D):** MATCH + FIT/EQUIVALENT → CORRECT; MATCH + MISFIT → COINCIDENTAL_MATCH; MISMATCH + FIT/EQUIVALENT → SOURCE_CONFLICT if every SOURCE_CONFLICT condition holds, else WRONG_VALUE; MISMATCH + MISFIT and SPURIOUS + MISFIT → DEFINITION_MISMATCH; CORRECT_ABSENT → CORRECT_MISSING; FALSE_ABSENT → FALSE_MISSING; N_NA → AMBIGUOUS; Shell → OUT_OF_SCOPE_OK, _FAIL or _INCONCLUSIVE. Exactly one summary class per cell; both dimensions kept.
  - **Measures:** numeric accuracy = (N_MATCH + N_CORRECT_ABSENT) ÷ scorable; strict accuracy = (CORRECT + CORRECT_MISSING) ÷ the same denominator (COINCIDENTAL_MATCH counts as an error). Scorable = in-scope cells excluding the Apple control, AMBIGUOUS and SOURCE_CONFLICT; those two are reported as counts with lower and upper bounds on both measures. Also reported: definition-fit rate ((D_FIT + D_EQUIVALENT) ÷ cells where FRA and the ground truth both have a value), the N × D matrix in counts, per-stratum, per-metric and per-hypothesis tables, adjudicated and equivalence-judged counts, Apple and Shell separately. No accuracy threshold.
  - **Tolerance:** `|FRA − GT| ≤ p/2` inclusive, both in USD, with `p = m × 10^(−d)` (m = the statement's unit multiplier, d = decimal places printed in that figure). Parentheses or a leading minus mean negative; anything else is recorded as an anomaly for the owner. Printed sign kept, except capex, compared as a positive magnitude. Scale: some k ∈ {±3, ±6, ±9} with `|FRA / 10^k − GT| ≤ p/2` (sign_scale likewise with −FRA). Indicators recomputed offline from the ground-truth inputs and compared at 4 significant figures.
  - **Dashes and blanks are never assumed to be zero:** the owner records zero, not_applicable or not_presented (→ no line) or undeterminable (→ ambiguous), with the evidence.
  - **SOURCE_CONFLICT** requires N_MISMATCH with D_FIT and all of: same filing accession; the Inline XBRL fact read on the ground-truth line itself; same concept; same period and no dimensions; USD; FRA's value equal to that fact in the snapshot; the fact's value after its scale and sign attributes differing from the displayed figure. A different filing, period, concept or a dimensional context goes to the other classes; if the conditions cannot all be established, the class is WRONG_VALUE with the flag `sc_unverifiable`.
- **D5 Shell control:** OUT_OF_SCOPE_OK only if all hold: collected by CIK; HTTP 200 with the response's SHA-256; `entityName` "Shell plc"; a non-empty `ifrs-full` section; no `us-gaap` USD annual facts under any candidate tag; all 13 metrics `not_reported`. A collection failure or a failure of the HTTP, name or `ifrs-full` check gives INCONCLUSIVE; any figure gives OUT_OF_SCOPE_FAIL.
- **D6 Collection script (design only):** a script under `evals/` that calls the existing EDGAR provider through `HttpClient`, takes CIKs (no name resolution), records the taxonomy inventory of every company, and has offline tests with a fake transport; Tier 2. **Approving the design does not authorise implementing it or starting WS1.**
- **D8 Evidence committed:** extracted values, provenance, hashes and the taxonomy inventory. Raw companyfacts responses are not committed.
- **D9 Blind protocol:** the cell list comes from the frozen pilot definition, not from FRA's output; the owner records the ground truth, including the Inline XBRL fact on each ground-truth line, before seeing FRA's values. Equivalence judgments (`D_EQUIVALENT`) are the one non-blind step and are flagged.
- **D10 Findings:** recorded only; no runtime fix is authorised. Observation **O-1** (the cached ticker file maps `XOM` to CIK 2115436, "ExxonMobil Holdings Corp", and no longer lists CIK 34088) is a registrant-resolution observation, kept separate from the financial-extraction findings and outside every accuracy figure.
- **D12 Manual SEC browsing (Tier 3, option A). Status: Owner-approved — pending explicit owner activation; validity period not started.** **No manual SEC browsing is authorised until the owner activates D12.**
  - **Approved scope:** only the owner, manually, in the owner's own browser; SEC annual filings and Inline XBRL viewers of the approved pilot companies, and the cover pages of the four small-cap candidates solely to verify their eligibility. Not covered: browsing by Claude, automated browsing, scripts, automated requests, downloads into the repository, other companies or activities, and automated SEC collection (D7, separate and not authorised).
  - **Approved duration:** exactly 45 elapsed 24-hour periods (45 × 24 hours) from the effective activation timestamp, in `America/Sao_Paulo`.
  - **Activation:** only by a separate, explicit owner instruction. This record, its commit and its recording date are not the activation. On activation, the activation timestamp (`America/Sao_Paulo`) and the expiry (activation timestamp + 45 × 24 hours) are recorded here, and only then does the period run. If the owner never activates D12, it stays inactive until a new owner decision.
  - **Activation timestamp:** none (not activated). **Expiry:** none (not calculated until activation).
  - **Activated (recorded 2026-11-30; supersedes the "not activated" statements above, kept as history):** activation timestamp `2026-11-30T10:08:10-03:00`, expiry `2027-01-14T10:08:10-03:00` (`America/Sao_Paulo`). Record: "S3 D12 activation" below.
  - **Tier 3 requirements for D12:** design and alternatives (options A and B) and explicit owner approval: done. ADR: not required (no hard rule changes). **Regression gate: not applicable to D12**, because the activity is manual reading by the owner and makes no repository, source-code or runtime change, so there is nothing for a gate to test; this applies to D12 only and is not a general exemption from the Tier 3 policy. Learning note: `docs/LEARNING_NOTES.md` §29.
  - **Amendment D12-A1 (proposed scope extension for small-cap screening and pilot filing location):** only its item **B.2** (annual periods and screening window) is owner-approved; the rest of D12-A1 is pending. See "S3 pre-WS1 decisions recorded so far" below. D12's status above is unchanged.
- **Open — D7 Live SEC collection: not approved.** The run (about 12 companyfacts requests) needs a separate explicit Tier 3 authorisation, including the run date and the as-of date.
- **Open — D11 Frozen-evidence status of the pilot results:** undecided until results exist.
- **Execution workstreams, each on its own branch and each needing its own authorisation:** WS1 pilot definition frozen before any collection (Tier 1/2); WS2 collection script and offline tests (Tier 2); WS3 live collection (Tier 3, D7); WS4 ground truth and classification by the owner (manual browsing only after D12 is activated); WS5 write-up (Tier 1). None has started.

### S3 pre-WS1 decisions recorded so far (owner-approved 2026-11-17)
Recorded so that these two approvals survive compaction and handoffs. This is a documentation record only: it authorises no workstream, no collection and no browsing. The approval date is not a D12 activation and assigns no D12 timestamp. **This entry records exactly two approvals; no other pre-WS1 item is recorded or approved by it.**

- **C10 / J10 (line-selection guide, long-term debt): approved, wording verbatim.** The approval includes the G3 note fallback in J10(b). **J9 is unchanged** (and, like the rest of C10, still pending). J10 refers to G3, G4, G7, G1–G8 and J9, which remain pending; if any of them changes, J10 must be re-checked against it.
  > **J10. Selecting the non-current debt total.** Lease liabilities (finance and operating) are disregarded throughout. They are never selected, never counted as a debt line, and never create a competing total. Debt components are never summed, and the year-by-year amounts in a maturity table are never added up (G4).
  >
  > **(a) Classified balance sheet: the face rule.** An eligible face line sits in non-current liabilities and is either (i) a printed subtotal of the non-current debt lines, or (ii) the only non-current debt line on the face. If exactly one face line is eligible, select it; the debt note is not consulted (G3).
  >
  > **(b) Debt-note rule.** Applies when the balance sheet is unclassified (J9), or when it is classified but no face line is eligible under (a) (G3: a note may supply a printed consolidated total the face lacks). An eligible note total is a single printed total in the debt note that is labelled or presented as consolidated debt that is non-current or due after one year, excluding current maturities.
  >
  > **(c) `not_presented`:** no line or total is eligible under the applicable rule, (a) or (b). The face label is recorded in `notes` (J9).
  >
  > **(d) `undeterminable`:** two or more lines or totals are eligible under the same applicable rule, their printed amounts differ, and G1–G8, J9 and this rule do not choose between them (G7). If the eligible totals print the same amount, select it and record every label; that is not a genuine conflict.
  - **Example 1, `not_presented`:**
    - An insurer's unclassified balance sheet shows one "Debt" line, so rule (b) applies.
    - The debt note lists each borrowing, a "Total debt" that includes current maturities, and a maturity table by year.
    - No total is labelled as non-current or due after one year, and the maturity years must not be added up.
    - Result: `not_presented`, with "Debt" recorded in `notes`.
  - **Example 2, `undeterminable`:**
    - An unclassified balance sheet, so rule (b) applies.
    - The debt note prints two consolidated totals: "Long-term debt due after one year, at carrying amount" and "Total principal due after one year". Their amounts differ.
    - Both are eligible, and the guide doesn't say whether carrying amount or principal applies.
    - Result: `undeterminable`.
- **D12-A1 item B.2 (annual periods and screening window): approved, wording verbatim**, including three explicitly approved proposals: (1) the **earliest duplicate original 10-K** determines timeliness; (2) five consecutive annual periods use the **358–372-day** interval (365 ± 7; a pilot-selection rule, not FRA's runtime 350–380-day filter); (3) a **10-KT or a fiscal-year change** within the five latest periods is a **criterion 3a failure**. B.2 adds no browsing pages: it uses only the filing-history and filing-index pages of D12-A1 item B.3(a)–(b). The rest of D12-A1 (candidates and order, permitted pages, criteria 1–6 including 3a, 3b and 4, pilot filing location, evidence log, restrictions) remains **pending**, as does E2. The criteria referred to below are D1's six small-cap eligibility criteria as worded in D12-A1. The as-of date is the one D3 and D7 refer to.
  > **B.2 Annual periods and screening window.**
  > (i) From the filing-history list and filing-index pages, list every 10-K, 10-K/A and 10-KT filed on or before the as-of date, with its Filing Date and Period of Report.
  > (ii) **Annual fiscal period:** each distinct Period of Report among the original **10-K** filings. A 10-K/A never creates a period. It is attached to the period whose Period of Report it carries, and is assessed only under criterion 3b. A 10-KT (transition report) is not an annual fiscal period.
  > (iii) **Period filing:** for each period, the original 10-K. If two or more original 10-Ks carry the same Period of Report (a duplicate submission), the one with the earliest Filing Date is the period filing, and every accession is recorded. The period filing's cover and Filing Date are used for criteria 2 and 3a. A later 10-K/A does not change the period's Filing Date or Period of Report for criterion 3a.
  > (iv) **The five latest periods:** the five most recent distinct annual fiscal periods. They are consecutive if each Period of Report falls 358–372 days (365 ± 7) after the one before it.
  > (v) **Outcomes for criterion 3a(iii):**
  > - **Fail:** the complete filing history shows fewer than five annual fiscal periods; or a 10-KT, or a gap outside 358–372 days (a fiscal-year change), falls within the five latest periods.
  > - **Unverifiable:** the filing history cannot be viewed completely back to the fifth-latest period; or a 10-K/A carries a Period of Report matching no original 10-K.
  > (vi) **Latest 10-K:** the period filing of the most recent annual fiscal period.
  > (vii) **Screening window:** from the Period of Report of the fifth-latest annual fiscal period through the as-of date. It applies to criteria 3b and 4(iii).
  > (viii) Any criterion that cannot be established from these pages is `unverifiable`, which counts as not met.
  - **Relationship to other steps (owner-approved gate context; not part of B.2):** the as-of date is fixed when D7 is authorised and run, so screening can only happen after D7a and after D12 is activated. A candidate that passes screening becomes a pilot company only when the owner's selection is committed in WS1b; only then may D7b, if authorised, collect it.
- **Still pending (not approved by this entry):** M1; C10 G1–G8, J1–J9 and J11, and the ambiguity defaults A-J1, A-J3 and A-J7; C11 (accuracy table, P1, P2, event rules, R2, R6); E2; the rest of D12-A1. D11 stays open until results exist. *(Status at 2026-11-17. M1, C10 G1–G8, J1–J9, J11, A-J1, A-J3, A-J7 and the C11 items listed here were approved on 2026-11-18: see the next entry. E2 and the rest of D12-A1 are still pending.)*
- **Authorisation boundary (unchanged):** WS1, WS2, WS3, WS4 and WS5 are not authorised or started. D7, including D7a and D7b, is not authorised. **D12 remains inactive**: approving D12-A1 or any part of it does not activate D12 and does not start its 45-day period. No activation timestamp or expiry is assigned.

### S3 pre-WS1 decisions K-0 to K-5 (owner-approved 2026-11-18)
Recorded so that these approvals survive compaction and handoffs. Documentation only: **this approval does not authorise WS1** (which needs its own explicit Tier 2 authorisation), any other workstream, D7 (D7a, D7b) or any SEC activity, and it does not activate D12. J10 and D12-A1 item B.2 were approved and recorded in the previous entry and are **not** re-approved here. Sources of the wording: K-0 quotes the owner's own approval messages; K-1 to K-5 are the proposals of the consolidated pre-WS1 checkpoint, approved as proposed (K-5 with the owner's X6 qualification).

**K-0. C1–C9, the C11 approach and E1 (approved earlier in conversation; recorded now, owner's wording):**
- **C1:** "Indicators appear only in a secondary, unscored table. They are excluded from the 176 metric cells and all accuracy measures."
- **C2:** "The as-of date is the D7a collection run date, expressed as a US Eastern calendar date. The actual date will be fixed in the separate D7 authorization."
- **C3:** "Small-cap screening order is Utah Medical Products → Escalade → Ultralife → Lakeland Industries. Stop at the first candidate meeting all approved criteria. If none qualifies, do not substitute another company."
- **C4:** "Recheck every non-CORRECT cell. Additionally, blindly re-read 20% of CORRECT cells, with a minimum of 10, capped at the available population. Use: `n = min(N, max(10, ceil(0.20 * N)))`. Draw deterministically with `random.Random(20261116).sample(sorted(correct_ids), n)`."
- **C5:** "Shell receives both per-cell outcomes and a company-level negative-control verdict. No manual ground truth is needed if all negative-control conditions can be verified from the collected data." **Confirmed mapping:** each cell is OK if FRA reports `not_reported` and FAIL if FRA gives a figure; all 13 cells are INCONCLUSIVE if the HTTP, name or `ifrs-full` check fails; the company verdict is OK only if every check passes and all 13 cells are OK.
- **C6:** "Hypotheses are risk factors, not predicted outcomes or scoring rules. Remove H-CAPEX." **Confirmed list:** H-CTRL+, H-CTRL−, H-BANK, H-INS, H-REIT, H-UTIL, H-5253, H-NCI, H-RECAST, H-NEGEQ, H-LOSS, H-SMALL and H-LTD, each to be written as a risk factor. *Gap:* the risk-factor wording of each hypothesis has not been drafted; WS1 drafts it for owner review, and no prediction wording is approved here.
- **C7:** "WS1 is Tier 2: documentation, TOML, and offline tests, with no runtime changes."
- **C8:** "Retain the already recorded CIKs. Do not re-read the cache without a specific reason."
- **C9:** "Freeze using the commit SHA and SHA-256 hashes recorded in PROGRESS. Do not create an additional tag."
- **C11 approach:** "The owner approved the proposed fiscal-year/period-based join-key approach." (Made operational by K-4.)
- **E1:** "a filer relying on a valid extension fails the pilot's ordinary-timeliness criterion. Make explicit that this is a pilot-selection rule, not a claim that the filing was legally late." (Part of D12-A1 criterion 3a, whose remaining wording is still pending.)

**K-1. M1: the D4 formulas are kept unchanged.** Numeric accuracy = (N_MATCH + N_CORRECT_ABSENT) ÷ scorable; strict accuracy = (CORRECT + CORRECT_MISSING) ÷ the same denominator. COINCIDENTAL_MATCH is correct for numeric accuracy and an error for strict accuracy. This keeps the two dimensions independent: N measures whether the number was extracted for the right cell, D whether FRA's concept fits the ground-truth line.

**K-2. C10 line-selection guide: G1–G8, J1–J9, J11 and the per-metric table** (J10 was approved earlier; see the previous entry).
- **G1** Use only the registrant's own consolidated statements. Never subsidiary-registrant statements in combined filings, parent-only schedules or segment tables.
- **G2** Use the filing chosen by D3, and the column for the cell's period, including any recast or "as adjusted" column that filing presents.
- **G3** Face first, then notes. A note may be used only for a printed consolidated total the face doesn't show. Never segment totals, MD&A, non-GAAP tables or "selected financial data".
- **G4** No arithmetic. If no single printed line meets the definition, record `not_presented`. Never add, subtract or derive a figure.
- **G5** Record the figure, sign, decimals and unit header verbatim. Dashes and blanks go in `presence`, never as 0.
- **G6** `not_applicable`: the business model has no such concept. `not_presented`: the concept exists but no qualifying line is printed. Both are scored identically; the distinction is kept for reporting.
- **G7** (as amended by X2, K-5) Two or more printed lines each plausibly meet the rule and the guide doesn't decide → `undeterminable` (AMBIGUOUS); describe the candidates in `notes`. If the plausible lines print the same amount, select it and record every label; that is not a genuine conflict.
- **G8** Click the selected figure itself in Inline XBRL and record its concept, dimensions, scale and sign. Never search for a "better" fact.

| J | Wording | Ambiguous example → outcome |
|---|---|---|
| J1 | "Select the printed total of operating revenues. If the face adds non-operating other income or equity-method income into a larger total, select the operating-revenue total above it." (Scope of "other income": X6, K-5.) | Face: "Sales and other operating revenues" → "Income from equity affiliates" → "Total revenues and other income". Select the first line. |
| J2 | "For a bank, select the printed 'Total net revenue' (noninterest revenue plus net interest income). Gross interest income is never substituted. If no such total is printed, `not_presented`." | Face shows "Total noninterest revenue" and "Net interest income" but no total → `not_presented` (G4: no sum). |
| J3 | "Select a line explicitly labelled operating income (or an equivalent wording) as printed, even if it appears below other income. Record the anomaly flag `oi_position`." (Equivalent wordings: A-J3.) | Face: … "Other income" → "Operating income" → "Interest expense". Select "Operating income" and set `oi_position`. |
| J4 | "Select net income attributable to the parent, before preferred dividends. Never the 'available/applicable to common' line." | Face: "Net income", then "Net income applicable to common stockholders", no NCI line → select "Net income". |
| J5 | "If no single consolidated operating cash flow total is printed, `not_presented` with anomaly `ocf_split`." | Face prints "…from continuing operations" and "…from discontinued operations" only → `not_presented`. |
| J6 | "Capex is cash paid for PP&E the company uses in its own operations. Excluded: acquisitions of real estate or other income-producing properties, and development, redevelopment or improvement spending on property held for lease or sale. Included: construction or development spending on the company's own operating assets (a utility's plant, a manufacturer's factory), but only when it is part of the printed PP&E line. A separate development line that is not labelled as PP&E, next to a PP&E line, makes the cell `undeterminable` (G7). For a REIT, only a separately printed line for non-real-estate PP&E counts; otherwise `not_presented`." | A REIT's investing section shows "Investment in real estate", "Development of real estate" and "Improvements to real estate", with no PP&E line → `not_presented`. |
| J7 | "If the only capex line's face label states that it includes software or other intangibles together with PP&E, and no PP&E-only amount is printed on the face or as a consolidated total in a note (G3), record `not_presented` with note `combined_ppe_software`. A generic label ('Capital expenditures') whose face label states no such combination is accepted." (Notes: A-J7.) | Face: "Purchases of property, equipment and software", and no note gives the PP&E-only amount → `not_presented`. |
| J8 | "Select the printed parent equity total, preferred stock included when the printed parent total includes it. Never compute total equity − NCI." | Face: "Total [Company] stockholders' equity" (including preferred), then "Noncontrolling interests", then "Total equity" → select the first. |
| J9 | "On an unclassified balance sheet, the face 'Long-term debt' line is not selected. Use a printed non-current total from the debt note; otherwise `not_presented`. Record the face label in notes." | An insurer's balance sheet shows a single "Debt" line, and its note has a maturity table but no 'non-current' total → `not_presented`. |
| J11 | "'Cash and due from banks' is not cash and cash equivalents: it is a subset (currency and non-interest-bearing balances due from banks) and excludes interest-bearing deposits and other cash equivalents. Unless the balance sheet prints a line labelled 'Cash and cash equivalents', a bank's cash cell is `not_presented`, with the printed cash lines' labels recorded in notes." | A bank's balance sheet shows "Cash and due from banks" and "Deposits with banks", with no subtotal → `not_presented`. |

Per-metric table (descriptions in brackets quote `fra.data.provider.METRICS`):

| Metric | Select | Never substitute | If absent | Rules |
|---|---|---|---|---|
| revenue ("Total revenue / net sales") | the income-statement total of operating revenues | segment sums; contract-revenue note figures when the face shows a larger total; totals that add other income or equity-method income | `not_presented` | J1, J2, A-J1, X6 |
| gross_profit ("Revenue minus cost of revenue") | a printed gross profit or gross margin line, in currency | revenue − cost (G4); a percentage | `not_presented` / `not_applicable` (G6) | — |
| operating_income ("EBIT-like") | a printed operating income (or equivalent) line | pre-tax income; computed EBIT; segment or adjusted figures | `not_presented` | J3, A-J3 |
| net_income ("attributable to the parent") | the parent-attributable line, or "Net income" if the face shows no NCI split | including NCI; continuing operations only; "to common"; comprehensive income | `not_presented` | J4 |
| operating_cash_flow ("Net cash … operating activities") | the single consolidated total | the continuing-operations subtotal | `not_presented` + anomaly | J5 |
| capex ("Cash paid for PP&E") | the PP&E purchase line, verbatim (D4 compares magnitude) | total investing; acquisitions; separate intangibles or software lines; netted proceeds | `not_presented`; 2+ PP&E lines with no total → `undeterminable` | J6, J7, A-J7 |
| total_assets | "Total assets" | parenthetical VIE totals | `not_presented` | — |
| total_liabilities | a printed "Total liabilities" only | any sum or difference | `not_presented` | — |
| stockholders_equity ("attributable to the parent") | the parent total, or total equity if the face shows no NCI | total equity including NCI; temporary equity | NCI shown but no parent subtotal → `not_presented` + anomaly | J8 |
| current_assets | "Total current assets" | sums | unclassified balance sheet → `not_presented` | — |
| current_liabilities | "Total current liabilities" | sums | same | — |
| long_term_debt ("non-current portion") | the non-current long-term debt line, or a printed non-current total in the debt note | current maturities; total debt; leases; short-term borrowings; a sum of components | per approved J10 (c) and (d) | J9, J10 |
| cash ("Cash and cash equivalents at year end") | the balance-sheet line "Cash and cash equivalents" | cash including restricted; cash plus investments; "Cash and due from banks"; "Deposits with banks" | `not_presented` | J11 |

*Note on the long_term_debt row:* the proposed table's "If absent" cell read "`not_presented`; 2+ non-current debt lines with no subtotal → `undeterminable`". That text summarised an earlier J10 draft, which the approved J10 (previous entry) replaced; the cell therefore points to J10 instead. No rule changes.

**K-3. Ambiguity defaults:**
- **A-J1:** If the face prints revenue lines and only a total that adds other income or equity-method income, with no operating-revenue subtotal → `not_presented` (G4).
- **A-J3:** The operating-income labels are a closed list: "Operating income (loss)", "Income (loss) from operations", "Earnings (loss) from operations", "Operating profit (loss)". Any other label → G7.
- **A-J7:** The capex line's face label decides. A note saying a generic line includes software is ignored, and the flag `note_mentions_software` is set.

**K-4. C11 (join and accuracy), approved as proposed:**
- **Accuracy table:** **A1a**: right label, right period, number in tolerance → N_MATCH; CORRECT (D_FIT/EQ) or COINCIDENTAL_MATCH (D_MISFIT). **A1b**: right label and period, number off → N_MISMATCH (scale → sign → sign_scale → vintage → unexplained) → WRONG_VALUE / SOURCE_CONFLICT / DEFINITION_MISMATCH. **A2**: right label, wrong period → N_MISMATCH / year_label (+ `numeric_coincidence` if the number matches) → WRONG_VALUE or DEFINITION_MISMATCH. **B1**: no value under the label, but the period exists under another label → N_FALSE_ABSENT → FALSE_MISSING. **B2**: no value under the label, and not for that period anywhere → N_FALSE_ABSENT → FALSE_MISSING. **No ground-truth value:** FRA absent → CORRECT_MISSING; FRA present → N_SPURIOUS → DEFINITION_MISMATCH. **Undeterminable** → AMBIGUOUS. **Accuracy:** each cell counts according to M1; SOURCE_CONFLICT and AMBIGUOUS are left out of the denominator (X1).
- **P1:** N_MATCH requires the right label, the right period (within 7 days) and the number within tolerance.
- **P2:** Right label but wrong period → year_label straight away. This is an explicit exception to D4's "first that fits" order.
- **Event rules:** At most one label event per cell (`label_wrong_period` or `label_shift`), in a separate table, never added to class counts, also aggregated by series (scope: X4).
- **R2:** The pilot's own `period_tolerance_days = 7` (inclusive), not imported from FRA (FRA's `FYE_MATCH_TOLERANCE` is at `src/fra/data/edgar/normalize.py:34`).
- **R6:** Apple's CORRECT cells are in the blind re-read population; CORRECT_MISSING cells are non-CORRECT and are re-checked.

**K-5. X1–X6, approved as proposed (X6 with the owner's qualification):**
- **X1 (bounds):** Let C = correct cells for the measure, S = scorable cells, E = AMBIGUOUS + SOURCE_CONFLICT. Lower bound = C ÷ (S + E), counting every excluded cell as an error. Upper bound = (C + E) ÷ (S + E), counting every excluded cell as correct. Computed for both measures, alongside the point value C ÷ S.
- **X2 (G7 same amount):** Added to G7: "If the plausible lines print the same amount, select it and record every label; that is not a genuine conflict." (Shown in G7 above.)
- **X3 (blind re-read disagreement):** A disagreement is adjudicated by the owner, with evidence, in `adjudication.csv` (`post_join=true`). Ground truth v1 is never edited. The write-up reports the re-read agreement rate and every change.
- **X4 (event scope):** Label events are recorded only when the ground-truth presence is `value` or `zero`. For N_SPURIOUS cells, no event is recorded.
- **X5 (D for absent FRA values):** When FRA has no value under the expected label: **D_CANDIDATE_GAP** if the ground-truth line's concept is not in FRA's candidate list for the metric; **D_FILTER_GAP** if it is in the list and present in the sealed snapshot, but FRA's annual or period filters dropped it; otherwise **D_NA** (including B1, where the problem is the label, not the candidates or filters). These are judged offline from the sealed snapshot, after the ground-truth freeze. The definition-fit rate counts only cells where FRA has a value under the expected label (A1a, A1b, A2).
- **X6 (scope of "other income" in J1):** Lines presented inside the revenue section and labelled as revenue (including 'other revenues', fees, and investment gains shown within revenues) are part of operating revenue. The exclusion applies only to lines labelled 'other income', 'equity in earnings/income' of affiliates, or similar non-revenue income added below or beside the revenue items.
  - **Owner's qualification (binding):** for revenue selection, the position and classification printed in the financial statement determine selection. The evaluator must not independently reinterpret the economic nature of a line item. Investment gains count as operating revenue when the filing presents them within the revenue section and identifies them as revenue, because of that printed presentation and not because of the evaluator's own economic view. Accordingly, "similar non-revenue income" means lines that the filing itself labels or presents as income outside the revenue items.

**Still pending or deferred after this entry:**
- **K-6, E2** (a completed restatement passes with `restatement_completed`), **K-7, the rest of D12-A1**, and **K-8, the workload acknowledgement**: deferred; not needed for WS1, needed before D12 activation.
- **D11:** open until results exist.
- **Gaps carried into WS1:** the risk-factor wording of the C6 hypotheses (drafted in WS1 for owner review).
- **Authorisation boundary (unchanged):** WS1 needs its own explicit Tier 2 authorisation; WS2, WS3, WS4 (including WS4 preparation) and WS5 are not authorised or started. D7, including D7a and D7b, is not authorised. **D12 remains inactive**; no activation timestamp or expiry is assigned.

### S3 WS1: pilot definition frozen (Tier 2, owner-authorised 2026-11-18) — done; merged into `master` at `67751ae` (2026-11-20)
- **Branch** `milestone-v/s3-ws1-pilot-definition`, from `master` at `bc247b5`. Commits: `5eb5959` (docs: S3 pilot definition), `1da87f6` (evals/tests: machine-readable definition and offline check), `5058a61` (this entry), `c110671` (the pre-publication revision described below) and `67751ae` (docs: correct S3 pilot approval chronology). No change outside `docs/`, `evals/pilot/` and `tests/unit/`; no source, configuration, example, baseline, result or fixture changed.
- **WS1 decisions, owner-approved 2026-11-18** (details in `docs/pilot/S3-PILOT-DEFINITION.md` §8):
  - **B1** hypotheses per company (16 cells each): Apple H-CTRL+, JPMorgan H-BANK, Progressive H-INS, Realty Income H-REIT, Duke Energy H-UTIL, Target H-5253, Chevron H-NCI, GE H-RECAST, Boeing H-NEGEQ, Rivian H-LOSS, small-cap slot H-SMALL; H-LTD also on the `long_term_debt` cell of all 11 in-scope companies; Shell's 13 cells H-CTRL−.
  - **B2** template header (23 columns): `cell_id,company_key,cik,metric,period_key,period_end,filing_form,filing_accession,filing_date,statement,page,line_label,presence,printed_figure,printed_sign,decimals,unit_header,ixbrl_concept,ixbrl_dimensions,ixbrl_scale,ixbrl_sign,anomaly_flags,notes`; presence `value`, `zero`, `not_applicable`, `not_presented`, `undeterminable`.
  - **P3** 12 valid (N, D) pairs; SOURCE_CONFLICT is conditional on N_MISMATCH + D_FIT and the source-conflict conditions (D_EQUIVALENT cannot qualify).
  - **P4** FY0 from `fy_focus` (`dei:DocumentFiscalYearFocus` of the D3-selected latest 10-K); FYm4 = FY0 − 4; D3 decides filing and column only; 7-day inclusive tolerance (R2).
  - **R4** (recorded here for the first time) if `fy_focus` is absent, FY0 = the fiscal-year number printed on the cover or the face column heading; if only a date is printed, the year of that period-end date; flag `fy_focus_missing`.
  - **P5** indicators: 8 computable at FY0, only `net_margin` at FYm4, the two growth indicators not computable (prior year outside the pilot).
  - **P6** any small-cap definition `definition-v1-<suffix>.toml` must state `base_definition_sha256` = the v1 hash; enforced by the offline test.
  - **P7** no substitute small cap; if none qualifies, the 16 slot cells stay unfilled, unclassified placeholders outside every denominator, and the pilot has 144 evaluable headline cells (not 160), reported explicitly; v1 is not changed.
- **Freeze (C9; no tag).** First frozen at commit `1da87f6`; revised once before the first push (below). Current SHA-256:
  - `evals/pilot/s3/definition-v1.toml` `1bfa3f777ea316478e28e57c80af6ec47806dd4677b92622a835b172505d0aac`
  - `evals/pilot/s3/ground_truth_template.csv` `b3df284a51fe4f27db1c42222500664de55fb5b8a28473bf21c5daa9a995925d` (unchanged by the revision)
  - Both pinned in `tests/unit/test_s3_pilot_definition.py`. `docs/pilot/S3-PILOT-DEFINITION.md` is not frozen (reference hash at `5eb5959`: `92895039aa0bdc097122e179a23757d6df1ac184fc586b06d78609b4a9ac61dd`).
- **Pre-publication revision of definition-v1 (owner-approved Option A, 2026-11-19; before the branch was first pushed).** The CP2 review found that `fy0_filing = "latest_10k_filed_on_or_before_as_of"` did not encode the approved R4 interpretation: FY0's `dei:DocumentFiscalYearFocus` and fallback labels come from the filing D3 actually selects, which may be a 10-K/A, and the original 10-K is never substituted. The line became `fy0_filing = "d3_selected_filing_for_fy0"` with an explicit comment, and the file header now states this pre-publication revision and that the file is not edited once pushed. Definition SHA-256 `71a984cd0529f1973b622a2175089672a25dd192481877661369c44bcce0c080` (valid freeze at `1da87f6`, kept in history; not rewritten) → `1bfa3f777ea316478e28e57c80af6ec47806dd4677b92622a835b172505d0aac`. No count, cell, mapping or other rule changed. The same commit corrects the pilot document: §6 (a zero denominator is "not meaningful" for every formula, a negative one only where `positive_denominator` is set; no runtime change), §2 (R4 precedence, flag on every fallback, the January year-end consequence, the D3-selected filing), §1 (`cik = 0` is a placeholder sentinel, not a real CIK; P6 validation covers only files named `definition-v1-*.toml`), and §7's status (wording approved at CP2).
- **Counts:** 12 company entries; 189 explicit cells = 176 in scope (16 of them small-cap slot placeholders) + 13 Shell; 160 planned headline cells (in scope without Apple).
- **Checks:** offline suite 861 → **901 passed**, 0 skipped (40 new tests); `git diff --check` clean; Appendix A of the pilot document checked line by line against this file.
- **CP2:** review package prepared 2026-11-18; the owner accepted the review and approved the §7 hypothesis wording as risk-factor language, not scoring criteria, on **2026-11-19**; Option A revision (also approved 2026-11-19) above.
- **Push (owner-approved, 2026-11-19):** branch pushed to `origin` at `67751ae` (new branch, no force). CI on the branch: run `44599639556`, workflow "tests", success, `901 passed in 5.36s`.
- **Integration (owner-approved, 2026-11-20):** `master` fast-forwarded from `bc247b5` to `67751ae` (`git merge --ff-only`; no merge commit; the five commits keep their SHAs) and pushed without force; `master` = `origin/master` = `67751ae`. CI on `master`: run `44745607211`, workflow "tests", success, `901 passed in 3.96s`. Branch `milestone-v/s3-ws1-pilot-definition` kept. The frozen hashes above are unchanged.

### S3 WS2 preparation: sealing dependency (Tier 3, owner-authorised 2026-11-20) — done; merged into `master` at `018ceba` (2026-11-20)
- **Scope:** only the dependency step of the WS2 plan. The owner rejected a custom cipher and authorised adding a standard authenticated-encryption backend for the sealed collection snapshot (X5) as a separate Tier 3 step, because a new dependency falls under a hard rule. PyPI was contacted only to resolve and install it.
- **Commit `018ceba`** (`build: add Fernet sealing dependency for S3`), branch `milestone-v/s3-ws2-sealing-dependency`, from `master` at `07c1f94`. Four files: `pyproject.toml` (dev group gains `cryptography>=50.0.2`), `uv.lock` (`cryptography` 50.0.2 with `cffi` 2.1.1 and `pycparser` 3.12), `CLAUDE.md` (dev dependency list) and `docs/decisions/ADR-0010-s3-sealing-backend.md` (why authenticated encryption, why Fernet, rejected alternatives, why development only, properties and limitations). `cryptography` is a **development-only** dependency: runtime dependencies and `src/` are unchanged.
- **Checks:** Fernet smoke test (round trip; wrong key and a flipped byte both raise `InvalidToken`); `uv lock --check` and `uv pip check` clean; offline suite **901 passed**. CI on the branch: run `44799941674`, workflow "tests", success, `901 passed in 3.57s`; the Linux runner downloaded and installed the `cryptography` wheel through `uv sync --locked`. **Integration (owner-approved, 2026-11-20):** `master` fast-forwarded from `07c1f94` to `018ceba` (`--ff-only`, no merge commit) and pushed without force; CI on `master`: run `44800792516`, workflow "tests", success, `901 passed in 5.26s`. Branch kept. The frozen WS1 hashes are unchanged.
- **Not done:** no WS2 collection or sealing script, test or runbook has been implemented, and WS2 implementation is not authorised. No SEC, live or LLM API call was made. D7, D7a and D7b remain unauthorised; **D12 remains inactive**.

### S3 WS2: sealed collection tool and offline tests (Tier 2, owner-authorised 2026-11-23) — done; merged into `master` at `4fa7008` (2026-11-23)
- **Owner decisions (2026-11-23), all recorded here for the first time:**
  - **A** raw responses: sealed, git-ignored, local, with a mandatory backup outside the repository, verified against the committed manifest before it is relied on; the manifest records each sealed file's ciphertext SHA-256 and size; kept until WS5 is published and the owner authorises release. No plaintext raw response in the repository.
  - **B** as-of window: `as_of_date`, `as_of_utc_start` and `as_of_utc_end` are command arguments, all three recorded in the D7a authorisation (source and values fixed there, not here). Rules: both bounds end in `Z`; start < end; span exactly 23, 24 or 25 hours; the start's UTC date equals `as_of_date`; `start <= now < end` before the first request and before the final atomic rename.
  - **C** Shell: no plaintext exception; same sealing and retention as every company; the negative-control verdict only after unsealing.
  - **D** plaintext hashes (partially approved): allowed are (D-1) the SHA-256 of each raw response body, defined as SHA-256 of the decoded response text re-encoded as UTF-8, and (D-2) the SHA-256 of each sealed file. **Not allowed** before the ground-truth freeze: any plaintext hash of the extracted values or the taxonomy inventory.
  - **E** unseal gate: `--freeze-commit`, ground-truth path and expected SHA-256; refuses unless the commit is an ancestor of HEAD, the file at that commit matches, and the working copy matches. Generic until WS4 defines the file name and freeze record.
  - **F** D7b: excluded from WS2; only the 11-company D7a collection from the frozen `definition-v1.toml`; no small-cap collection, no `filed`-date filtering, no extension mechanism.
  - **I1** D8's "hashes" are satisfied by D-1 and D-2. **I2** D8's "committed" is satisfied by committing the extraction and inventory sealed; plaintext only after the unseal gate. **I3** `entityName` is plaintext in the manifest for every company (registrant metadata, not an FRA value).
  - **Count (confirmed against the frozen TOML):** 12 company entries; **11 real CIKs and 11 companyfacts requests, Shell included**; one `small_cap_slot` (`cik = 0`) with no request; at most **44** HTTP attempts (1 + 3 retries per URL); **13 sealed files** (11 raw, extraction, inventory). Plan revisions 1–3 said 10 by an addition error; D7's "about 12" counted the then-unselected small cap.
  - **Recorded for later stages:** the 16 Apple cells are **non-blind** in WS4 records and the WS5 write-up (Apple figures are in tracked frozen files); Apple stays out of the headline figures; WS1 files unchanged.
- **Branch** `milestone-v/s3-ws2-collection`, from `master` at `fab36f0`. Files: `evals/pilot/s3/seal.py` (`SealBackend` protocol, `FernetBackend` `fernet-v1`, key files refused inside the repository, no fallback), `evals/pilot/s3/collect.py` (`keygen`, `collect`, `verify`, `unseal`), `evals/pilot/s3/.gitignore` (re-includes `runs/`, which the root `.gitignore` ignores everywhere, then ignores `runs/*/raw/`, `runs/.staging-*/` and `*.key`; checked by a test), `tests/unit/test_s3_seal.py` (15), `tests/unit/test_s3_collect_rules.py` (33), `tests/integration/test_s3_collect.py` (38), runbook `docs/pilot/S3-COLLECTION.md`, `docs/LEARNING_NOTES.md` §30 (covering the dependency step and WS2) and this entry. No change to `src/`, `.github/`, `pyproject.toml`, `uv.lock`, `CLAUDE.md`, ADR-0010 or any frozen file.
- **Tests (offline, synthetic, `httpx.MockTransport`):** 11 requests in definition order, none for `cik = 0` or the ticker file; retries counted per URL and in total (≤ 44); a failure on request 7, a persistent 503 and a malformed response each keep nothing; refusals before any request (window, bounds, key in the repository, dirty tree, existing folder, derived definition, missing `cryptography`); the window closing before the rename keeps nothing; the manifest's field set is exactly the approved list; **boundary test**: no synthetic figure, no tag name, no `us-gaap`/`ifrs-full`, no User-Agent and no body text in the manifest, stdout or stderr, and the only 64-hex strings are the definition hash, D-1 and D-2 (not the plaintext extraction or inventory hash); D-1 equals SHA-256 of the UTF-8 text (with a non-ASCII name); `verify` passes on the run and on a backup checked against the committed manifest, and fails on a flipped byte, swapped files, a wrong key or missing raw files; `unseal` succeeds only when all three freeze checks pass (temporary local git repository) and refuses a wrong hash, a non-ancestor commit, a modified working copy, unknown or malformed evidence, missing arguments, tampered sealed files and existing plaintext. Offline suite 901 → **987 passed**; `ruff` clean.
- **Integration (2026-11-23):** commits `ba47234` (code and tests) and `4fa7008` (docs) on the branch; `master` fast-forwarded `fab36f0` → `4fa7008` (no merge commit, no force push); `master` = `origin/master` = `4fa7008`. Branch CI run `45208905283`: success, 987 passed in 6.49 s, commit `4fa7008`. `master` CI run `45209115999` (push): success, 987 passed in 6.38 s, commit `4fa7008`. Frozen WS1 hashes unchanged (`definition-v1.toml` `1bfa3f77…0aac`, `ground_truth_template.csv` `b3df284a…925d`). The final count is **86 new S3 tests** (15 + 33 + 38) and **987 in total**; the message of `ba47234` says "79 offline tests" because the 7 ignore-rule tests were added after it was written, and the history was deliberately not rewritten. **WS2 is complete and integrated.** It authorises nothing further: D7, D7a and D7b remain unauthorised and **D12 remains inactive**.
- **Known wording differences (not changed; each would be a separate Tier 1 decision):** ADR-0010 says each sealed artifact records the backend id (the manifest records it once) and mentions "~10 files" (13); ADR-0010 and the dependency entry above cite X5 for the sealed snapshot, whereas X5 is the D rule for absent values that *uses* the sealed snapshot. `CLAUDE.md`'s "Current" line was updated afterwards in a separate Tier 1 docs step (owner-authorised 2026-11-23).
- **Not done or authorised by WS2:** no SEC, live or LLM call was made; no collection was run. D7, D7a and D7b remain unauthorised; **D12 remains inactive**; WS1b, WS3, WS4 and WS5 not started. Still deferred: K-6, K-7, K-8, the existing `.cache/`, the D7a run time, D11.

### S3 scope reduction (Tier 1, owner-approved 2026-11-23)
Recorded so that the reduced scope survives compaction and handoffs. Documentation only: it authorises no workstream, no collection and no browsing.
- **Approved record, verbatim:**
  > S3 is reduced as follows. The small-cap slot is not screened or selected; its 16 cells remain unscored placeholders (P7 outcome by owner choice, not by screening failure). Apple's ground truth is not recorded; Apple is reported only as non-blind context. The headline set is 144 cells (JPMorgan, Progressive, Realty Income, Duke Energy, Target, Chevron, General Electric, Boeing, Rivian) plus Shell's negative control. All frozen scoring definitions apply unchanged, including SOURCE_CONFLICT, which is checked for every N_MISMATCH + D_FIT cell (WRONG_VALUE with `sc_unverifiable` only where a condition genuinely cannot be established, counted as an error and disclosed separately), and X5. Dropped: K-6, D12-A1 except the filing-index clarification in D12 activation, the C4 20% re-read of CORRECT cells (every non-CORRECT cell is still rechecked; the report states that no re-read agreement rate exists), the C1 indicator table and the label-event tables. The per-hypothesis view is given by the per-company and per-metric tables. The Milestone V stages S4 (attribution investigation) and S5 (results write-up) keep their approved objectives and status; they are not executed within the reduced S3 pilot, whose own results are reported in S3 WS5. WS4 requires two separate owner authorisations: WS4a, a Tier 2 authorisation for the offline scoring script and synthetic tests; and WS4b, a Tier 3 authorisation for ground-truth freezing, unsealing, real-data scoring, rechecking and committing the results. Approval of this scope-reduction record does not authorise WS4a, WS4b, D7a or D12 activation. WS1/WS2 artifacts and frozen hashes are unchanged.
- **What does not change:** `definition-v1.toml` and `ground_truth_template.csv` and their SHA-256 (WS1 entry above); every frozen scoring definition (D4, K-1 to K-5, X1 to X6, P3); the WS2 collector, which already collects exactly the 11 real CIKs from the frozen definition and skips the `cik = 0` slot. The 144-cell headline figure is the one the frozen definition already states for an unfilled slot (`headline_cells_if_slot_unfilled = 144`, P7); Apple was already outside the headline set. The Milestone V plan (S0–S5) is unchanged.
- **The filing-index clarification** to be included in the D12 activation instruction, when the owner gives it: "D12's approved scope includes each pilot company's EDGAR filing-index pages, solely to locate the D3 filing."
- **Still open, not changed by this record:** K-8 (workload acknowledgement, before D12 activation); D11 (until results exist); the D7a date, exact UTC bounds, run time, retry rule and `.cache/` handling (decided in the D7a authorisation).
- **Authorisation boundary (unchanged):** D7, D7a and D7b are not authorised; **D12 remains inactive**; WS3, WS4a, WS4b and WS5 are not started or authorised; WS1b and D7b are no longer part of this pilot.

### S3 WS4a: offline scoring script and synthetic tests (Tier 2, owner-authorised 2026-11-24)
- **Branch** `milestone-v/s3-ws4a-scoring`, from `master` at `6f9a414`. Files: `evals/pilot/s3/score.py` (`check` and `score`), `tests/unit/test_s3_score_rules.py` (82), `tests/integration/test_s3_score.py` (10), `docs/pilot/S3-SCORING.md`, `docs/LEARNING_NOTES.md` §31 and this entry. No change to `src/`, `.github/`, `pyproject.toml`, `uv.lock`, `CLAUDE.md`, `collect.py`, `seal.py`, ADR-0010 or any frozen file; no new dependency.
- **What it does:** reads the frozen `definition-v1.toml` by name and SHA-256 (refuses any other file), the ground truth (the frozen template's 23-column header, exactly the 144 headline cells), `fy0.csv`, and optional post-join `judgments.csv` and `adjudication.csv`; applies the frozen rules unchanged: C11 cases, N and subtypes (A1b order, P2 first), D (D_FIT by concept and no dimensions, D_EQUIVALENT only by the owner's written judgment), the summary class from the TOML's 12 `nd_pairs`, SOURCE_CONFLICT for every N_MISMATCH + D_FIT cell with three-valued conditions (`sc_unverifiable` only where a condition cannot be established; an error, listed separately), X5 for B2 cells, the M1 measures with X1 bounds, the definition-fit rate, the N × D matrix, per-company and per-metric tables, the recheck list (every non-CORRECT cell), and Shell's D5/C5 control. Not computed, per the scope reduction: the C4 re-read sample, the C1 indicator table, label events, Apple and the slot cells.
- **Gate (WS4b use only):** `score` refuses unless the decision-E freeze checks pass for the ground truth, `fy0.csv` is byte-identical at the freeze commit, the output folder is new, the inputs validate, and the run verifies with the key (raw files included) and was collected under the same definition hash. Raw bodies are decrypted in memory only. `check` validates the inputs without any sealed data, for use before the freeze.
- **Readings for the owner to accept at this review (S-1 to S-10, `docs/pilot/S3-SCORING.md` §4):** S-1 the template has no FY0 column, so FY0 is recorded in `fy0.csv` (`company_key,fy0,fy0_source`), frozen with the ground truth; S-2 `vintage` = a different accession than the D3-selected filing; S-3 X5 "present in the snapshot" = a USD row of the concept with period end within 7 days; S-4 Shell's "annual" US-GAAP facts = USD rows with `fp = "FY"` under any candidate tag, and the company verdict rule; S-5 to S-7 unit header, sign and zero parsing; S-8 a concept difference without a judgment = D_MISFIT/other, listed as pending; S-9 how SOURCE_CONFLICT conditions 3, 7 and 8 are established; S-10 B1. None changes a class, pair, measure or condition.
- **Tests (offline, synthetic):** every C11 case and N subtype, inclusive tolerance boundaries in exact decimals, capex magnitude, P2 precedence, the 7-day period edge, X5's three outcomes, all three SOURCE_CONFLICT outcomes, measures and X1 bounds, `sc_unverifiable` kept in the denominator, ground-truth/`fy0`/judgment/adjudication validation, Shell OK/FAIL/INCONCLUSIVE; end to end, a run collected with the WS2 collector over `httpx.MockTransport`, a ground truth frozen in a temporary git repository, exact expected classes and measures (140/142 numeric and strict with the judgment, strict 139/142 without), and refusals for a wrong hash, `fy0.csv` changed or missing at the freeze commit, an existing output folder, another definition and a tampered sealed file. Offline suite 987 → **1079 passed**; `ruff` clean.
- **Not done or authorised by WS4a:** no SEC, live or LLM call; no ground truth recorded; nothing scored on real data. WS4b, D7a and D12 activation remain unauthorised; **D12 remains inactive**; K-8 and D11 stay open. `CLAUDE.md`'s "Current" line does not mention WS4a; updating it is outside this authorisation.

### S3 WS4a readings accepted; X5 annual-duration rule (Tier 2, owner-approved 2026-11-24)
- **Owner decisions (2026-11-24):** S-1, S-2 and S-4 to S-10 accepted as documented and implemented (`docs/pilot/S3-SCORING.md` §4, which now gives each reading's gap, rationale and tests). **S-3 narrowed (Option 1):** for X5, a duration fact counts as present in the snapshot only when its period end is within 7 days of the ground-truth period end (R2) and its duration is 358–372 days counted inclusively from start to end; instant facts keep the period-end rule alone; quarterly facts never count as annual. This is an explicit extension of the D12-A1 B.2 annual-period range to X5 only; it authorises no other use or change of B.2.
- **S-1 safeguard (binding for WS4b):** before any unsealing, the WS4b freeze record here states the freeze commit, the SHA-256 of the ground-truth file and of `fy0.csv`, the frozen definition's identity and SHA-256, and confirmation that `check` was run on both files before the freeze. `fy0.csv` stays a separate file; the frozen template is unchanged.
- **Branch** `milestone-v/s3-ws4a-x5-duration`, from `master` at `10576a2`. Changes: `evals/pilot/s3/score.py` (`ANNUAL_DURATION_DAYS = (358, 372)`, `is_annual_duration`, the duration check in `_x5_absent_d`), `tests/unit/test_s3_score_rules.py` (82 → 91: a quarterly-only fact, a compatible annual fact, the 7- and 8-day period-end boundaries, the 357/358/372/373-day length edges, an instant fact), `docs/pilot/S3-SCORING.md` §4 and §6, and this entry. No frozen file, class, pair, measure, threshold or condition changed; no change to `src/`, `collect.py` or `seal.py`.
- **Not authorised:** WS4b, D7a and D12 activation remain unauthorised; **D12 remains inactive**; K-8 and D11 stay open.

### S3 D7a: owner decisions for the live collection (Tier 3, owner-approved 2026-11-25) — recorded; run done 2026-11-25 (`d7a-20261125T130252Z`)
Recorded so that these decisions survive compaction and handoffs. **This record does not by itself authorise the run.** Folder creation, key generation and backup, permission changes, the SEC requests, the `collect` run, and any commit, push or merge each need a separate explicit owner instruction. D12 remains inactive; WS4b and D7b are not authorised.

- **Scope:** one D7a collection with `evals/pilot/s3/collect.py collect`, under the frozen `definition-v1.toml` (SHA-256 `1bfa3f777ea316478e28e57c80af6ec47806dd4677b92622a835b172505d0aac`): exactly 11 companyfacts requests, one per real CIK (Apple, JPMorgan, Progressive, Realty Income, Duke Energy, Target, Chevron, General Electric, Boeing, Rivian, Shell); no request for the `small_cap_slot` (`cik = 0`); 13 sealed files (11 raw, extraction, inventory). No small cap, no D7b, no D12 activation, no WS4b, no unsealing, no LLM or paid call. Apple's 16 cells stay non-blind, as recorded in the WS2 entry.
- **Code commit:** the run starts from the `master` commit that contains this record, with a clean working tree (the collector refuses otherwise). That commit is `2a25b9753d89a9a8c23cc12b193c6274deb4c7a1` (this record's own commit, fast-forwarded into local `master`; not pushed at the time of the run); the manifest records it with `working_tree_clean: true`.
- **As-of date and UTC bounds (decision B):** `as_of_date = 2026-11-25`; `as_of_utc_start = 2026-11-25T05:00:00Z`; `as_of_utc_end = 2026-11-26T05:00:00Z` (midnight to midnight `America/New_York`, Eastern Standard Time, UTC−5). Source: the IANA Time Zone Database, version 2026f, file `northamerica` (`Rule US 2007 max - Nov Sun>=1 2:00 0 S`; `Zone America/New_York … -5:00 US E%sT`): daylight time ended on 2026-11-01. Cross-checked with the Windows time-zone data (`Eastern Standard Time`), which gives the same two bounds. The span is 24 hours and the start's UTC date equals the as-of date.
- **Run time:** between 10:00 and 18:00 `America/Sao_Paulo` (UTC−3, no daylight time) on 2026-11-25, that is 13:00Z to 21:00Z, inside the as-of window. Any full-run retry also falls inside this window.
- **Per-URL retries (controlling decision: WS2 decision F, owner-approved 2026-11-23, "S3 WS2" entry above):** each companyfacts URL gets one initial HTTP attempt plus up to three automatic retries (`MAX_RETRIES = 3`): at most **four attempts per URL** and at most **44 HTTP attempts** across the 11 requests. An earlier owner statement, "at most 3 attempts per URL", is recorded as an ambiguity in wording that referred to the three retries; it does not authorise any change to the collector. `MAX_RETRIES` and all runtime code stay unchanged.
- **Full-run retries (owner decision made earlier outside the repository; its exact date could not be verified from repository records; reconfirmed by the owner on 2026-11-25; recorded here without change):** a failed run may be repeated at most twice, and only if neither an `evals/pilot/s3/runs/d7a-*` folder nor an `evals/pilot/s3/runs/.staging-*` folder exists, checked before each retry. If any sealed output was retained, the full run is never repeated. Collection stops after the third failed full run, counting the initial run.
- **`.cache/` (owner decision made earlier outside the repository; its exact date could not be verified from repository records; reconfirmed by the owner on 2026-11-25; recorded here without change):** `.cache/` is left untouched and `fra cache clear` is not run. The collector neither reads nor writes `.cache/` (`use_cache=False`; response bodies are held in memory only).
- **Clock: owner-approved one-run exception to runbook §3.4 (2026-11-25).** Immediately before `collect`, the owner runs `w32tm /stripchart /computer:162.159.200.123 /samples:5 /dataonly` and `w32tm /query /status`, and all five offsets and the W32Time status (Leap Indicator, Stratum, Source, Last Successful Sync Time) are recorded here. The collector may be run only if **every individual sample** has an absolute offset of **no more than 1 second**; if any sample exceeds 1 second, the collector is not run. W32Time may still report that it is not synchronised (for example, Leap Indicator 3, source Local CMOS Clock); that status is recorded as it is. The owner accepts this condition as meeting the purpose of §3.4 for this run, based on the measured offset and on the operating window lying at least 8 hours from both as-of bounds. The exception applies only to this D7a run and does not change the general runbook requirement.
  - Reference reading, not the pre-run check (2026-11-25 09:20 `America/Sao_Paulo`, Vivo Wi-Fi): offsets −0.0746140, −0.0653877, −0.0653329, −0.0655771, −0.0640449 s; W32Time Leap Indicator 3 (not synchronised), Stratum 0, source Local CMOS Clock, last successful synchronisation not specified. The previous successful W32Time synchronisation was through the iPhone hotspot at 2026-11-24 22:09:51.
  - **Pre-run check (2026-11-25, run by the owner immediately before the D7a authorisation): PASS.** Five stripchart offsets: −0.0438050, −0.0420436, −0.0445745, −0.0434142, −0.0426364 s; every one within 1 second. W32Time status at that check: Leap Indicator 3, Stratum 0, Source `Local CMOS Clock`, Last Successful Sync Time `Not specified`. The exception above applied.
  - Historical, not part of the pre-run status: the last successful W32Time synchronisation was on 2026-11-24 at 22:09:51, through the iPhone hotspot, as reported earlier by the owner.
- **SEC User-Agent:** `SEC_USER_AGENT` comes from the Windows User environment (present at User scope and in the process; no repository `.env`). It is never printed, logged or recorded. Runbook §3.3 says `.env`; the collector reads process variables first, so either works.
- **Storage locations (owner-approved 2026-11-25), all outside the repository and outside OneDrive-synced folders:**
  - Primary key: `C:\Users\galha\FRA-S3-secrets\s3-pilot.key` (disk C:, system SSD).
  - Key backup: `D:\galha\FRA-S3-key-backup\s3-pilot.key` (disk D:, the repository's disk; a different physical disk from the primary key). The folder's permissions must be restricted to the owner's Windows account, because folders on D: otherwise inherit modify rights for all authenticated users.
  - Full run-folder backup: `C:\Users\galha\FRA-S3-run-backup\d7a-<run id>\` (disk C:, a different physical disk from the original run folder on D:). The key is never placed inside the run-folder backup.
  - **Accepted limitation:** both disks are internal to the same laptop. The arrangement protects against the failure of either disk, not against loss or compromise of the laptop. An additional offline copy on external media is to be addressed before the evidence is relied on for later work.
  - `keygen` does not create folders and refuses an existing file, so the folders are created beforehand. None of the three folders existed at the read-only check on 2026-11-25.
- **Readiness evidence (read-only audit, 2026-11-25):** `master` = `origin/master` = `bc3f8dd`, clean; uv 0.12.19, Python 3.12.5, httpx 0.28.1, cryptography 50.0.2; `uv lock --check --offline` clean; offline suite **1088 passed**; frozen WS1 hashes match; no `evals/pilot/s3/runs/` folder exists; `SEC_USER_AGENT` accessible to the collector (value not displayed).
- **After the run (each step under its own owner instruction):** `collect.py verify <run-folder> --key-file <key>` must give PASS (13 ok); back up the run folder to the approved location and the key to its backup; verify the backup with `collect.py verify <backup> --manifest evals/pilot/s3/runs/<run>/manifest.json --key-file <key>`; commit only `manifest.json`, `extraction.sealed` and `inventory.sealed`, after `git status --ignored` shows `raw/` ignored.
- **Preparation (each step under its own owner instruction, 2026-11-25):** local `master` fast-forwarded `bc3f8dd` → `2a25b97` (no merge commit, not pushed); the three storage folders created (none existed before); `D:\galha\FRA-S3-key-backup\` set to no inheritance, with Full control only for the owner's account, SYSTEM and Administrators; the key generated with `collect.py keygen` (45 bytes) and copied byte for byte to the backup path (SHA-256 identical, byte comparison equal). Key contents were never displayed.
- **Run (owner-authorised 2026-11-25, after the clock check above): done.** Command: `uv run python evals/pilot/s3/collect.py collect --key-file C:\Users\galha\FRA-S3-secrets\s3-pilot.key --as-of-date 2026-11-25 --utc-start 2026-11-25T05:00:00Z --utc-end 2026-11-26T05:00:00Z`.
  - **Run ID** `d7a-20261125T130252Z`; started `2026-11-25T13:02:52Z`, finished `2026-11-25T13:03:04Z` (10:02:52–10:03:04 `America/Sao_Paulo`), inside the as-of window and the operating window.
  - **Result:** 11/11 payloads, every request HTTP 200 on its first attempt; **11 HTTP attempts** in total (limit 44); no per-URL retries; no full-run retry. **13 sealed files** (11 raw, `extraction.sealed`, `inventory.sealed`). No `.staging-*` folder remained.
  - **Manifest:** `evals/pilot/s3/runs/d7a-20261125T130252Z/manifest.json`, SHA-256 `ade59f6d8422a22801ce6a54400419f49da44ecc5281699b780139217516aade`; it records code commit `2a25b97…`, `working_tree_clean: true`, definition SHA-256 `1bfa3f77…0aac`, backend `fernet-v1` and the as-of date and bounds above.
  - **Verification:** `collect.py verify <run folder> --key-file <primary key>`: PASS (13 ok, 0 failed, 0 skipped; ciphertext hashes, sizes and authentication). `git status --ignored` shows `raw/` ignored.
  - **Backup:** the complete run folder (14 files, 66,101,614 bytes, `raw/` included, no key) copied to `C:\Users\galha\FRA-S3-run-backup\d7a-20261125T130252Z\`; SHA-256 of all 14 files identical to the original; `collect.py verify <backup> --manifest evals/pilot/s3/runs/d7a-20261125T130252Z/manifest.json --key-file <primary key>`: PASS (13 ok, 0 failed, 0 skipped).
  - **Blind protocol kept:** no sealed file was opened, decrypted or unsealed; only the manifest's plaintext metadata was read. `.cache/` untouched; no LLM or paid call; no D7b, WS4b or D12 activation.
  - **Still pending:** the additional offline copy of the key and the run folder on external media (owner-accepted limitation above), before the evidence is relied on for later work.
- **Not authorised by this record:** the run itself, folder creation, key generation or copying, permission changes, any commit, push, merge or fast-forward, post-run commits, D12 activation, WS4b, D7b.

### S3 D12 activation preparation (owner-approved 2026-11-25) — D12 still inactive
Recorded so that these decisions survive compaction and handoffs. **This record does not activate D12 and authorises no browsing.** Activation needs a separate explicit owner instruction, and its timestamp and expiry must be recorded here before any browsing starts. D12's approval, its Tier 3 status and its 45 × 24-hour duration (S3 planning decisions above) are unchanged; this record narrows its scope and settles K-8.

- **K-8, workload acknowledgement (settled):** the owner acknowledges the manual workload for the reduced scope of 144 ground-truth cells across 9 companies, estimated at **11–14 hours**, including filing research, manual recording and validation. This is an estimate, not a requirement to finish in one sitting. The D12 window stays exactly 45 × 24 hours from its activation timestamp in `America/Sao_Paulo`.
- **Companies:** manual browsing and ground-truth collection are limited to exactly the 9 headline companies: JPMorgan, Progressive, Realty Income, Duke Energy, Target, Chevron, General Electric, Boeing and Rivian. Apple and Shell are excluded from manual ground-truth collection; the small-cap candidates' cover pages are excluded.
- **Page categories approved for D12, owner only, manually:**
  - those companies' SEC annual filings and Inline XBRL viewers (D12's approved scope);
  - individual EDGAR filing-index pages of those companies, solely to inspect the relevant filing and locate the D3 evidence (the filing-index clarification of the scope reduction);
  - each of those companies' EDGAR filing-history list, solely to locate the latest 10-K filed on or before the as-of date 2026-11-25, any later 10-K/A filed on or before that date, and the older annual filing needed for the FYm4 cells.
  - **Not covered:** general SEC browsing, unrelated filings, automated browsing, scripts, downloads into the repository, and browsing by Claude.
- **Ground-truth files:** `evals/pilot/s3/ground_truth/ground_truth.csv` (the frozen template's 23-column header, exactly the 144 headline cells) and `evals/pilot/s3/ground_truth/fy0.csv` (`company_key,fy0,fy0_source`, the 9 companies). Drafts stay untracked and local during D12; partial ground truth is never committed or published. The exact files and their SHA-256 are recorded at the freeze, which is part of WS4b and needs its own Tier 3 authorisation (S-1 safeguard, WS4a entry above).
- **Blind-protocol rules during D12:** no `fra ask` or `fra chat` for any pilot company; no new FRA run output for a pilot company is opened; no FRA-extracted figure or sealed evidence is consulted; the D7a evidence is not opened, decrypted or unsealed.
- **S-3 unchanged (WS4a readings above):** a duration fact in the snapshot counts only with both the inclusive 358–372-day length and the inclusive 7-day period-end tolerance; instant facts use the period-end tolerance alone; quarterly facts never count. The scoring implementation is unchanged.
- **Not authorised by this record:** D12 activation, any SEC browsing or collection, the ground-truth freeze, WS4b, WS5, unsealing, scoring, a fast-forward of `master`, push, merge or tag, and LLM or paid calls.

### S3 ground-truth file format: UTF-8 with LF line endings (procedural rule, owner-accepted 2026-11-25)
- **Rule:** `evals/pilot/s3/ground_truth/ground_truth.csv` and `evals/pilot/s3/ground_truth/fy0.csv` must be UTF-8 with LF line endings in the working copy, with no CR bytes. This is checked by reading the files' bytes before the WS4b freeze. A UTF-8 BOM is tolerated by `score.py` (`utf-8-sig`) but is to be avoided.
- **Why:** the repository stores text as LF (`.gitattributes`: `* text=auto eol=lf`), and git here runs with `core.autocrlf=true`, so a CSV saved with CRLF is committed as LF but stays CRLF on disk. The WS4b gate compares bytes: `fy0.csv` at the freeze commit must equal the working copy (`require_unchanged_since_freeze`), and the ground-truth file must have the recorded SHA-256 both at that commit and in the working copy (decision E). A CRLF working copy fails these checks, and `score` refuses.
- **Procedural only:** no change to `.gitattributes`, `core.autocrlf`, `score.py`, `collect.py` or any frozen file. The rule authorises no browsing, ground-truth work, freeze or WS4b, and **D12 remains inactive**.

### S3 ground-truth recording decisions Q1–Q8, L3, L4, operating income, zero and local PowerShell (owner decisions, 2026-11-29)
Owner decisions on points found while preparing the D12 collection guide (`docs/pilot/S3-D12-GUIDE.md`). They are recording conventions and readings for the manual ground truth. No earlier entry, frozen file, scoring rule or code changes. **They authorise no browsing, collection, freeze or WS4b; D12 remains inactive.**

- **Decisions, owner's wording:**
  > - **Q1:** Approved. `unit_header` records the monetary unit clause used for scoring. If the original statement header also specifies a different scale for shares or per-share quantities, record the complete original header in `notes`, preserving the distinction.
  > - **Q2:** Approved with a strict evidence condition. For an abbreviated unit, append its word-form interpretation in square brackets to `unit_header` only when the filing itself makes the multiplier unambiguous. Record the original header and explain the annotation in `notes`. If the meaning is ambiguous or cannot be established from the filing, stop and raise the cell. Never guess. Do not change the parser.
  > - **Q3:** Approved. `printed_figure` contains the number only; footnote markers go in `notes`. Type the number manually and compare it with the value of the corresponding clicked fact in the filing's own viewer. If they differ, preserve the printed figure and document the discrepancy.
  > - **Q4:** Approved conditionally. Absence of `dei:DocumentFiscalYearFocus` may be established only by searching the D3 filing's Inline XBRL facts for `DocumentFiscalYearFocus` with hidden facts included and finding no result. Record the search and result in the tracker. If the viewer does not support this search, hidden facts cannot be included, or the result is unclear, do not use the fallback; stop and raise that company. Do not assume the viewer supports this feature without confirmation.
  > - **Q5:** Approved, reading B. A later filing that presents FYm4 only in a note does not qualify as presenting that period for D3 filing selection. Record the note-only occurrence in `notes`; do not use it to change the selected filing.
  > - **Q6:** Approved. Copy `ixbrl_scale` and `ixbrl_sign` exactly as displayed; leave them empty when no value is shown. Use empty fields, not the word `none`, when there are no dimensions.
  > - **Q7:** Approved. Use only the already-defined anomaly flag names, separated by semicolons with no spaces. Invent no flags.
  > - **Q8:** Approved. Record filing provenance and relevant source labels in `notes` for rows without values as well, to support later rechecking.
  > - **L3 — `fy_focus_missing`:** When R4 fallback is used after the absence of `dei:DocumentFiscalYearFocus` has been established under Q4: Record the actual fallback source in `fy0.csv` through `fy0_source`. Also record `fy_focus_missing` in `anomaly_flags` on all 16 ground-truth rows for that company. Treat these as complementary provenance/condition records. Do not change `score.py` or scoring behaviour. If the Q4 absence test cannot be completed or is inconclusive, do not use fallback and do not write that company's `fy0.csv` row. Raise the issue for owner review.
  > - **L4 — provenance for rows without a value:** For rows without a value, fill `filing_form`, `filing_accession`, `filing_date`, `statement`, and `period_end` whenever the information is available, in addition to documenting the evidence and relevant source labels in `notes`. Never invent missing information.
  > - **Operating income:** If a presented operating-income label falls outside the closed list and the existing rules do not unambiguously determine its treatment, leave the cell unresolved and raise it for owner adjudication. Do not invent a classification.
  > - **Zero:** Record `zero` only when the filing provides clear evidence that the value is zero. Absence of a value, an empty cell, or an ambiguous presentation is not evidence of zero. Raise uncertain cases.
- **Local PowerShell (owner-authorised for D12):** the guide's local, offline blocks may create and prepare the ground-truth CSVs and the tracker; read, inspect, validate and copy local drafts; check headers, row counts, cell IDs, CIKs, UTF-8, BOM and LF; run the documented offline `score.py check`; and perform other strictly local file-system operations the guide describes. Prohibited: HTTP requests, SEC browsing or downloads, automated browser interaction, any script or tool that navigates to, queries or retrieves from external websites, automated or scripted ground-truth extraction, any access to the contents of the D7a sealed evidence (verifying included), `fra ask` or `fra chat` for pilot companies, WS4b work, and changes to code, frozen files, templates or configuration. The D12 exclusion of "scripts" is otherwise unchanged.
- **Relation to G5:** Q1 and Q2 qualify G5's "unit header verbatim" for the `unit_header` column only. Where the column differs from the printed header because of a different share or per-share scale (Q1) or an annotation (Q2), the original header is kept in `notes`. Reading S-5 and the parser are unchanged.
- **Fail closed (Q2, Q4, operating income, zero):** a raised cell's row stays unwritten (or prepared with `presence` empty), and a raised company's `fy0.csv` row stays unwritten, until the owner decides; `score.py check` refuses an incomplete file. An unresolved case is never guessed and is not recorded as `undeterminable` to get past `check`.
- **Limitations, not resolved by these decisions:**
  - the Inline XBRL viewer's hidden-fact search, and how it displays values, scale and sign, have not been verified;
  - `score.py` accepts some wrong input with no error: an abbreviated or misspelt unit word (multiplier 1), a share-count scale left in `unit_header`, a pasted superscript digit, a Brazilian-format number (`1.234`, `1,5`), a sign in `printed_sign` on a positive figure, and text such as `none` in `ixbrl_dimensions` (counted as a dimension). The Q1–Q3, Q6 safeguards are procedural;
  - `score.py` validates `fy0_source` but does not report it, and does not read `anomaly_flags`: L3's two records are documentary and change no result;
  - `check` reports one problem at a time and refuses an incomplete file; a raised item therefore blocks the freeze until the owner decides it;
  - **open:** A-J3 sends an operating-income label outside its closed list to G7, but G7 speaks of two or more plausible lines, so the outcome for a single such line is not stated. The operating-income rule above raises it; the outcome is adjudicated case by case;
  - **open:** what counts as clear evidence of zero beyond a printed 0 is adjudicated case by case (zero rule above).

### S3 D12 activation (Tier 3, explicit owner instruction, 2026-11-30) — D12 active
The owner explicitly activated D12. This record supersedes every earlier statement in this file that D12 is inactive or has no timestamp or expiry (including those under "Next"); those statements are kept unchanged as history. Scope, duration and decisions recorded earlier are unchanged.

- **Activation timestamp:** `2026-11-30T10:08:10-03:00`.
- **Time zone:** `America/Sao_Paulo`.
- **Expiry timestamp:** `2027-01-14T10:08:10-03:00`. Browsing stops at the expiry.
- **Duration:** exactly 45 × 24 hours (1,080 hours); arithmetic checked, and the offset is −03:00 at both timestamps.
- **Clarification, owner's wording:** "D12's approved scope includes each pilot company's EDGAR filing-index pages, solely to locate the D3 filing."
- **Authorised:** manual browsing by the owner only, in the owner's own browser, within the approved D12 scope. **Not authorised:** Claude browsing, automating browser interaction, making HTTP requests, downloading filings or collecting data.
- **Companies:** exactly the nine headline companies: JPMorgan, Progressive, Realty Income, Duke Energy, Target, Chevron, GE, Boeing and Rivian. Apple and Shell remain excluded from manual ground truth. No small-cap substitute.
- **Pages:** only the previously approved SEC annual filing pages, Inline XBRL viewers, filing-index pages and EDGAR filing-history lists, for the specific purposes defined in the approved D12 protocol ("S3 D12 activation preparation" above). No general SEC browsing, unrelated filings, automated requests, scripts, downloads into the repository or automated extraction. The local, offline PowerShell authorisation of 2026-11-29 (above) is unchanged.
- **Blind protocol (unchanged):** no `fra ask` or `fra chat` for pilot companies, no inspection of FRA figures, no opening of new pilot runs, and no access to the D7a sealed evidence.
- **Not authorised by this activation:** the ground-truth freeze, unsealing, scoring, WS4b, WS5 or any other separately gated work; push, merge, fast-forward or tags.
- **State at recording:** recorded on the owner's instruction before any SEC browsing takes place; `evals/pilot/s3/ground_truth/` does not exist and Claude made no SEC request.

### S3 D12 ground truth: recorded, structurally valid, owner review open (2026-12-07/08)
Status only. The drafts stay untracked and local (guide §3.2); no figure is recorded here. Nothing is frozen, unsealed or scored.
- **Recorded by the owner:** all 144 cells (118 `value`, 26 `not_presented`) and the 9 `fy0.csv` rows (all `dei`, FY0 2025).
- **Offline audit and remediation by Claude (local PowerShell, owner-authorised 2026-11-29; no browsing, no HTTP, no D7a access):**
  - corrected the `()` in the `decimals` column on two capex rows;
  - filled three L4 notes with row provenance only;
  - filled `()` in `printed_sign` on two rows whose figures were already printed in parentheses (T11);
  - recorded the T4 review (13 rows; capex magnitudes or iXBRL sign `Negative`; consistent).
- **Owner corrections:** the `duke_energy` row in `fy0.csv`. On the three Progressive FYm4 rows, the owner confirmed the figures against the D3 filing (accession `0000080661-24-000007`, comparative FY2021 columns) and set `decimals` to 1.
- **Validation (2026-12-08):** §7.6 both files `CR=0 BOM=False UTF8=True`; `score.py check`: OK, 144 rows, `fy0` complete; structural pass 0 issues; offline suite **1088 passed**; local backups verified by SHA-256 in the owner's tracker folder (latest `backup-20261208-105335`). OK means well-formed, not correct.
- **Open before the freeze (owner, against the filings already recorded):** review sheet R1–R11 in the tracker:
  - R1: Realty Income FYm4 filing selection (D3, §4.5);
  - R2–R3: JPMorgan and GE cash lines (card 13);
  - R4: GE capex label (J7);
  - R5: JPMorgan long-term debt (§6.3);
  - R6: NCI attribution of net income (card 4) for Chevron, Realty Income, Duke Energy, GE and Rivian;
  - R7: Boeing equity (card 9);
  - R8: GE statement titles (G1);
  - R9: 10-K/A documentation (§4.4);
  - R10: Q1 headers;
  - R11: one iXBRL scale value (not scored).
  Then the §10.1/§10.2 checklists, and the external offline backup (required before WS4b).
- **Update 2026-12-09:**
  - The owner settled R2–R5, R7, R8 and R9 and recorded the FY0 R10 headers. Mechanical fixes followed (empty fields on four `not_presented` rows, one L4 note, header parentheses).
  - **R1:**
    - **filing selection resolved:** the Realty Income FYm4 filing is now the FY2023 10-K, `0000726728-24-000047`, filed 2024-02-21; FY2021 is on both face statements (owner-verified);
    - **revenue resolved** and **operating cash flow resolved**, both recorded from owner evidence (printed figure and iXBRL fact reconcile);
    - **net income resolved:** `not_presented`, by owner decision (card 4 "If none", §6.1, §6.2, G4). The page 51 lines are "Net income" (before the NCI deduction) and "Net income available to common stockholders", which card 4/J4 excludes, so no qualifying parent-attributable line is printed. No value or flag.
    - **All of R1 is resolved.**
  - **`chevron:net_income:FY0` resolved** (owner evidence): the face shows an NCI split, so the row was re-recorded to the parent-attributable line (`us-gaap:NetIncomeLoss`, card 4/J4). The consolidated and NCI lines are in notes.
  - **R10 FYm4 headers resolved** (owner evidence, 2026-12-10): the nine income-statement headers are recorded word for word in notes on the 18 FYm4 revenue and net income rows; `unit_header` keeps the money clause, as on FY0 (§8.1).
  - **Final remediation (owner-approved, 2026-12-10):**
    - the three L4 gross-profit notes (Target, Chevron, Realty Income FY0) now hold the owner's observations: no gross profit or monetary gross margin line is presented; no value was calculated;
    - `line_label` was cleared on 25 `not_presented` rows that carried the metric name unsupported by their notes; the 4 supported labels were kept;
    - R11 was closed as non-blocking: the value is unchanged, unverified and not scored.
  - **Q3 procedure (owner statement, 2026-12-10):**
    - the owner pasted the statement information from the SEC filings into a ChatGPT conversation, ChatGPT assembled the CSV rows, and the owner personally compared the resulting figures with their iXBRL facts;
    - the figures were not typed by hand, so Q3's "Type the number manually" and the §10.1 item "Every figure typed by hand" are not met as written;
    - §1.1 and decision PS do not cover an AI assistant assembling rows from pasted content.
    - An offline structural check found all 113 printed figures well-formed (no T5/T6 shape); this does not show that they are correct.
  - **DEV-Q3, owner-approved deviation (owner, 2026-12-10). This is a recorded deviation, not compliance with Q3.**
    - **Departs from:** Q3's "Type the number manually" (§6.1 step 7, §7.2, §10.1 "Every figure typed by hand"), and the associated use of ChatGPT to organise owner-supplied information into CSV rows, which §1.1 and decision PS do not cover.
    - **Scope:** all 144 cells, for this pilot only, extended by the owner the same day. Q3 and the guide are unchanged. Two groups:
      - **113 `value` cells:** manual retyping waived; the owner compared each figure with its iXBRL fact;
      - **31 `not_presented` cells:** ChatGPT structured the owner's observations, notes and evidence; there is no figure to compare.
    - **Owner statement:**
      - the owner personally did all evidence collection and source observation for the 144 cells;
      - the owner supplied the information to ChatGPT, which organised it into rows;
      - the owner did not delegate SEC research, source observation, accounting judgement or financial validation;
      - the owner waives manual typing and accepts the deviation;
      - manual typing of every figure or row must not be represented as fulfilled.
    - **Compensating controls:** the owner's direct SEC review; the owner's fact comparison for `value` cells; the offline structural checks (113 well-formed figures, no non-ASCII characters, decimals consistent; `check` OK). The structural checks do not show that any figure or observation is correct.
    - **Residual risk:** an assembly error that survives the owner's comparison, or a transcription error in a `not_presented` note or provenance field (which has no fact to compare against), is not caught.
  - **Owner confirmations on record** (explicit statements; nothing inferred):
    - 10-K/A checked for all nine, none found (R9);
    - FYm4 filing selection confirmed for Realty Income and Progressive;
    - the owner did all collection and observation for the 144 cells, with no delegation of judgement or validation;
    - the owner compared all 113 `value` figures with their facts.
  - **Owner statement (2026-12-10), recorded as given:**
    - correct company, CIK and FY0 filing for all nine companies;
    - FYm4 filings selected by face-statement columns, newest first;
    - every row viewed as a list (§7.5);
    - no figure from arithmetic, quarterly data, segments, MD&A or non-GAAP sources;
    - figures and signs reread for the traps;
    - no FRA value or sealed evidence seen;
    - SEC browsing stopped.
  - **DIM-LIM, owner-accepted limitation (owner, 2026-12-10):**
    - **Cells:** `chevron:net_income:FY0` and `realty_income:operating_cash_flow:FYm4`.
    - **Limitation:** the iXBRL dimensions of these two facts were not confirmed. `ixbrl_dimensions` is empty by convention only; this is not a confirmation that the facts have no dimensions.
    - **Decision:** the owner accepts the residual uncertainty.
    - **CSV:** unchanged.
  - **§10.1 and §10.2:** ticked in the tracker on the owner's confirmations and the offline checks, with two exceptions:
    - "every figure typed by hand" is not met; it is covered by the DEV-Q3 deviation, not ticked as compliance;
    - "ask for WS4b" is a separate owner decision.
  - The final local backup was made. D12 collection is complete.
  - **Still open, before the freeze (a WS4b step, §12.3):**
    - a separate WS4b (Tier 3) authorisation;
    - the external offline backup: required before WS4b, so also before the freeze, which is a WS4b step.
  - D12 is **not** frozen.
- **Not authorised:** WS4b (Tier 3: freeze, unsealing, scoring, recheck, results), WS5, S4 and S5 each need their own owner authorisation; the local commits on `milestone-v/s3-d7a-evidence` are still not pushed or merged.

### Project completion work (owner-authorised 2026-12-10): product complete, S3 not scored
The owner restated the project's objective: a working, reproducible, presentable portfolio project at zero cost, without further manual data collection or technical audit work by the owner, and with honest validation claims. On that basis the owner authorised a fresh offline test run, a reduced S4, a final status document as S5 and a documentation refresh, with no commit, push or merge until reviewed.

- **Owner decisions recorded here:** WS4b is not started and not authorised; the external offline backup requirement is **not** waived; nothing may be purchased; the owner has not chosen between S3 scoring under a formally accepted backup exception and leaving S3 unscored. Until that choice, S3 is documented as "ground truth collected (144 cells), not scored, no accuracy result".
- **Fresh offline test run** at `170cc91`, with CI's command and network guard (`uv run --no-sync python -m pytest -p no:cacheprovider -rsxX`, proxy variables at a closed local port, `UV_OFFLINE=1`; Windows, Python 3.12.5): **1088 passed, 0 skipped, 0 failed, exit 0**, 51.92 s.
- **S4, reduced (no validator, code or test change):** every number in the prose (`written.json`) of the published examples was compared offline with its `data.json`, and margins and growth rates recomputed: 55 numbers in examples 01, 02, 03 and both turns of 05 (example 04 has none). All match the company, fiscal year and metric they are attributed to, and every cited source contains them. One comparative wording issue the checker cannot catch: example 01 calls fiscal 2023 revenue a "low point", although fiscal 2021 was lower in the window shown. The example is a recorded output and was not edited. No pilot run, sealed evidence or other run folder was opened; the throwaway comparison script stayed outside the repository.
- **S5:** `docs/PROJECT-STATUS.md`, the final owner-readable account: what FRA does, its workflow and division of work between code and LLM, safeguards, Phases 1–2.5, the test run above, examples, S0–S4 status, limitations, and what is and is not validated. It states that Milestone V is **not complete** while S3 is unscored.
- **Documentation refresh:** README (status, test count, S3 status, roadmap row, ADR range, link to the status document); CLAUDE.md "Current" line; `docs/LEARNING_NOTES.md` §31 corrected (a header without a recognised multiplier word is read as multiplier 1, not rejected; the factual correction recorded as open in the 2026-11-29 status below).
- **Unchanged:** `src/`, tests, examples, frozen artifacts, tags, the D12 commit `170cc91`, and the two untracked ground-truth CSVs (`ground_truth.csv` `F3C79FC3…8952`, `fy0.csv` `B6A44F88…9714`, hashes checked before and after).

### Final audit and project closure (owner-authorised 2026-12-11/13)
- **Audit 1 (read-only, at `a0b508f`):** security, reliability, privacy, legal, cost and usability. No Critical or High finding.
  - Its findings F1–F7 are numbered separately from the S0 publication findings.
  - F1 (signs), F2 (historical fiscal-year labels), F4 (unchecked model text) and F5 (README privacy statement) were documented in `b3b8c52` (`docs: clarify validation and data limitations`; README and PROJECT-STATUS only). CI run `48849512058`: 1,088 passed, 0 failed.
  - F7: the ground-truth folder was added to the local `.git/info/exclude` only, which is not tracked.
- **Audit 2 (final, read-only, at `b3b8c52`):** **verdict: ready for portfolio with documented limitations.** Summary in `docs/PROJECT-STATUS.md` §9.
  - No Critical, High or Medium finding.
  - **Accepted by the owner and not fixed:** F1, F2 and F3. F3 (a failed check is listed after the tables, not at the top) is now also documented.
  - **Not verified:** dependency advisories (no network) and GitHub settings.
  - **Not run:** the test suite. It briefly creates a folder under `tests/fixtures/trace/`, which the read-only rule excluded, so the evidence is CI.
  - Correction to audit 1: `golden record --name` is validated (`golden.py`), contrary to what audit 1 said.
- **Closure (this commit):**
  - `LICENSE` copyright holder changed from the git handle to Gabriel Galhano (MIT text unchanged); the README license line names him.
  - The F3 limitation was added to the README and PROJECT-STATUS §7.
  - PROJECT-STATUS: §8 rows and §9.
  - CLAUDE.md "Current" line.
  - No source, test, configuration, dependency or workflow changed.
- **Owner decisions:**
  - MIT, with Gabriel Galhano as copyright holder;
  - F1–F3 and the other low-severity limitations accepted for this release;
  - S3 stays collected and not scored, with no accuracy claim;
  - no new features, metrics or phases;
  - planned development is finished.

### Next
- **Status at 2026-12-13 (supersedes the status bullets below, which are kept unchanged as history):**
  - **Development is closed.** Ready for portfolio presentation with documented limitations. S3 is collected and not scored, and Milestone V is recorded as not complete for that reason. `cf1adfe` (sealed evidence) and `170cc91` (D12 record) are on `master`.
  - **Only remaining activity, separately authorised:** a public-release review. It covers:
    - personal email in the early commits' metadata;
    - local paths and key-location references in the docs;
    - the provider's terms for publishing recorded model outputs;
    - GitHub security settings;
    - a final secret scan and publication review.

    The repository stays private until then.
- **Status at 2026-12-10 (supersedes the status bullets below, which are kept unchanged as history):**
  - **Product:** complete (Phases 1, 2, 2.5); 1088 offline tests passing. **Milestone V:** not complete.
  - **Done:** S0, S1, S2; S3 WS1, WS2, WS4a, D7a and D12 collection; S4 (reduced) and S5 (`docs/PROJECT-STATUS.md`), pending the owner's review of this branch.
  - **Awaiting the owner:** the choice between S3 scoring under a formally accepted backup exception (or with an external offline backup) and leaving S3 unscored; the commit of this documentation; pushing `master` (`2a25b97`) and fast-forwarding `milestone-v/s3-d7a-evidence` into `master`, including `cf1adfe` (sealed evidence, encrypted).
  - **Still open, not part of the deliverable:** publication findings F1, F3, F5 and F7 (only if the repository is published); S2-F1 and the five uncovered areas (record only).
- **Status at 2026-11-29 (supersedes the status statements in the next bullet, which is kept unchanged as history):**
  - **Done:** WS1, WS2, WS4a and its accepted readings; the D7a collection (sealed, verified and backed up; not opened); K-8 settled; the D12 preparation decisions; the ground-truth UTF-8/LF rule; the D7a learning note; the recording decisions above.
  - **Not started:** ground truth (none recorded); freeze, unsealing and scoring (none). "No data collected" below predates D7a, and "K-8 stays open" predates its settlement.
  - **Next, each needing its own owner instruction:** D12 activation and its record (**D12 is inactive**, with no timestamp or expiry); the owner's manual ground truth; WS4b (Tier 3); WS5 (Tier 1) with D11.
  - **Open:** the external offline backup (before WS4b, not before D12); adjudication of any raised item (before the freeze); the viewer's hidden-fact search (unverified); the local commits on `milestone-v/s3-d7a-evidence` not pushed, and not merged into `master` beyond `2a25b97`; `docs/LEARNING_NOTES.md` §31's statement that an unreadable unit header is an input error, which is not true of abbreviations (correction not authorised).
- **S2 is complete. S3 planning is complete** (decisions above). The pre-WS1 decisions K-0 to K-5, J10 and D12-A1 item B.2 are recorded above; K-6 to K-8 (E2, the rest of D12-A1, the workload acknowledgement) were deferred; the scope reduction drops K-6 and D12-A1 except the filing-index clarification, and K-8 stays open. **S3 WS1 is done and merged** (entry above), and so is the WS2 sealing dependency (ADR-0010). **S3 WS2, the sealed collection tool and its offline tests, is done and merged** at `4fa7008`, CI green on the branch and on `master` (987 passed; entry above). The pilot itself has not been run: no data collected, no ground truth recorded, nothing scored. **No other S3 workstream has started or is authorised.** **S3 scope reduced** (owner-approved 2026-11-23; entry above): 9 companies, 144 headline cells plus Shell's negative control, frozen scoring definitions unchanged. **WS4a, the offline scoring script, is implemented**, its readings S-1 to S-10 are owner-accepted and the X5 annual-duration rule is in place (entries above). **The D7a decisions are recorded and the D7a collection is done** (run `d7a-20261125T130252Z`, 2026-11-25; 11/11 payloads, 13 sealed files, run and backup verified; entry above). Still pending for D7a: the offline external copy. The next steps, each needing its own owner authorisation: D12 activation (preparation decisions recorded and K-8 settled; entry above); the owner's ground truth for the 144 cells; WS4b (Tier 3: freeze, unseal, scoring, recheck, results); then WS5 (Tier 1) with D11. **D12 remains inactive**; no activation timestamp or expiry is assigned.
- Open items, each still awaiting its own owner decision. None is recorded as a prerequisite for S3, and none is part of S3's scope unless the owner adds it:
  - **S2-F1** (`Retry-After` negative or `nan`): record only; any fix is Tier 3 (WS3 entry above);
  - **the five uncovered areas** outside the approved WS3 list (`http.py` rate-limiter wait and cache clear, two validator branches, `config.llm_host`; WS3 "Excluded" above);
  - **publication findings F1, F3, F5 and F7** (`docs/reviews/PUBLIC-READINESS-2026-10.md`): needed before any publication, which is itself a separate owner decision.

---

## 2026-10-21/22 — Phase 2.5 regression gate, T5 correction, merge into `master`

All owner-approved. No live call, no evaluation re-run, no change to code, tests, cases, results, baselines, fixtures or snapshots.

### Offline regression gate G0–G8 (on `c3a41c9`): PASS
- Network blocked for the scripted checks (proxy variables pointed at a closed local port, shown to block `sec.gov` and the Gemini host); `uv run --offline --no-sync`, so nothing was installed.
- G1: 829 passed; golden replays and render snapshots 15/15; chat tests 268 passed.
- G2: the seven Phase 2.5 commits form a linear stack on `1ad8908` (each the direct parent of the next, no merges); `master` could fast-forward. In `cli.py`, `build_workflow`, `cmd_ask`, `cmd_trace`, `cmd_cache` and `cmd_golden` are AST-identical to `master`; `main()` gains only the `chat` subcommand.
- G3: cases sha256 `726dc152…` equal to the copy at `ae0a9de` and to the value recorded in the Step 4b result; no earlier result, case, baseline, fixture or prompt modified; tags unchanged.
- G4: baseline v2 re-scored 23/23 identical, validator output equal 23/23; 1 known outage run not re-scorable.
- G5: chat recomputation on a scratch copy: 40 turns, 0 differences; the regenerated report byte-identical to the committed one; frozen files unchanged.
- G6: the Phase 2 campaign report regenerated identically (after normalising Windows line endings); gate verdict PASS, 24/24 vs 23/23, 1.95×.
- G7: `run_chat_eval.py --dry-run` printed the approved scope with no call; all `fra … --help` exit 0; `fra trace` reads recorded chat turns.
- G8: tree clean, nothing written in the repository. All run folders named by the three result files exist locally under `runs/` (git-ignored): these checks are reproducible only where `runs/` is present.

### T5 documentation correction (`157dc8a`)
- Found by G7: LEARNING_NOTES §23 said T5 was seen live. The Step 4b traces record only T3 ×3, T4 ×1, T6 ×1 and T7 ×2; no trace contains `"ended": "clarification_needed"`.
- §23, §28 and the Step 4b closure entry corrected: T3i, T5, T6b, T8, `/cancel`, `/resume` and `/reset` are covered only offline. Documentation only; the gate remains applicable (nothing executable reads these files).

### Integration (M0–M4)
- M0: `master` = `origin/master` = `1ad8908`; branch = remote = `157dc8a`; tree clean; 7 single-parent commits; baseline tags unchanged.
- M1: `git merge --ff-only phase2.5/step5-docs`: `master` = `157dc8a`, no merge commit.
- M2 (offline, before pushing): 829 passed; golden and snapshots 15/15; baseline v2 23/23 identical; cases sha256 unchanged; `master`'s tree identical to the approved branch (`554a360`).
- M3: pushed without force; `origin/master` = `157dc8a`; baseline tags and the six Phase 2.5 step branches unchanged.
- M4: annotated tag **`phase2.5-complete`** → `157dc8a`, pushed. A release marker, not an evaluation baseline; it records ADR-0009, the Step 4b results, the gate and the limitations below.

### Limitations kept on record
- Operational completion 18/23: five conversations excluded by model-API HTTP 503 outages, not re-run; 103 retries for 150 calls.
- Small sample: 2–3 completed runs per core scenario, 1 per focused case; evidence of behaviour, not a reliability estimate.
- Live transitions T3, T4, T6 and T7 only; T3i, T5, T6b, T8, `/cancel`, `/resume` and `/reset` covered by offline tests only.
- Precedence is instructed and flagged, not enforced. Costs are estimates at list prices; a call interrupted in flight is not counted. The page does not show the carried context. Pending and parked questions do not survive the process.

### Next
- **Phase 3 has not started.** It needs a separate planning decision by the owner. (2026-10-23: Milestone V comes before any Phase 3 decision; entry above.)

---

## 2026-10-19/21 — Phase 2.5, Steps 1–5: chat context, `fra chat`, clarifications, live evaluation, documentation

Phase 2 merged into `master` (`1ad8908`, fast-forward) on 2026-10-18. Phase 2.5 design approved by the owner on 2026-10-19 with adjustments, recorded in **ADR-0009** (structured context, no replay of earlier assistant or tool messages; agent only; original vs composed question; conservative clarification handling; explicit company precedence; session limits on estimated cost).

### Step 1 (committed `508da3c`, branch `phase2.5/step1-chat-context`, pushed)
- `src/fra/agent/chat.py`: `ContextCompany`, `TurnContext`, `PendingClarification`; `turn_context`, `compose`, `context_usage`. Pure; the exact text sent to the model is pinned by tests.
- Tests 561 → 585.

### Step 2 (committed `5f63126`, branch `phase2.5/step2-chat-cli`, from Step 1, pushed)
- **`fra chat`** (`cli.py`): an input loop with `/context`, `/reset`, `/exit`. Each turn is built by the unchanged `build_workflow(mode="agent")`, with `max_cost_per_run_usd` = the smaller of the configured per-run limit and what is left of the session. The turn's clients are closed after it. UTF-8 input is set in `cmd_chat` only, where the stream allows it.
- **`ChatSession` and `run_turn`** (`chat.py`):
  - the loop gets the composed text; the writer, page and `report.json` get the user's own words;
  - `run_start` has the fields of `run()` plus `chat`; `context.json` records the offered context;
  - estimated cost is added once per turn from the trace, however the turn ends;
  - the context changes only after a finished turn with a validated report (replaced) or with no data (cleared); clarifications, early endings, reports with warnings and failures leave it unchanged;
  - `context_usage` and a comparison-word check flag a possible precedence failure in the CLI and the trace (`chat_turn`). Observation only.
- **Limits:** 20 turns; $0.10 session budget of estimated cost; $0.005 needed to start a turn. A refused turn builds nothing and sends nothing. `/reset` clears the context only. A model without a list price cannot start a chat.
- **A clarification ending** shows its page; the CLI says that answering it in the chat is not supported yet (Step 3).
- Tests 585 → **661**: `tests/unit/test_chat_session.py`, `tests/integration/test_chat_turns.py`, `tests/integration/test_chat_cli.py` (written first). Golden replays, snapshots, prompts and `fra ask` unchanged.

### Step 3 (committed `ff1ee2b`, branch `phase2.5/step3-clarification`, from Step 2, pushed)
- **Clarification state machine** (`chat.py`, ADR-0009 Decision 4): `ChatSession.pending` (AWAITING) and one `parked` slot; `classify_answer`, `is_independent_request`, `ambiguous_candidates`, `mentions_financial_term`. Decided from company ids, resolution records and the reply text, between `research()` and `report()`. No new model call, no change to the agent loop or the reply template.
- **Transitions:** T3 resolves only with a completed, validated report; **T3i** (candidate identified, research early or report with warnings) keeps the question pending; T4 asked again; **T5** writes no report and ends with `run_end` `"ended": "clarification_needed"`; T6 needs non-candidate data, every such company named in the reply (its resolving query or ticker) and a financial term, with no word count; T6b parks the old question for a new ambiguity; T7 changes nothing; T8 parks after 3 attempts.
- **Commands:** `/cancel`, `/resume` (refused while pending; resets attempts), `/reset` (clears pending and parked too), `/context` (shows them). Unresolved questions are printed when the session ends.
- **Owner adjustments applied:** no word-count rule; resolution vs completion (T3i); an explicit T5 terminal event.
- Tests 661 → **738**: `tests/unit/test_chat_clarification.py`; Step 3 sections in `test_chat_turns.py` and `test_chat_cli.py`. One Step 2 CLI test deliberately updated (the temporary "not supported yet" note is gone). Golden replays, snapshots, prompts and `fra ask` unchanged.

### Step 4a (committed `ae0a9de`, branch `phase2.5/step4a-chat-eval`, from Step 3, pushed)
- Offline evaluation infrastructure for the live chat evaluation (owner-approved D4-1 to D4-5 and three adjustments; ADR-0009 Decision 7). **No live call.**
- `evals/chat_cases.toml`: 20 core conversations (S1–S5 × 3, S6 × 5) and 3 focused (F1–F3), 46 turns; explicit expectations for every turn (companies by CIK, metrics, ending, transition, state, page). CIKs confirmed offline (saved runs, cached SEC company list).
- `src/fra/chat_eval.py`: loader; pure checks on four axes (plumbing, grounding, behaviour, environment), with data unavailability separate from interpretation; the runner over the production `run_turn` with `CostGuard` reused unchanged; health check in the evaluation ledger; stop conditions; atomic per-turn record; offline recomputation; report. `campaign.py` unchanged.
- `evals/run_chat_eval.py` (`--dry-run` makes no call; scope: core 40 turns est. $0.1026, focused 6 turns est. $0.0132) and `evals/chat_report.py` (offline).
- Tests 738 → **829**: `tests/unit/test_chat_eval_cases.py` (a passing and a failing outcome for every turn), `tests/unit/test_chat_eval_checks.py`, `tests/integration/test_chat_eval_runner.py` (pass/fail conversations, ledgers, guards and overshoot, stops, outages, interruption, supplement, recomputation, scripts).

### Step 4b (committed `42077d4`, branch `phase2.5/step4b-live-eval`, from `ae0a9de`, pushed): the live evaluation, 2026-10-20
- `uv run python evals/run_chat_eval.py --pause 10` on `ae0a9de`, owner-authorized; dry run first (scope as approved). Configuration: `gemini-3.1-flash-lite`, `reasoning_effort` unset, `MAX_COST_PER_RUN_USD` 0.10, `json_schema`; cases sha256 `726dc152…`. Not stopped; no re-run.
- Result: `evals/results/20261020-1613-ae0a9de-gemini-3.1-flash-lite-chat.json` and `.report.md` (regenerated offline: 40 completed turns recomputed, 0 differences).
- **Functional:** 18/18 conversations that completed passed (core 15/15, focused 3/3); 40/40 completed turns passed plumbing, grounding and behaviour.
- **Operational:** 18/23 conversations completed; 5 excluded, each by an HTTP 503 from the model API after retries (S6 runs 1 and 4, S5 run 1, S2 run 2, S3 run 3). No SEC outage. 45 of 46 planned turns ran (S2 run 2 stopped after its first turn).
- 150 model calls (149 + health check), 103 provider retries, 305,409 input / 15,306 output tokens, estimated $0.0993 at list prices (budget $0.15), 53 minutes.
- 32 written reports, all grounded on the first draft (196 numbers checked, 0 issues, no correction call); no `llm_fallback`; 0 precedence flags; cost ledgers agreed on every turn.
- Focused: F1 asked again, naming only the two remaining candidates (T4); F2 answered "Pfizer revenue?" as a new question (T6), parking the Johnson question; F3 researched Microsoft only.
- Two answer turns failed by outage after the research (S6 run 1 after `resolve_company`, run 4 at the writer) and kept the pending question with 0 attempts: T7 observed live.
- **Owner decision: Step 4b formally closed.** The five exclusions are not re-run. Limitations kept on record: the exclusions, the high retry count, the small sample (2–3 completed runs per core scenario, 1 per focused case), and the paths covered only offline: T3i, T5, T6b, T8, `/cancel`, `/resume` and `/reset` (corrected 2026-10-22 after the offline regression gate: T5 was omitted here and wrongly listed as seen live in LEARNING_NOTES §23; the Step 4b traces record only T3 ×3, T4 ×1, T6 ×1 and T7 ×2).

### Step 5 (branch `phase2.5/step5-docs`, from `42077d4`): documentation closure, 2026-10-21
- Documentation only; no code, test, prompt, case, result, baseline, fixture or snapshot changed; no live call.
- `CLAUDE.md`: status line (Phase 2 merged as `1ad8908`; Phase 2.5 status, not merged); the `fra chat`, `run_chat_eval.py` and `chat_report.py` commands; a standing rule that `evals/chat_cases.toml` and recorded chat results are frozen. Hard rules unchanged.
- `docs/ARCHITECTURE.md`: current as of Phase 2.5; rows for `fra.agent.chat` and `fra.chat_eval`; `fra chat` in the `fra.cli` row; an operational section on `fra chat` (limits as estimated cost, the one-call overshoot, when the context changes, the state machine, precedence as observation); an extension-point row. Points to ADR-0009 rather than repeating it.
- `docs/LEARNING_NOTES.md`: §21–§28 and the Phase 2.5 self-check.
- ADR-0009: status line names Step 5; Decision 7 gains a clarification (owner-requested) of "every conversation must pass" as applied: functional acceptance covers evaluable conversations; environment failures are excluded and reported as operational completion failures; `data_unavailable` still fails. It restates the rule committed at `ae0a9de` before the live run; no criterion or verdict changed.
- Owner-requested warning (`CLAUDE.md`, `ARCHITECTURE.md`): `evals/chat_report.py` overwrites the `.report.md` beside a recorded result; run it on one only with authorisation. The script is unchanged.
- Tests: **829 passing**, unchanged.
- Owner review: approved with the two clarifications above; committed and pushed on `phase2.5/step5-docs`.

### Open issues
- In-flight model calls interrupted by Ctrl-C have no usage data and are not counted.
- Precedence is instructed and observed, not enforced; measured in the live probe.
- A clarification's `plan.json` interpretation is the composed text (the loop's input); the page does not show it.
- A reply that names a company and a metric and gets the model to research a non-candidate is read as a new question (T6); the original is parked and printed, never lost. Whether the model picks a candidate for the right reason is measured live.
- Pending and parked questions do not survive the process.

### Next
- Done: the offline regression gate and the merge into `master` (entry above, 2026-10-21/22).

---

## 2026-10-18 — Phase 2, step 7: ADR-0008 and the default-mode decision

Branch `phase2/step7-adr0008`, from `phase2/step6-evals` (`66d368e`). Documentation only; plus one docstring. Not committed yet. `master` and both baseline tags are untouched.

### Done
- **Owner decision:** the workflow stays the default; the agent is available with `--mode agent`. Passing the acceptance gate is necessary, not sufficient (ADR-0008, Decision 3).
- **`docs/decisions/ADR-0008-agent-design-and-default-mode.md`:** the limited agentic extension and its compatibility boundary; the agent design as built; the default; evidence kept apart from decisions, limitations and unapproved future possibilities; reasons to reconsider.
- **PHASE-2 §10.11** (short pointer to the ADR); **LEARNING_NOTES §20** and the Phase 2 self-check; ARCHITECTURE and CLAUDE.md status lines.
- **`src/fra/cli.py`:** the `build_workflow` docstring now cites ADR-0008 instead of "until the evals decide" (owner-approved docstring-only change; no executable change).
- Tests: **561 passing**, unchanged. No live call.

### State
- **Step 7 complete** once the owner approves this diff and it is committed.
- **Phase 2 ready for integration:** the stack `be63710` → … → `66d368e` → step 7, all on separate branches.
- **Not merged into `master`.** Merging is a separate owner decision.

### Open issues (carried, see ADR-0008)
- Ending codes untranslated on Portuguese pages; singular wording with several companies; candidates repeated on clarification pages.
- Exact duplicate detection; the broad `json_schema` fallback; `interpretation` and `out_of_scope_parts` not number-checked.
- The agent is off the default path: run `evals/run_evals.py --mode both` to see a regression in it.

### Next
- Owner review of the Step 7 diff, then commit and push with approval.
- Then, separately: whether and how to merge the Phase 2 stack into `master`. Phase 2.5 (`fra chat`) and Phase 3 are not started.

---

## 2026-10-16 — Phase 2, step 6: the live campaign

Branch `phase2/step6-evals`. The campaign ran on `df1b49a` plus two owner-approved changes that were uncommitted at the time. Those changes, the four campaign artifacts and these notes were committed together on 2026-10-18, after the owner's closure review; not merged. `master` and both baseline tags are untouched.

### First attempt (kept as a record)
- `evals/results/20261016-1423-df1b49a-gemini-3.1-flash-lite-workflow-agent.json` (+ `.report.md`): stopped after 3 attempts by "3 provider outages in a row" (HTTP 503, all on `ambiguous-johnson`), $0, verdict NOT EVALUATED.

### Two approved changes (scoring unchanged)
- **Order:** gate cases first (`fra.campaign.order_cases`); within a case the modes take turns going first.
- **Report wording:** a criterion without evidence reads NOT EVALUATED, not FAIL.
- Tests: 556 → **561 passing** (5 new tests failed on the old code). PHASE-2 §10.10 and LEARNING_NOTES §19 updated.
- The campaign file records commit `df1b49a`; it ran that commit plus these two uncommitted changes, which affect neither scoring nor runs.

### Health check
- One call, benchmark configuration verified (gemini-3.1-flash-lite, `reasoning_effort` unset, runtime budget $0.10, `json_schema`; settings from environment variables, no `.env`): "ok", 8 in / 1 out, $0.0000035, 0 retries, 44.8 s.

### Campaign (`uv run python evals/run_evals.py --mode both --repeat 3 --pause 10`)
- Result: `evals/results/20261016-1550-df1b49a-gemini-3.1-flash-lite-workflow-agent.json`; report: same name, `.report.md`.
- 54 attempts, not stopped. Workflow 27: 25 completed, 2 outages (q1, q1-pt). Agent 27: 27 completed. No failures, no stops, no `llm_fallback` in any trace.
- **Acceptance gate (8 baseline cases, against baseline v2): PASS.**
  - Accuracy: agent 24/24 vs 23/23.
  - Grounding: 0 vs 0 final-report failures.
  - Cost: agent $0.0025 per completed run (1.95×) vs limit $0.0039.
- Costs: gate $0.0025 mean over 24 runs; failed attempts $0; campaign $0.0955 (completed $0.0948, outage $0.0008).
- Same session, informational: workflow 22/22, $0.0012 per run; agent 2.05× of it.
- Per-case cost ratios vs baseline v2: 1.45×–2.24×, except `q5-unknown-ticker` at 3.33× (2 calls against 1). The gate is the suite mean.
- Gate runs, by mode:
  - median latency: workflow 52.7 s, agent 75.0 s;
  - mean model calls: 1.73 vs 3.42;
  - mean tokens: 2,408 / 424 vs 7,490 / 444;
  - provider retries: 7 vs 40.
- Agent behaviour:
  - endings: 21 `finished`, 6 `clarification` (all expected);
  - every run used the minimum number of turns, with the same shape in all 3 repeats;
  - 0 tool errors, 0 duplicates, 0 classification calls;
  - both data tools in one turn where both were used;
  - first drafts grounded 17/18 (one "23%" for 23.97%, corrected by `write_fix`).
- Provenance: 105 cells present in both modes, 0 differences. Requested-versus-shown: no literal metric failures.
- `ambiguous-johnson` (outside the gate):
  - agent 3/3: resolved "Johnson", got the three candidates, asked which one was meant;
  - workflow 0/3: its planner rewrote "Johnson" as "Johnson & Johnson" and reported J&J's figures.

### Next
- Step 6 closed (2026-10-18). The comparison evidence is the saved report; no separate write-up.
- **Step 7:** the default-mode decision under §9 and ADR-0008. The owner's provisional preference: keep workflow as the default and the agent as an explicit alternative until step 7 documents the decision. Not started.

---

## 2026-10-15 — Phase 2, step 6: evaluation infrastructure (offline; no live campaign)

Branch `phase2/step6-evals`, on top of `phase2/step5-cli-rendering` (`83e0332`). Design approved by the owner on 2026-10-15 (D1–D7); offline infrastructure approved after a final review, committed and pushed, not merged. **Live campaign not run.** `master` and both baseline tags are untouched.

### Done
- **Evaluator 3** (`fra.evaluation`): `[expect.agent]` overrides, the `ending` check, the clarification figure check, informational requested-versus-shown coverage, and an `ambiguous` check for the new case. Workflow scoring identical to evaluator 2.
- **Baseline v2 re-scored offline** (`evals/rescore.py`; `evals/rescores/20261015-baseline-v2-evaluator-3.json`): 23/23 re-scorable runs identical; validator output equal to the saved reports 23/23; 1 outage run not re-scorable, as recorded.
- **Campaigns** (`fra.campaign`; `evals/run_evals.py --mode both`): interleaved modes, one file written after every attempt, outcomes (completed, failure, outage, stopped), error context, `CostGuard` for the $0.20 campaign budget and the $0.01 per-run limit (before every model call), stopping conditions, supplemental re-runs.
- **Report** (`evals/report.py`): per-mode tables, sample sizes, acceptance criteria against baseline v2, same-session workflow, per-case cost ratios, coverage, provenance, failed and outage attempts, `llm_fallback`. Old result files still give the old report.
- **Cases:** `[expect.agent]` tables added to the eight cases (their `[expect]` unchanged, tested against `83e0332`); new `ambiguous-johnson`, `gate = false`.
- **Tests:** 409 → **556 passing**. 104 in `test_evaluator_v3.py`, 43 in `test_eval_campaign.py` (written first; they failed on the missing modules), `test_eval_report.py` unchanged. Golden replays and workflow snapshots unchanged.
- **Final review (owner request, 2026-10-15):**
  - the gate's cost mean now uses completed runs only, as §10.2 says; failed attempts stay in the accuracy denominator and their cost is reported apart. No historical figure changes: baseline v2 has no failed attempts;
  - the report states three cost figures separately: gate cost, failed-attempt cost, campaign cost;
  - credentials are redacted from saved error fields (configured key and SEC contact verbatim, plus common credential patterns), before truncation;
  - tests added for: no model call beginning past a limit, the one-call overshoot, partial costs of interrupted attempts, the application budget acting on its own, redaction end to end;
  - baseline v2 re-scored again: 23/23 identical.
- **Docs:** PHASE-2 §10.10, LEARNING_NOTES §19, ARCHITECTURE, CLAUDE.md.

### Open issues
- **Live campaign not run.** Proposed: `uv run python evals/run_evals.py --mode both --repeat 3 --pause 10`, 54 attempts, ≈ $0.10 estimated, $0.20 budget.
- The evaluation limits can be exceeded by one model call (≈ $0.001); stated, tested.
- `run_evals.py` now writes the campaign format for every run, including workflow-only runs; the report reads both formats.

### Next
- With the owner's approval: the live campaign, then the comparison write-up.

---

## 2026-10-14 — Phase 2, step 5: `--mode`, trace and rendering of agent outcomes

Branch `phase2/step5-cli-rendering`, on top of `phase2/step4-agent-loop` (`c7acf18`). Design approved by the owner on 2026-10-14 (D1–D4); results approved for closure the same day, committed and pushed, not merged. `master` and both baseline tags are untouched.

### Done
- **Snapshots first.** Six workflow pages, one "found without data" page and two real Phase 1 traces with their `fra trace` output were captured from the unchanged `c7acf18` code, before the renderer was edited (`tests/fixtures/render/`, `tests/fixtures/trace/`, `tests/regression/test_render_snapshots.py`).
- **`fra ask --mode workflow|agent`**, default `workflow`; `build_workflow(..., mode=)`.
- **Rendering** (`LoopSummary`): clarification page with "Possible matches" from the provider's resolutions; incomplete-research banner; the corrected no-data sentence (D2); a mode line in agent mode; no writer and no data on a clarification (D1).
- **Compatibility:** `RunResult.loop` (default None); `report.json["agent"]` in agent mode only; `run_start.mode` in both modes (D3); readable trace lines for the four agent events, all other events unchanged.
- **Tests:** 374 → **409 passing**: 9 in `test_render_snapshots.py`, 26 in `tests/integration/test_modes_and_rendering.py` (written first; 22 of 26 failed before the implementation; 4 checked behaviour that already held). The three golden replays and all six workflow snapshots pass byte for byte.
- **Live smoke runs** (D4, after the offline suite passed): Apple 5-year question, 4 calls, $0.00309, validation passed (12 numbers), citations valid; no-company question, 1 call, $0.00058, clarification page. A first attempt of the second failed with HTTP 503 after three retries ($0, no call completed) and was retried once. Total $0.00367; no `llm_fallback`; 7 provider retries (503), 3 of them in the failed attempt.
- **Fixed from the smoke runs:** "1 model calls" / "1 loop calls".
- **Docs:** PHASE-2 §10.9, LEARNING_NOTES §18, ARCHITECTURE, CLAUDE.md.

### Open issues
- Ending codes are untranslated on Portuguese pages; "A company was identified (…)" is singular for several names; a clarification page may repeat the candidates in the limitations.
- Not observed live: a clarification with candidates, an incomplete ending, two companies.
- **Carried to step 6:** per-mode eval expectations (§10.4), `plan.metrics` in agent mode, the cost comparison. The agent's Apple run: 1.76× the workflow (one sample).

### Next
- Step 5 closed (2026-10-14): diff, fixtures and smoke figures re-verified against the traces, committed and pushed.
- **Step 6:** eval extensions and the workflow-versus-agent comparison. Not started.

---

## 2026-10-13 — Phase 2, step 4: the agent loop

Branch `phase2/step4-agent-loop`, on top of `phase2/pre-step4-reasoning-fallback` (`922b714`). Design approved by the owner on 2026-10-13 with six conditions. Results approved for closure by the owner on 2026-10-14; committed and pushed, not merged. `master` and both baseline tags are untouched.

### Done
- **`fra/agent/loop.py`** (new): `run_loop`, the control tools `finish_research` and `ask_clarification`, `LoopOutcome`, `AgentResearch`, `coverage_notes`. Prompts `agent.md` and `classify.md`.
- **`fra/agent/workflow.py`:** `run()` split into `research()` and `report()`. No behaviour change; `AgentResearch` overrides `research()` only.
- **`fra/agent/tools.py`:** `parse_arguments` and `error_result` extracted from the registry. No behaviour change; tool schemas untouched.
- **Owner conditions.**
  1. *Partial research:* an early ending and every company identified without data are the first limitations, in the report and in the writer's input. Tested with two companies asked and one retrieved, on an early and on a normal ending.
  2. *Same-turn calls:* checked against `ResearchState` on four orderings, with differing year sets, both limits and duplicates. One real dependency found and closed: a `company_id` resolved in the same turn is refused.
  3. *Classification failure:* the run fails with `LLMOutputError` and no report. `is_advice_request` has no default anywhere.
  4. *Cost accounting:* every model call goes through the trace (`loop_N`, `classify`, `classify_repair`, `write`, `write_fix`). The $0.10 runtime budget is checked before each; the 3× rule is not in the code.
  5. *Scope:* no CLI, renderer, evaluator, schema, golden or prompt (planner, writer) change.
  6. *Regression:* the 319 earlier tests and the three golden replays pass unchanged.
- **Tests:** 319 → **374 passing**. 50 in `tests/integration/test_agent_loop.py` (written first; they failed on the missing module), 5 in `tests/unit/test_agent_loop_contract.py` (after the probe).
- **Live probe** (`evals/probe_agent_loop.py`, run once after the offline suite passed, `gemini-3.1-flash-lite`, `reasoning_effort` unset, 5 calls, **$0.00266**; `tests/fixtures/llm/agent_loop_probe.json`). All seven checks passed.
  - Apple question, loop only: 3 calls, 6,959 in / 142 out, $0.00195. `resolve_company`, then both data tools in one turn, then `finish_research`.
  - No-company question: 1 call, 2,114 in / 35 out, $0.00058, `ask_clarification`.
  - Classification of an advice question: 155 in / 61 out, $0.00013, flagged.
  - Signatures replayed unchanged over three turns; no hidden thinking billed; no `llm_fallback`; 2 provider retries (503).
- **Docs:** PHASE-2 §10.8, LEARNING_NOTES §17, ARCHITECTURE, CLAUDE.md.

### Deviations from the approved design
- Added the same-turn `company_id` rule and the "identified, but no data was retrieved" limitation (conditions 2 and 1).
- The contract test pins the prompt text as well as the schemas.
- The probe cost $0.0027 against "about $0.002": a classification call was added to it, and the prompt is larger than estimated.

### Open issues
- **Cost margin is thinner than designed.** The first loop call is 2,123 input tokens (estimate: 1,600). Revised estimates: about $0.0033 for the Apple question with the writer (85% of $0.0039), about $0.0027 as a suite mean (2.1×). One sample; step 6 measures. Levers not used: a shorter prompt; accepting `finish_research` in the same turn as successful data calls.
- **`plan.metrics` in agent mode.** The model asked for `revenue` only and let `net_margin` bring net income. The report shows and cites it, but an eval that requires `net_income` in the plan would fail. Decide in step 6 (PHASE-2 §10.4).
- **Renderer, step 5:** the clarification question is not shown, and "No company could be identified" is printed when a company was found but nothing was retrieved.
- **Not observed live:** a text ending, a stall, the call limit, two companies, an ambiguous name.
- **Carried, unchanged:** exact duplicate detection; the broad `json_schema` fallback (it can fire on the classification and writer calls); model text in `interpretation` and `out_of_scope_parts` is not number-checked.

### Next
- Step 4 closed (2026-10-14): repository re-verified (diff, fixture sanitisation, 374 tests, golden replays, `master` and tags), committed and pushed.
- **Step 5:** `--mode`, trace rendering of tool calls, rendering of clarification results. Not started.

---

## 2026-10-12 — Before step 4: the `reasoning_effort` fallback made precise

Branch `phase2/pre-step4-reasoning-fallback`, on top of `phase2/step3-research-state` (`909a9e7`). Offline results approved by the owner on 2026-10-12; pushed, not merged. `master` and both baseline tags are untouched.

### Done
- **Root cause.** `complete()` dropped `reasoning_effort`, permanently, on any HTTP 400 whose text contained "reasoning". The text searched was our own exception string (URL and a body cut at 500 characters). The branch had no test.
- **Fix** (`fra/llm/openai_compat.py`, `rejects_reasoning_effort`): the fallback needs HTTP 400, a JSON error object, and either `error.param == "reasoning_effort"` or the exact identifier in `error.message` with a rejection phrase and no other `param`. Anything else is raised unchanged.
- **`HttpError.body`** (optional): the full response text, set where `InvalidRequest` is raised. Exception messages are unchanged.
- **Unchanged on purpose:** one retry; the `llm_fallback` event and its wording; the parameter stays dropped after a clear rejection; the `json_schema` fallback.
- **Tests:** 250 → **319 passing** (8 in `test_config.py`, 3 more in `test_full_stack.py`). 56 in `test_llm_reasoning_fallback.py` (written first), 2 in `test_http.py`. They cover seven explicit rejections, 17 unrelated or malformed bodies with and without tools, statuses 413 and 422, a failed retry, an outage during the retry, a tool conversation with a thought signature compared key by key, and both paths into the `json_schema` fallback. The golden replays pass unchanged.
- **Live probe** (`evals/probe_reasoning_effort.py`, run 2026-10-12 after commit `89808cc`, `gemini-3.1-flash-lite`, 2 calls, 2 HTTP attempts, $0.00032):
  - plain request: **accepted**, HTTP 200, 8 in / 124 out;
  - tool request: **accepted**, HTTP 200, 70 in / 77 out, asked for `get_warehouse_code({"colour":"teal"})` with provider data attached;
  - no fallback, no retry, no error body. Recorded in `tests/fixtures/llm/reasoning_effort_probe.json` (request bodies only; checked to contain no key or header).
  - `.env` has `LLM_REASONING_EFFORT` unset, as the earlier probes suggested.
- **Docs:** ARCHITECTURE (graceful degradation), LEARNING_NOTES §16, CLAUDE.md (the probe command).

### Open issues
- **The rejection path is still unobserved live.** Gemini accepts the parameter, so the detection rule has only been exercised offline, against documented error formats.
- **Controlled A/B** (`evals/probe_reasoning_ab.py`, 2026-10-12, 2 calls, 2 HTTP attempts, $0.00019; `tests/fixtures/llm/reasoning_effort_ab.json`). Same request, fresh clients, bodies differing only by the one key:
  - A, omitted: 8 in / 1 out, provider total 9, $0.000003, 11.8 s;
  - B, `"low"`: 8 in / 124 out, provider total 132 with `completion_tokens` still 1, $0.000188, 14.1 s;
  - no fallback, no retry; the provider reports no reasoning-token count in either.
  - **Observed:** 123 extra billed tokens with the parameter on this prompt. **Hypothesis:** `low` turns thinking on for this model. One sample of each; nothing is known yet about how it scales with real prompts or whether it improves answers.
- **Benchmark configuration for step 4:** keep `LLM_REASONING_EFFORT` unset, so both modes run as the effective configuration is today. Baseline v2's result file does not record the setting, so "v2 ran unset" is inferred (no fallback events; every probe since has found it unset), not proven.
- **Configuration made consistent (owner-approved, 2026-10-12).** Before: `.env.example` set `LLM_REASONING_EFFORT=low` and said it "limits" thinking tokens; the `Settings` dataclass default was `"low"`; `load_settings` gave `None` when the variable was absent. Now `.env.example` leaves it empty with the measured effect in its comment, and the dataclass default is `None`. `load_settings` is unchanged, and a value the user sets is still sent (tested). Only `tests/integration/test_full_stack.py` built `Settings` directly; it now checks both cases.
- **A stricter rule can miss a real rejection** worded without the parameter's name. The run then fails with the provider's message; unset `LLM_REASONING_EFFORT` or extend the phrase list with evidence.
- **The `json_schema` fallback is still broad** (any HTTP 400 while a schema is requested). Not changed here. It cannot fire on tool calls; it can on the plan and write calls.
- **HTTP 422 is not covered,** by decision, until a provider is seen to use it.
- **Carried from step 2, unchanged:** fixed schema token cost; metric and formula descriptions adding prompt tokens; order-sensitive duplicate detection; ambiguous-candidate re-resolution. The step 4 prompt must also explain `company_limit` and `year_limit`.

### Next
- Owner review, then commit. Then, with approval, the live probe.
- **Step 4:** the agent loop. Design first. Every benchmark trace is checked for `llm_fallback` before its cost is compared.

---

## 2026-10-08 — Phase 2, step 3: `ResearchState` and the adapter to the Phase 1 contract

Branch `phase2/step3-research-state`, on top of `phase2/step2-tool-registry`. Approved by the owner on 2026-10-09; pushed, not merged. `master` and both baseline tags are untouched.

### Done
- **Owner decisions recorded** (PHASE-2 §10.7): union of selected years; rectangular output; prior year kept but not visible; indicators recomputed at the end; limits of 3 companies and 10 visible years enforced in the state; planner-only fields passed in; ambiguous attempts reconciled by candidate list only.
- **`fra/agent/assembly.py`** (new): `assemble_company`, `assign_sources` and four limitation texts, moved out of `workflow.py` without change. `execute` now calls them.
- **`fra/agent/state.py`** (new): `ResearchState`, `DataRequest`, `ResearchLimitError`, `adapt`, `requested_cells`.
- **`fra/agent/tools.py`:** `ToolSession` holds a `ResearchState`; handlers take the call ID and record a `DataRequest` as their last step; two new recoverable errors, `company_limit` and `year_limit`. Tool schemas are unchanged.
- **Tests:** 182 → **250 passing**: `test_assembly.py` and `test_research_state.py`, both written first (they failed on the missing modules). Five lines of `test_tools.py` now read `session.state`.
- **Phase 1 unchanged:** a frozen copy of the old `execute` matches the new one on 19 plans; the three golden replays pass; the same goldens replayed through the tools and `adapt` meet the recorded expectations.
- **Not touched:** schemas, validator, renderer, evaluation, golden recorder and fixtures, prompts, CLI, LLM layer. No live call was made.
- **Docs:** PHASE-2 §10.7, LEARNING_NOTES §15, ARCHITECTURE, CLAUDE.md.

### Open issues
- **`reasoning_effort` fallback** (from step 1): still to be fixed in its own commit before step 4.
- **New error kinds** `company_limit` and `year_limit` must be explained in the step 4 prompt.
- **A not-found query stays a limitation** even when a differently spelled query then succeeds: code cannot link the two. To watch in the agent evals.
- **Carried from step 2, unchanged:** fixed schema token cost; metric and formula descriptions adding prompt tokens; order-sensitive duplicate detection; ambiguous-candidate re-resolution.

### Next
- The `reasoning_effort` fix (done on 2026-10-12, entry above).
- **Step 4:** the agent loop, `finish_research` (which supplies `interpretation`, `is_advice_request`, `out_of_scope_parts` to `adapt`), `ask_clarification`, limits. Design first.

---

## 2026-10-07 — Phase 2, step 2: tool registry and the three data tools

Branch `phase2/step2-tool-registry`, on top of `phase2/step1-tool-calling-adapter` (pushed, not merged). `master` and both baseline tags are untouched.

### Done
- **Owner decisions recorded** (PHASE-2 §10.6): three tools with `company_id`; year arguments on `calculate_indicators`; no source IDs in tool results, with provenance kept in the session; the year-selection extraction; a live schema check.
- **`fra/agent/tools.py`** (new):
  - `ToolRegistry.execute`: tool lookup, JSON parsing, pydantic validation, duplicate detection, error results the model can recover from.
  - Three thin handlers over existing code: `resolve_company`, `get_financials`, `calculate_indicators`.
  - `ToolSession`: resolved companies, every resolution attempt, fetched series with their sources, calls already made. Nothing more.
- **`fra/analysis/years.py`** (new): `select_years`, the Phase 1 rule moved without change. `ResearchWorkflow._select_years` now calls it; that is the only change to `workflow.py`.
- **Failure behaviour:** request mistakes come back as `{"status":"error","kind":...}`; SEC and network failures are raised and end the run.
- **Tests:** 128 → **182 passing**. 52 in `test_tools.py` (written first; they failed on the missing module), 2 in `test_tool_schema_contract.py`.
- **Live schema check** (`evals/probe_tool_schemas.py`, `gemini-3.1-flash-lite`, 1 call, 818 in / 16 out tokens, $0.00023): the provider accepted the three production schemas unchanged and asked for `resolve_company({"query":"Apple"})`. No tool was executed and no SEC request was made. Recorded in `tests/fixtures/llm/tool_schemas_probe.json`.
- **Docs:** PHASE-2 §10.6, LEARNING_NOTES §14, ARCHITECTURE, CLAUDE.md.

### Open issues
- **Fixed schema cost.** The three schemas make every loop call about 800 input tokens before any result (about $0.0002). To watch when the loop is measured; not acted on now.
- **`reasoning_effort` fallback** (from step 1): must be fixed in its own small commit before the step 4 loop. Owner-approved classification.
- **Final text message's signature** (from step 1): deferred beyond Phase 2, on the condition that the step 4 loop ends when the model returns plain text and never replays that message. Revisit if that changes.

### Decisions owed by step 3 (`ResearchState`)
- How several calls for one company, each with its own selected years, combine into the single `fiscal_years` of `CompanyData`.
- What the session must record about *what was asked for* (metrics, formulas, years) so that a `ResearchPlan` and a `ResearchData` can be built from it (PHASE-2 §10.3).
- Whether formula results are stored or recomputed at the end, and how the prior year of a growth formula keeps its source, as `execute` does today.

### Next
- **Step 3:** design `ResearchState` and its adapter to the existing `ResearchPlan` / `ResearchData` contract. Design first; the golden replays are the safety net.

---

## 2026-10-07 — Phase 2, step 1: tool-calling types and adapter support

Branch `phase2/step1-tool-calling-adapter` (from `master` at `3d5dc79`). A private GitHub remote (`origin`) now holds `master` and both baseline tags.

### Done
- **Review before coding.** `docs/design/PHASE-2.md` was compared with the code and baseline v2. The findings are in its new **§10 Amendments**:
  - stale statements, and the 109-test offline baseline;
  - the exact definition of the 3× cost rule, and provider outages excluded from quality comparisons;
  - evaluator 2 and date grounding;
  - what the planner supplies downstream, and the eval expectations that must change for agent mode.
- **Types** (`fra/llm/types.py`): `ToolSpec`, `ToolCall`; `Message` gains the `tool` role, `tool_calls` and `tool_call_id`; `LLMResponse` gains `tool_calls`; `LLMClient.complete` gains an optional `tools`.
- **Adapter** (`fra/llm/openai_compat.py`):
  - sends `tools`; replays assistant tool calls and `tool` results; reads `tool_calls` from the response;
  - arguments stay raw text; a missing ID is replaced by a unique one;
  - anything else on a tool call is kept in `provider_extra` and sent back unchanged;
  - `tools` together with `json_schema` is rejected before anything is sent.
- **Existing requests are unchanged.** A test pins the exact body of a request without tools. No workflow path changed, so no live eval run was needed.
- **Tests:** 109 → **128 passing**. 16 in `test_llm_tools.py` (written first; they failed on the missing `ToolCall` import), 3 in `test_llm_tool_contract.py`.
- **Live probe** (`evals/probe_tool_calling.py`, `gemini-3.1-flash-lite`, 2 calls, $0.00018): all five checks passed.
  - Two parallel tool calls in one response, each with a provider ID; arguments as JSON text; no `content` key.
  - Gemini attaches `extra_content.google.thought_signature` to the first call. A one-off replay **without** it was rejected with HTTP 400, so `provider_extra` is required.
  - Two provider retries (503) happened during the probe, the same instability the baselines show.
  - The exchange is recorded in `tests/fixtures/llm/tool_probe.json` and replayed offline by the contract test.
- **Docs:** PHASE-2 §10, LEARNING_NOTES §13, ARCHITECTURE, CLAUDE.md (status line and the probe command).

### Open issues
- **Fallback risk, not changed here.** `complete()` drops `reasoning_effort` on any HTTP 400 whose text contains "reasoning". A tool-related 400 with that word would trigger it wrongly. The thought-signature error does not contain it. Revisit when the loop exists.
- **Message-level signature.** The assistant's final text message also carries a `thought_signature`. We do not keep it: no design step replays a text turn to the model. If Phase 2.5 (`fra chat`) does, this needs another look.
- **3× definition:** confirmed by the owner on 2026-10-07 as written in PHASE-2 §10.2. The toy probe's cost is not evidence about it.

### Next
- **Step 2** (`docs/design/PHASE-2.md` §8): the tool registry and the three data tools over existing code, with unit tests. Explain the registry design and its main alternative before coding.
- Before step 3, settle the `ResearchState` → `ResearchPlan` / `ResearchData` boundary described in PHASE-2 §10.3.

---

## 2026-10-06 — Ready to start Phase 2

### Done
- Baseline v2 committed as `7e6f461` and tagged `phase1-baseline-v2` (`phase1-baseline-v1` remains on the pre-fix commit).
- The three Phase 2 owner decisions are now recorded in the repo: `docs/design/PHASE-2.md` §9, "Owner decisions". Before this they were only in the claude.ai Project notes.
  1. Design approved as written.
  2. Single-turn clarification only; `fra chat` memory later (Phase 2.5).
  3. Default mode decided by the evals against baseline v2: at least as accurate, no added unmatched numbers, at most 3× the workflow's cost.

### Next
- **Phase 2, step 1** (`docs/design/PHASE-2.md` §8): tool-calling types in `fra.llm.types` and tool-call support in the OpenAI-compatible adapter, with mock-transport tests.
- Following CLAUDE.md, start by explaining tool calling and the proposed design (with the main alternative) before writing any code. Work on a Phase 2 branch.

---

## 2026-10-06 — Phase 1 baseline v2 approved; Phase 1 complete

### Done
- **Baseline v2 recorded and approved:** `docs/baselines/PHASE-1-BASELINE-V2.md`, result file `evals/results/20261006-1117-d08766d-gemini-3.1-flash-lite.json` (commit `d08766d`, evaluator 2, `gemini-3.1-flash-lite`, `--repeat 3`).
  - **23/24 raw; 23/23 excluding the provider outage.** The one failure is an HTTP 503 from the Gemini API (`q5-unknown-ticker`, run `20261006-111648`): three retries, no LLM call completed.
  - 0 factual, numeric, date or citation failures; 0 workflow or tool failures.
  - All 18 saved final reports pass evaluator 2. Every first draft passed, so there were 0 `write_fix` calls.
  - `q2-msft-vs-alphabet` and `q3-nvidia-ratios-fy2025`: 3/3 each, all dates grounded, no date issues.
  - Estimated cost: $0.0299 for the 24-run set, $0.00130 per completed run.
  - Median latency 12.0 s, dominated by provider retries.
- **v1 → v2:**
  - accuracy unchanged (no number or citation failure in either);
  - the 3 date false positives and the 9 correction calls they forced are gone;
  - LLM calls per completed run 1.96 → 1.78; cost per completed run $0.00183 → $0.00130.
  - Caveat: v2 is one 24-run set, v1 is two.
- **Phase 1 corrected baseline is complete.**
  - Baseline v2 is the active Phase 1 comparison baseline for Phase 2.
  - Baseline v1 (`docs/baselines/PHASE-1-BASELINE.md` and its two result files) stays the historical pre-fix record, unchanged.
- **Correction:** the earlier entry today listed hand-checking the q1/q3 expected values as still open. That was wrong: all eight eval case files already had `verified = true` (set after 2026-10-01), and the v2 results record `verified: true` for every case.

### Owner actions
- Commit the baseline-v2 documentation and the v2 result file, then `git tag phase1-baseline-v2`: done (commit `7e6f461`, tagged).

### Next
- **Phase 2**, step 1: tool-calling types and adapter support (`docs/design/PHASE-2.md` §8), starting with an explanation of tool calling before any code. Its results are compared against baseline v2 with evaluator 2.

---

## 2026-10-06 — Number checker: dates validated as dates (ADR-0007)

### Done
- **Root cause of the baseline-v1 date failures.**
  - The number checker split dates such as "2026-06-30" into `2026`, `06` and `30`; the skip rule removed only years and integers ≤ 10, so days and months above 10 were flagged as invented figures.
  - Writer rule 4 asks the model to mention these dates.
  - Analysis: `docs/design/NUMBER-CHECKER-DATES.md`.
- **Fix: option B** (ADR-0007), commit `b2981cc`, `src/fra/agent/validate.py` only.
  - Recognised dates are calendar-checked and must match a period start, period end or filing date in the data ("Date not found in source data" otherwise).
  - They are kept out of the number check; unrecognised date-like text still goes through it (fail safe).
  - `dates_checked` is a new counter; `numbers_checked` counts financial figures only.
  - Tests at `b2981cc`: 39 passed in `test_validate_dates.py` + `test_validate.py`; full suite 106 passed. The golden replays are unchanged.
- **Offline re-score of baseline v1** (saved artifacts only, no API calls):
  - The old checker, replayed on the saved reports, reproduced every recorded verdict.
  - 35 final reports re-scored. Exactly 3 changed, all fail → pass, all the known date false positives: q2 `20260930-144448`, q2 `20261001-154127`, q3 `20260930-144802`.
  - No passing report became a failure. Non-date numbers, `numbers_checked` outside dates, and citation results were identical in every report.
  - 13 of the 48 results had no report text and could not be re-scored: 12 by design (`live-no-company-followup`, `q5-unknown-ticker`) and 1 HTTP 503 error (`20261001-153639`).
  - First drafts are not saved, so the "First draft ok" column cannot be re-scored.
  - With the corrected checker, both baseline runs would score 24/24 instead of 22/24.
- **Eval reporting and versioning.**
  - Result files now record `evaluator_version` (`fra.evaluation.EVALUATOR_VERSION = 2`). Files without it, which are the two baseline-v1 files, were scored by evaluator 1.
  - `evals/report.py` shows the version per file and adds a "date not in source data" category. Older result files still work.
  - New run traces record `dates_checked` next to `numbers_checked` in each `validation` event (an added field; older traces without it still read normally).
  - 3 new tests (2 report, 1 trace); the full suite is now 109.
- **Baseline v1 stays the historical pre-fix record.** `docs/baselines/PHASE-1-BASELINE.md` and both `evals/results/` files are unchanged.

### Owner actions
- Record baseline v2 live on the fixed commit: done later the same day (entry above).

### Next
- Baseline v2, then Phase 2, step 1 (`docs/design/PHASE-2.md` §8). The agent-design ADR is now numbered ADR-0008 there, because ADR-0007 is the date decision.

---

## 2026-10-01 — Phase 1 baseline recorded; ready to start Phase 2

### Done
- Owner recorded the three golden runs (`apple_revenue`, `apple_growth_comparison`, `largest_year`) and two eval baselines (`--repeat 3` on 2026-09-30 and 2026-10-01). Both: **22/24**.
- Golden replays verified: 75 offline tests passed with the golden fixtures, now 77 with the eval-report tests.
- Baseline analysed and documented in `docs/baselines/PHASE-1-BASELINE.md`, with every failure classified:
  - **3 date false positives:** the checker reads the digits of ISO dates as figures. Prompt rule 4 and the checker contradict each other.
  - **1 provider outage:** Gemini HTTP 503 persisted after 3 retries.
  - **0 real grounding failures in final reports;** 1 genuine first-draft slip ("23%" for 23.97%) was caught and corrected.
- New `evals/report.py`: a per-case breakdown (numbers, final grounding, first-draft pass, unmatched-number kinds, LLM calls, provider retries, latency, cost). Phase 2 will use it to compare the two modes.
- `q2-msft-vs-alphabet` relabelled as a structural case: it has no expected values to hand-verify.
- Docs: the test command is `uv run python -m pytest` (the owner found plain `uv run pytest` doesn't work on their Windows setup).
- Answered open questions: Test 2's third call was `write_fix` ("23%"); all `SourceUnavailable` retries were Gemini 503s, never sec.gov.

### Owner actions still open
- Hand-check five numbers against the 10-Ks (`docs/baselines/PHASE-1-BASELINE.md` §4), then set `verified = true` in the q1 and q3 case files.
- Decide whether to fix the checker's date handling, and when (§5 of the baseline doc). It is deliberately not fixed yet.

### Next
- Phase 2, step 1: tool-calling types and adapter support (`docs/design/PHASE-2.md` §8).

---

## 2026-09-29 — Phase 1 validated live; Phase 2 designed (not built)

### Phase 1 validation evidence (owner, live SEC data + Gemini)
| Test | Question | Result | Numbers checked | LLM calls | Est. cost |
|---|---|---|---|---|---|
| 1 | How did Apple's revenue and net margin evolve over the last 5 fiscal years? | PASS | 13, 0 issues | 2 | $0.0017 |
| 2 | Compare Apple's revenue growth with net margin over the last five years. | PASS | 14, 0 issues | 3 | $0.0034 |
| 3 | Which year had the largest decline in revenue? (no company) | PASS: no company guessed, no data fetched | — | 1 | $0.0005 |

Apple FY2021–FY2025 values and the derived margins/growth rates were independently recomputed and match. Verdict: Phase 1 complete (see `docs/design/PHASE-2.md` §1).

### Done this session
- ADR-0006 (value vintage: "as most recently reported"); every report now states the policy (en/pt).
- Regression protection:
  - `fra golden record` freezes a validated live run (trimmed real SEC data + the real LLM outputs) into `tests/fixtures/golden/<name>/`; `tests/regression/test_golden_runs.py` replays it offline and requires identical companies, values, indicators, sources, validation result and call count.
  - The machinery is itself tested on synthetic data.
  - Live questions 2 and 3 added as eval cases.
- Phase 2 design written: `docs/design/PHASE-2.md`.

### Owner actions before Phase 2 code (all done 2026-09-30 / 2026-10-01; kept for history)
1. **Freeze the three validated runs as golden tests** (use your actual run folder names):
   ```
   uv run fra golden record runs/<test-1-folder> --name apple_revenue_margin_5y
   uv run fra golden record runs/<test-2-folder> --name apple_growth_vs_margin_5y
   uv run fra golden record runs/<test-3-folder> --name no_company_followup
   uv run pytest
   git add tests/fixtures/golden && git commit -m "Golden runs from Phase 1 live validation"
   ```
2. **Record the Phase 1 eval baseline** (also runs Q2, Q3 and the advice case live for the first time):
   ```
   uv run python evals/run_evals.py --repeat 3
   ```
   Commit the file it writes in `evals/results/`.
3. In the Test 2 trace, check whether the third LLM call was `plan_repair` or `write_fix`, and note it here. Check whether the `SourceUnavailable` retries were for sec.gov or the LLM endpoint.
4. Decide the three questions in `docs/design/PHASE-2.md` §9.

---

## 2026-09-27 — Phase 1 built (offline-verified)

### Done
- Decisions recorded as ADR-0001 … ADR-0005 (LLM provider, data source and CVM path, no-frameworks policy, workflow-before-agent, report language).
- Data layer: `HttpClient` (allowlist, rate limit, retries, SQLite cache), `FinancialDataProvider` interface, EDGAR provider (tag fallback, annual filter, dedupe by latest filing, fiscal-year labelling), ticker resolution.
- Formula registry (10 indicators, one fixed definition each).
- LLM layer: provider-neutral types, OpenAI-compatible adapter over `httpx`, structured output with one repair attempt, price table.
- Workflow: plan → execute → write → validate (one corrective retry) → render; bilingual output; budget limit; JSONL trace.
- CLI: `ask`, `trace`, `cache clear`.
- Evals: checker + runner + 6 cases (Q1 en/pt, Q2, Q3, Q5 advice, Q5 unknown ticker).
- 68 offline tests passing (unit, integration with fakes, full stack with mock transports).

### Not yet verified — needs the first live run on the owner's machine
The build environment could not reach sec.gov or Google's API, so:
1. **No live run has happened yet.** The first `uv run fra ask …` is the real integration test.
2. **Gemini's compatibility endpoint** has not yet been confirmed to accept our `json_schema` requests and `reasoning_effort`. Automatic fallbacks exist (they are logged in the trace as `llm_fallback`).
3. **Eval expected values are unverified** (`verified = false` in the case files). They came from memory of published results and must be checked against the actual 10-Ks before they count.

### Next (in order)
1. First live run: `uv run fra ask "How did Apple's revenue and net margin evolve over the last 5 fiscal years?"`, then `uv run fra trace runs/<folder>`. Check the numbers against Apple's 10-K.
2. If the model ID or endpoint fails, fix `.env` (the model ID may have changed) and record what happened here.
3. Verify eval expected values against the filings; set `verified = true`; add values for Q2 and Q3 (latest fiscal years).
4. Run the eval suite 3 times, record the pass rate and cost here.
5. Then start Phase 2 (tool-calling agent), beginning with an explanation of tool calling before any code.

### Open issues / ideas
- The validator skips written-out numbers ("three billion"); consider a check if the evals show the model using them.
- Consider caching LLM responses for evals (deterministic re-runs at zero cost) if eval runs start hitting free-tier limits.
