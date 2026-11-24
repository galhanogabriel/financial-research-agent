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

## 4. Readings the frozen files leave open (owner-accepted 2026-11-24)

The frozen files leave ten points open. `score.py` fixes a reading for each, and the owner accepted all ten on 2026-11-24, S-3 in its narrower form. None changes a class, pair, measure, threshold or condition. `measures()` reads only each cell's N value and its summary class. The class comes from the TOML's frozen `nd_pairs`. Subtypes, D subtypes and flags never enter a measure or a class lookup.

Tests are in `tests/unit/test_s3_score_rules.py` (unit) and `tests/integration/test_s3_score.py` (integration).

### S-1. FY0 is recorded in `fy0.csv`

- **The gap:**
  - P4 and R4 make FY0 the fiscal year of the D3-selected filing. K-4/P1 need it to know which FRA value is "under the right label".
  - The frozen 23-column template has no column for it.
- **Reading:** a separate owner file with one row for each of the 9 companies: `company_key,fy0,fy0_source`.
  - `fy0_source` is `dei`, `printed_fiscal_year` or `period_end_year`, R4's three steps.
  - FYm4 = FY0 − 4, from `fym4_offset_years`.
  - Code: `load_fy0`, the label in `score()`, `require_unchanged_since_freeze`.
- **Why nothing frozen changes:** it records a value P4 already requires. The template, its header and its hash are untouched, and the ground truth must keep that header exactly.
- **Safeguard (owner decision):** before any unsealing, the WS4b freeze record in `docs/PROGRESS.md` states:
  - the freeze commit;
  - the SHA-256 of the ground-truth file;
  - the SHA-256 of `fy0.csv`;
  - the frozen definition's identity and SHA-256 (`evals/pilot/s3/definition-v1.toml`, `1bfa3f77…0aac`);
  - confirmation that `check` was run on both files before the freeze.
- **Why the safeguard is needed:**
  - `score` checks that `fy0.csv` at the freeze commit is byte-identical to the working copy, but the freeze commit itself is pinned only by the ground-truth hash. The recorded `fy0.csv` hash closes that gap.
  - `check` cannot be enforced after the fact, and `adjudication.csv` corrects ground-truth rows only, not `fy0.csv`.
  - `collect.py unseal` checks only the ground truth. WS4b doesn't need it, because `score` decrypts in memory behind its own gate.
- **Tests:**
  - unit: `test_fy0_loads_one_year_per_company`, `test_fy0_errors`, `test_fym4_cells_use_fy0_minus_four`;
  - integration: `test_score_refuses_fy0_changed_after_the_freeze`, `test_score_refuses_fy0_that_was_not_in_the_freeze_commit`, `test_check_validates_before_the_freeze_without_any_sealed_data`.

### S-2. Vintage

- **The gap:** `vintage` is an A1b N_MISMATCH subtype without an operational test.
- **Reading** (`_mismatch_subtype`):
  - For a cell with the right label and period and a number outside tolerance, the subtypes are tried in the frozen order: scale, sign, sign_scale, vintage, unexplained.
  - `vintage` applies when the first three fail and FRA's value comes from a different accession than the ground truth's `filing_accession` (the D3-selected filing). With the same accession the subtype is `unexplained`.
  - The usual cause: under ADR-0006, FRA reports a value "as most recently reported".
  - For capex, sign and sign_scale are skipped, because magnitudes are compared. Wrong-period cells are `year_label` (P2) and never reach this test.
- **Why nothing frozen changes:** it sets a subtype label only. A different accession also fails SOURCE_CONFLICT condition 2, but that is the frozen condition, not this reading.
- **Limit:** it names where the value came from, not why the number differs.
- **Tests:** `test_a_value_from_another_filing_is_vintage`; `test_a1b_subtypes` (the same accession gives `unexplained`, and the order holds).

### S-3. X5: "present in the sealed snapshot"

- **The gap:**
  - X5 gives D_FILTER_GAP when the ground-truth concept "is in the list and present in the sealed snapshot", without saying for which period.
  - The frozen files define how close two period ends must be (R2, 7 days) but not how long an annual duration fact is.
  - The template records no period start.
