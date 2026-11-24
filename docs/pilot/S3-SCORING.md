# S3 scoring (WS4a)

*Milestone V, S3 financial-correctness pilot, reduced scope (PROGRESS, "S3 scope reduction", 2026-11-23). Workstream WS4a, Tier 2, authorised by the owner on 2026-11-24. Tool: [`evals/pilot/s3/score.py`](../../evals/pilot/s3/score.py). It reuses the collection tool's definition check, run verification and unseal gate ([S3-COLLECTION.md](S3-COLLECTION.md)).*

**What this document does not authorise.** `score` on real data is **WS4b**, which needs its own Tier 3 authorisation: freezing the ground truth, unsealing, scoring, rechecking and committing the results. WS4a authorises no D7a run, no D12 activation and no ground-truth work. K-8 and D11 stay open.

## 1. Commands

| Command | Reads sealed data | What it does |
|---|---|---|
| `check --ground-truth <csv> --fy0 <csv>` | no | Validates the ground truth and `fy0.csv`. The owner can run it before the freeze, so a malformed file is never frozen. |
| `score <run-folder> --key-file … --freeze-commit … --ground-truth … --ground-truth-sha256 … --fy0 … [--judgments …] [--adjudication …] --out <new folder>` | yes, in memory | WS4b only. Refuses unless every gate check passes, then writes `results.json` and `results.md` to a new folder. |

`score` refuses, before decrypting anything, unless:
1. the definition is the frozen `definition-v1.toml` (name and SHA-256);
2. the three freeze checks of decision E pass for the ground-truth file: the freeze commit is an ancestor of HEAD, the file at that commit has the given SHA-256, and the working copy still has it;
3. `fy0.csv` is in the freeze commit with exactly the bytes of the working copy;
4. the output folder does not exist yet;
5. every input file is valid (§2);
6. the run verifies against its manifest with the key, raw files included, and was collected under the same definition hash.

Raw responses are decrypted in memory only and never written in plaintext. Relative paths are taken from the repository root, the same files the gate checked.

## 2. Inputs

| File | Who writes it | When | Frozen by the gate |
|---|---|---|---|
| Ground truth: a copy of `ground_truth_template.csv` with the same 23-column header | owner | before the freeze, blind | yes (hash) |
| `fy0.csv`: `company_key,fy0,fy0_source` | owner | before the freeze, blind | yes (unchanged since the freeze commit) |
| `judgments.csv`: `cell_id,d,misfit_subtype,reason` | owner | after the join; non-blind | no |
| `adjudication.csv`: the 23 template columns plus `reason,evidence` | owner | after the recheck (X3) | no |

- **Ground truth:** exactly one row for each of the 144 headline cells and no other row. There are no Apple rows, no small-cap slot rows and no Shell rows. Rows for `not_applicable`, `not_presented` and `undeterminable` need no figure.
- **`fy0.csv`:** one row for each of the 9 companies. `fy0` is the fiscal year of the D3-selected FY0 filing (P4). `fy0_source` is `dei`, `printed_fiscal_year` or `period_end_year` (R4 steps 1–3; anything but `dei` means `fy_focus_missing`). The frozen template has no column for FY0, so it is recorded in this file and frozen with the ground truth.
- **`judgments.csv`:** only for a cell where FRA's concept differs from the ground-truth concept, or an `N_SPURIOUS` cell:
  - `D_EQUIVALENT` needs a written reason;
  - `D_MISFIT` needs a subtype from the frozen list.
  
  A judgment on a cell whose D the rules already fix (D_FIT, D_NA, or a dimensional fact) is refused.
- **`adjudication.csv`:** replaces a cell's ground-truth row for scoring and requires a reason and evidence. Ground truth v1 is never edited.

## 3. What is computed (frozen rules, unchanged)

Per headline cell:
- the expected label: FY0, or FY0 − 4 for FYm4;
- FRA's value under that label;
- the C11 case (A1a, A1b, A2, B1, B2, NGT_ABSENT, NGT_PRESENT, UNDETERMINABLE);
- N with its subtype, then D;
- the summary class, taken from the TOML's 12 `nd_pairs`.

**Tolerance:** `|FRA − GT| ≤ p/2` inclusive, with `p = m × 10^(−d)`, in exact decimal arithmetic. Capex is compared as a positive magnitude.

**SOURCE_CONFLICT** is checked for every N_MISMATCH + D_FIT cell. Each of the eight conditions is evaluated as true, false or "cannot be established":
- every condition true → SOURCE_CONFLICT;
- any condition false → WRONG_VALUE (confirmed);
- otherwise → WRONG_VALUE with `sc_unverifiable`, counted as an error and listed separately.

**X5** is applied to every B2 cell.

**Measures (M1, X1):**
- numeric and strict accuracy: point value, lower bound and upper bound;
- definition-fit rate over A1a, A1b and A2 cells;
- the N × D matrix;
- per-company and per-metric tables. Each hypothesis is one company, and H-LTD is the `long_term_debt` row of the per-metric table.

**Lists for the owner:** every non-CORRECT cell (the recheck); cells with a pending D judgment; equivalence-judged cells; adjudicated cells.

**Shell's negative control (D5, C5):** the six checks, the 13 cell results and the company verdict.

**Not computed (scope reduction):**
- the C4 20% re-read sample;
- the C1 indicator table;
- the label-event tables;
- Apple;
- the 16 small-cap slot cells.

## 4. Readings the frozen files leave open

These are fixed in `score.py` and covered by tests. Each is for the owner to accept at the WS4a review. None changes a class, pair, measure or condition.

| # | Open point | Reading in `score.py` |
|---|---|---|
| S-1 | The template has no FY0 column (P4, R4) | `fy0.csv`, frozen in the same commit as the ground truth |
| S-2 | `vintage` has no operational definition | After scale, sign and sign_scale fail: FRA's value comes from a filing other than the D3-selected one (different accession) |
| S-3 | X5's "present in the sealed snapshot" | A USD row of the ground-truth concept whose period end is within 7 days of the ground-truth period end |
| S-4 | D5's "US-GAAP USD annual facts" for Shell | A USD row with `fp = "FY"` under any of FRA's candidate tags. Company verdict: INCONCLUSIVE if the HTTP, name or `ifrs-full` check fails or Shell was not collected; OK if every check passes and all 13 cells are OK; otherwise FAIL |
| S-5 | Unit header, verbatim | Multiplier from "thousand", "million" or "billion"; none of these → 1 (write "none printed" when no header is printed). A non-USD currency, two multipliers or an empty header is an input error |
| S-6 | Printed sign, verbatim | Parentheses or a leading minus in the figure, or `printed_sign` of `()`, `-` or `minus`, means negative. Contradictory or unknown signs are input errors (an anomaly for the owner) |
| S-7 | Presence `zero` | Figure is a dash, blank or 0; ground truth is 0. The tolerance comes from the unit header and decimals if recorded, otherwise from a multiplier of 1 |
| S-8 | D when the concepts differ and no judgment exists | D_MISFIT/other, listed as pending: COINCIDENTAL_MATCH or DEFINITION_MISMATCH until the owner judges it. A ground-truth fact with dimensions is always D_MISFIT/dimensional_context |
| S-9 | SOURCE_CONFLICT conditions 3, 7 and 8 | (3) holds when the ground truth records the iXBRL concept (G8). (7) looks up the snapshot fact with FRA's concept, accession and period: not found → cannot be established; found with another value → false. (8) compares that fact with the printed figure using the cell's tolerance |
| S-10 | B1 | Some FRA value, under any other label, has a period end within 7 days of the ground-truth period end |

## 5. Outputs

`results.json` holds:
- the inputs' hashes (definition, ground truth, `fy0.csv`, judgments, adjudication) and the run id and as-of date;
- the measures and the tables;
- every cell with its case, N, D, subtypes, flags and FRA's value, plus the SOURCE_CONFLICT conditions where they apply;
- Shell's control.

`results.md` is the same in a readable form. Whether these files are committed as frozen evidence is D11's question (WS5); WS4b commits them under its own authorisation.

## 6. Verification

```
uv run python -m pytest tests/unit/test_s3_score_rules.py tests/integration/test_s3_score.py
```

- `tests/unit/test_s3_score_rules.py` (82 tests): every case and subtype; tolerance boundaries; capex; P2 precedence; X5; all three SOURCE_CONFLICT outcomes; the measures and X1 bounds; input validation; Shell's verdicts.
- `tests/integration/test_s3_score.py` (10 tests): a synthetic run collected with the WS2 collector, a ground truth frozen in a temporary git repository, and `score` end to end. The expected classes and measures are checked exactly, along with every gate refusal.