- **Reading** (`_x5_absent_d`, `is_annual_duration`):
  - Not a US-GAAP candidate tag for the metric, including a company extension → D_CANDIDATE_GAP.
  - A candidate tag with a USD row that is present → D_FILTER_GAP.
  - Otherwise, or with no recorded concept → D_NA.
- **What "present" means (owner decision, 2026-11-24):** a row is present only when its period end is within 7 days of the ground-truth period end (R2), and, for a duration metric, it has a readable start and lasts **358–372 days counted inclusively from start to end**.
  - This is the annual-period range of D12-A1 B.2 (365 ± 7), in an explicit extension limited to this use. B.2 itself and its other uses are unchanged.
  - Instant facts are matched on the period end alone.
  - A quarter ending on the year-end therefore does not count, and FRA's filter is not blamed for dropping it.
  - The range covers calendar years (365 or 366 days) and 52- and 53-week years (364 and 371).
  - It is deliberately not FRA's runtime 350–380-day filter, which is what X5 is judging.
- **Why nothing frozen changes:** it decides only the D label of B2 cells, which are FALSE_MISSING whatever their D. No class, measure or definition-fit count changes: the definition-fit rate covers A1a, A1b and A2 only.
- **Tests:**
  - candidate list: `test_b2_candidate_gap_when_the_concept_is_not_a_candidate`, `test_b2_filter_gap_when_the_candidate_concept_is_in_the_snapshot`, `test_b2_d_na_when_the_candidate_concept_is_not_in_the_snapshot`;
  - duration rule: `test_x5_a_quarterly_only_fact_ending_on_the_year_end_is_not_present`, `test_x5_a_compatible_annual_fact_is_a_filter_gap`, `test_x5_the_seven_day_period_end_boundary_is_included`, `test_x5_the_eight_day_period_end_boundary_is_excluded`, `test_x5_the_annual_length_is_358_to_372_days_inclusive` (357, 358, 372 and 373 days), `test_x5_instant_facts_keep_the_period_end_rule_alone`;
  - integration: the `FILTER_GAP` cell, an instant fact found only in a 10-Q.

### S-4. Shell's US-GAAP check and company verdict

- **The gap:**
  - D5 does not define "annual" in "US-GAAP USD annual facts".
  - D5 names OK (everything holds), INCONCLUSIVE (a collection, HTTP, name or `ifrs-full` failure) and FAIL (any figure). It does not cover a failed US-GAAP check while FRA reports no figure.
- **Reading** (`negative_control`):
  - "Annual" means a USD row with `fp = "FY"` under any of FRA's candidate tags.
  - INCONCLUSIVE if the HTTP, name or `ifrs-full` check fails, or Shell was not collected. OK if every check passes and all 13 cells are OK. Otherwise FAIL; in the uncovered case the 13 cells stay OK.
- **Why nothing frozen changes:** Shell is outside the 144 headline cells. The per-cell rule and the inconclusive list are read from the TOML.
- **Tests:** `test_shell_ok_when_every_check_passes`, `test_shell_fail_when_fra_gives_a_figure`, `test_shell_fail_when_us_gaap_annual_usd_facts_exist_under_a_candidate_tag`, `test_shell_inconclusive_when_http_name_or_ifrs_checks_fail`, `test_shell_inconclusive_when_not_collected`; integration: verdict OK. A failure of `collected_by_cik` alone is not tested, because it cannot occur with the WS2 collector.

### S-5. Unit header

- **The gap:** D4 needs the multiplier *m*; G5 records the header verbatim.
- **Reading** (`unit_multiplier`):
  - "thousand", "million" or "billion" gives the multiplier; none of these gives 1 (write "none printed" when no header is printed).
  - A non-USD currency, two multipliers or an empty header is an input error.
- **Why nothing frozen changes:** it supplies *m* to the frozen `p = m × 10^(−d)`.
- **Tests:** `test_unit_headers`, `test_bad_unit_headers_are_input_errors`, `test_check_reports_the_cell_and_field_of_an_input_error`.

### S-6. Printed sign

- **The gap:** D4 says parentheses or a leading minus mean negative, and anything else is an anomaly for the owner.
- **Reading** (`parse_figure`):
  - Parentheses or a leading minus in the figure, or `printed_sign` of `()`, `-` or `minus`, means negative.
  - A contradictory or unknown sign is an input error, so the anomaly reaches the owner instead of being guessed.
- **Tests:** `test_printed_figures_parse_verbatim`, `test_unparseable_figures_and_signs_are_input_errors`.

### S-7. Presence `zero`

- **The gap:** G5 and G6 say a dash is never zero unless the owner records `zero`. They don't say what tolerance a zero gets.
- **Reading** (`parse_truth`):
  - The figure is a dash, blank or 0, and the ground truth is 0.
  - *m* and *d* come from the row if recorded; otherwise *m* = 1 and *d* = 0.
  - A printed 0 under presence `value` is an input error.
- **Why nothing frozen changes:** the frozen tolerance formula, with defaults only for blank inputs.
- **Tests:** `test_a_zero_ground_truth_missed_by_fra_has_subtype_zero`, `test_a_zero_ground_truth_matches_a_zero_fra_value`, `test_a_printed_zero_must_use_presence_zero`.

### S-8. D before the owner's judgment

- **The gap:** D4 requires a written reason for D_EQUIVALENT and defaults to D_MISFIT, but names no misfit subtype for a cell not yet judged.
- **Reading** (`_definition_fit`):
  - D_MISFIT/other, listed as pending: COINCIDENTAL_MATCH or DEFINITION_MISMATCH until judged.
  - A ground-truth fact with dimensions is always D_MISFIT/dimensional_context.
  - A judgment on a D_FIT or D_NA cell is refused.
- **Why nothing frozen changes:** it is D4's own default. A judgment moves a cell only as D4 allows, and judged cells are listed.
- **Tests:**
  - unit: `test_match_with_a_different_concept_is_coincidental_until_judged`, `test_an_owner_equivalence_judgment_makes_it_correct`, `test_a_dimensional_ground_truth_fact_is_always_a_dimensional_misfit`, `test_a_judgment_on_a_d_fit_cell_is_refused`, `test_judgment_errors`;
  - integration: with and without a judgment (strict accuracy 140/142 and 139/142).

### S-9. SOURCE_CONFLICT conditions 3, 7 and 8

- **Reading** (`_source_conflict`):
  - **Condition 3** holds when the ground truth records the iXBRL concept (G8). This is the owner's record of the click and cannot be checked by the scorer. For a D_FIT cell it is always true.
  - **Condition 7** matches the snapshot fact on FRA's concept, accession, period end and start. Not found → cannot be established; found with another value → false.
  - **Condition 8** compares that fact with the printed figure using the cell's tolerance. It cannot be false on a cell that reaches it: equality with FRA plus tolerance would have made the cell N_MATCH. It is evaluated for completeness.
- **Why nothing frozen changes:** the eight frozen conditions and their outcome rule. All true → SOURCE_CONFLICT; any false → WRONG_VALUE; otherwise WRONG_VALUE with `sc_unverifiable`.
- **Tests:**
  - unit: `test_source_conflict_when_every_condition_holds`, `test_a_different_accession_is_a_confirmed_wrong_value`, `test_a_snapshot_fact_that_differs_from_fra_is_a_confirmed_wrong_value`, `test_sc_unverifiable_when_the_fact_cannot_be_found_in_the_snapshot`, `test_wrong_period_is_year_label_even_when_the_number_matches`, `test_sc_unverifiable_stays_in_the_denominator_as_an_error`;
  - integration: the `SOURCE_CONFLICT` cell.

### S-10. B1

- **The gap:** K-4's "the period exists under another label".
- **Reading:** some FRA value under another label has a period end within R2's 7 days.
- **Why nothing frozen changes:** B1 and B2 are both FALSE_MISSING. The reading decides only whether D is D_NA (B1) or follows X5 (B2).
- **Tests:** `test_b1_the_period_exists_under_another_label`. The 7-day edge itself is tested for P1 in `test_seven_days_apart_is_still_the_right_period`.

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

- `tests/unit/test_s3_score_rules.py` (91 tests): every case and subtype; tolerance boundaries; X5's annual-duration rule; capex; P2 precedence; X5; all three SOURCE_CONFLICT outcomes; the measures and X1 bounds; input validation; Shell's verdicts.
- `tests/integration/test_s3_score.py` (10 tests): a synthetic run collected with the WS2 collector, a ground truth frozen in a temporary git repository, and `score` end to end. The expected classes and measures are checked exactly, along with every gate refusal.
