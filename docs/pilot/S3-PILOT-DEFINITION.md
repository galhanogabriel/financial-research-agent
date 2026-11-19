# S3 pilot definition (WS1)

*Milestone V, S3 financial-correctness pilot. Workstream WS1, Tier 2, authorised by the owner on 2026-11-18. Branch `milestone-v/s3-ws1-pilot-definition`, from `master` at `bc247b5`.*

This document defines what the pilot measures, on which cells, and by which rules, **before** any data is collected or any filing is read (D9). It is frozen together with the machine-readable definition [`evals/pilot/s3/definition-v1.toml`](../../evals/pilot/s3/definition-v1.toml) and the ground-truth template [`evals/pilot/s3/ground_truth_template.csv`](../../evals/pilot/s3/ground_truth_template.csv). The freeze is the commit SHA plus the SHA-256 of each file, recorded in `docs/PROGRESS.md` (C9; no tag). The offline test [`tests/unit/test_s3_pilot_definition.py`](../../tests/unit/test_s3_pilot_definition.py) pins both hashes and checks every count and mapping below.

**What this document does not authorise:** SEC browsing or requests, data collection (D7, D7a, D7b), D12 activation, WS2–WS5, any runtime change, push or merge. Hypotheses are risk factors to investigate, never predictions and never scoring rules (C6).

**Sources.** Decisions are cited by their ID in `docs/PROGRESS.md` (S3 planning decisions; the 2026-11-17 entry; K-0 to K-5). Appendix A repeats the approved rules verbatim from that file. The decisions taken for WS1 itself (B1, B2, P3–P7, R4) were approved by the owner on 2026-11-18 and are recorded in §8 and in the WS1 freeze entry of `docs/PROGRESS.md`. The hypothesis wording in §7 was approved by the owner at CP2 (2026-11-19) as risk-factor language, not scoring criteria.

## 1. Population (D1, D2, C3, C5, C8)

| Key | Company | CIK | Role / stratum | Scope | Headline | Manual ground truth | Hypothesis |
|---|---|---|---|---|---|---|---|
| `apple` | Apple | 320193 | positive control | in scope | no | yes | H-CTRL+ |
| `jpmorgan` | JPMorgan Chase | 19617 | bank | in scope | yes | yes | H-BANK |
| `progressive` | Progressive | 80661 | insurer | in scope | yes | yes | H-INS |
| `realty_income` | Realty Income | 726728 | REIT | in scope | yes | yes | H-REIT |
| `duke_energy` | Duke Energy | 1326160 | utility | in scope | yes | yes | H-UTIL |
| `target` | Target | 27419 | 52/53-week year ending in January | in scope | yes | yes | H-5253 |
| `chevron` | Chevron | 93410 | energy, NCI | in scope | yes | yes | H-NCI |
| `general_electric` | General Electric | 40545 | spin-offs and recasts | in scope | yes | yes | H-RECAST |
| `boeing` | Boeing | 12927 | negative equity | in scope | yes | yes | H-NEGEQ |
| `rivian` | Rivian | 1874178 | losses | in scope | yes | yes | H-LOSS |
| `small_cap_slot` | small cap, **not selected** | — (`0` in the TOML) | small cap | in scope | yes (planned) | yes, once filled | H-SMALL |
| `shell` | Shell plc | 1306965 | negative control (20-F, IFRS) | out of scope | no | **no** (C5) | H-CTRL− |

H-LTD applies in addition to the `long_term_debt` cell of each of the 11 in-scope companies (B1).

### Small-cap slot (D1, C3, D12-A1 B.2, P6, P7)
- **Screening order (C3):** Utah Medical Products (706698) → Escalade (33488) → Ultralife (875657) → Lakeland Industries (798081). Stop at the first candidate that meets all approved criteria. **No substitute** if none qualifies.
- **Criteria:** D1 criteria 1–6, with the approved D12-A1 item B.2 (annual periods and screening window) and E1. The rest of D12-A1's criterion wording is pending (K-7). Screening needs D7a and an activated D12; neither exists. This definition selects no company.
- **Filling the slot (P6):** a selection is committed in WS1b as a separate file that must follow the naming convention `evals/pilot/s3/definition-v1-*.toml` (for example `definition-v1-<suffix>.toml`) and must state `base_definition_sha256` = the exact SHA-256 of `definition-v1.toml`. The offline test discovers only files matching that pattern and rejects any of them that does not name that hash. A file with another name is outside the test's discovery rule and must not be treated as validated. `definition-v1.toml` itself is not edited to fill the slot.
- **Placeholder sentinel:** in the TOML the slot's `cik = 0` is a machine-readable placeholder sentinel only. It is not a real SEC CIK and does not denote a selected company; `[small_cap] selected = false`.
- **If no candidate qualifies (P7):** the 16 slot cells stay **unfilled placeholders**. They receive no N class, no D class (not even `N_NA` or `D_NA`), no summary class and no other result. They are outside the scored population and every denominator. The pilot then has **144** evaluable headline cells instead of the planned 160, and the write-up lists the 16 unfilled cells and the reason for their exclusion. The structure, counts and hash of v1 do not change to hide the missing company.

## 2. Cells (D2, P4, R4, R2)

| Count | Value | Composition |
|---|---|---|
| In-scope cells | **176** | 11 companies × (13 metrics at FY0 + revenue, net income, operating cash flow at FYm4) |
| of which small-cap slot cells | 16 | unfilled placeholders until WS1b (P7) |
| Planned headline cells | **160** | in-scope cells without Apple (16) |
| Evaluable headline cells if the slot stays unfilled | 144 | P7 |
| Shell out-of-scope cells | **13** | 13 metrics at FY0 |
| Company entries | 12 | |

Cell IDs are `company:metric:period`, for example `chevron:net_income:FYm4`. The full list is in the TOML (`[population] cells`); nothing outside it is a cell (D9: the cell list never comes from FRA's output). The 13 metrics are exactly `fra.data.provider.METRICS`. Indicators are not cells (C1, §6).

**Periods.**
- **FY0** is determined by `fy_focus`: the `dei:DocumentFiscalYearFocus` value of the filing that D3 actually selects for the period, the most recent annual 10-K or 10-K/A presenting it, filed on or before the as-of date (P4; TOML `fy0_filing = "d3_selected_filing_for_fy0"`). If D3 selects a 10-K/A, that filing's own cover fact and printed labels are used; the original 10-K's `dei:DocumentFiscalYearFocus` is never substituted. The selected filing and period are recorded as provenance.
- **R4 (fallback, owner-approved 2026-11-18; the filing-source clarification above, owner-approved 2026-11-19), applied to that same selected filing, in this order:**
  1. `dei:DocumentFiscalYearFocus` takes precedence.
  2. If it is absent: an explicitly printed fiscal-year number on the cover or in the face statements' column heading for that period (for example "Fiscal 2024").
  3. Only if neither prints a fiscal-year number: the calendar year of the printed period-end date.
  - The flag `fy_focus_missing` is applied whenever `dei:DocumentFiscalYearFocus` is absent, whichever fallback (2 or 3) supplies FY0.
  - **January year-ends:** under step 3 alone, FY0 can be one greater than the company's conventional fiscal-year label. For example, a period ending 1 February 2025 gives FY0 = 2025 under the date-only fallback, where the company may call it fiscal 2024. This is intentional under the approved rule: it is flagged (`fy_focus_missing`) and never silently adjusted.
- **FYm4** = FY0 − 4 (P4), for revenue, net income and operating cash flow only.
- **D3** decides the filing and the statement column for each cell. It does not replace the fiscal-year rules above.
- **Expected-period comparison:** `period_tolerance_days = 7`, inclusive, the pilot's own value, not imported from FRA (R2; P1: N_MATCH needs the right label, the right period within 7 days and the number within tolerance; P2: right label but wrong period is `year_label` straight away).
- **As-of date (C2):** the D7a collection run date, as a US Eastern calendar date, fixed by the separate D7 authorisation.

## 3. Ground truth (D3, D4, C10, K-2, K-3, X6)

The owner records one row per in-scope cell in a copy of the template, from the filing D3 selects, using the line-selection guide (G1–G8, J1–J11, the per-metric table, A-J1, A-J3, A-J7 and X6; Appendix A), before seeing any FRA value (D9). Shell needs no manual ground truth (C5).

**X6 is binding as qualified by the owner:** for revenue, the position and classification printed in the financial statement decide selection. The evaluator does not reinterpret the economic nature of a line. Investment gains presented within the revenue section and identified as revenue are operating revenue because of that printed presentation.

**Template header (B2, exactly; 23 columns):**

```
cell_id,company_key,cik,metric,period_key,period_end,filing_form,filing_accession,filing_date,statement,page,line_label,presence,printed_figure,printed_sign,decimals,unit_header,ixbrl_concept,ixbrl_dimensions,ixbrl_scale,ixbrl_sign,anomaly_flags,notes
```

- `presence` is one of `value`, `zero`, `not_applicable`, `not_presented`, `undeterminable` (G5, G6, G7; dashes and blanks are never 0).
- `printed_figure`, `printed_sign`, `decimals`, `unit_header` are copied verbatim (G5); `ixbrl_*` come from clicking the selected figure (G8).
- The template has no FRA value, hypothesis, candidate-concept or derived USD column. USD values, scale handling and tolerances are computed offline by the evaluator (D4).

## 4. Classification (D4, K-4, X5, P3)

Two independent dimensions per cell, then exactly one summary class.

**P3, the 12 valid (N, D) pairs:**

| N | D | Summary class |
|---|---|---|
| N_MATCH | D_FIT | CORRECT |
| N_MATCH | D_EQUIVALENT | CORRECT |
| N_MATCH | D_MISFIT | COINCIDENTAL_MATCH |
| N_MISMATCH | D_FIT | WRONG_VALUE, or SOURCE_CONFLICT if every source-conflict condition holds |
| N_MISMATCH | D_EQUIVALENT | WRONG_VALUE (cannot be SOURCE_CONFLICT: that needs D_FIT and the same concept) |
| N_MISMATCH | D_MISFIT | DEFINITION_MISMATCH |
| N_SPURIOUS | D_MISFIT | DEFINITION_MISMATCH |
| N_FALSE_ABSENT | D_CANDIDATE_GAP | FALSE_MISSING |
| N_FALSE_ABSENT | D_FILTER_GAP | FALSE_MISSING |
| N_FALSE_ABSENT | D_NA | FALSE_MISSING |
| N_CORRECT_ABSENT | D_NA | CORRECT_MISSING |
| N_NA | D_NA | AMBIGUOUS |

Any other pair is invalid. SOURCE_CONFLICT is a conditional summary class, not a pair; when its conditions cannot all be established the class is WRONG_VALUE with `sc_unverifiable`. Shell's cells use OUT_OF_SCOPE_OK, _FAIL or _INCONCLUSIVE (D5, C5). Unfilled slot cells get nothing (P7).

**C11 accuracy table (K-4) as encoded:** A1a → N_MATCH; A1b → N_MISMATCH (scale → sign → sign_scale → vintage → unexplained); A2 → N_MISMATCH/`year_label` (+ `numeric_coincidence`); B1 → N_FALSE_ABSENT with D_NA (X5); B2 → N_FALSE_ABSENT with D_CANDIDATE_GAP, D_FILTER_GAP or D_NA; no ground-truth value and FRA absent → N_CORRECT_ABSENT; no ground-truth value and FRA present → N_SPURIOUS (D_MISFIT); undeterminable → N_NA (AMBIGUOUS). Label events (`label_wrong_period`, `label_shift`) are at most one per cell, in a separate table, never added to class counts (X4).

## 5. Measures (M1/K-1, X1, P7)

- **Scorable** = in-scope, headline cells (Apple excluded), filled, minus AMBIGUOUS and SOURCE_CONFLICT.
- **Numeric accuracy** = (N_MATCH + N_CORRECT_ABSENT) ÷ scorable. **Strict accuracy** = (CORRECT + CORRECT_MISSING) ÷ scorable. COINCIDENTAL_MATCH counts as correct numerically and as an error strictly. A2 and B1 cells are errors on both measures.
- **Bounds (X1):** with C = correct cells for the measure, S = scorable, E = AMBIGUOUS + SOURCE_CONFLICT: point C ÷ S, lower C ÷ (S + E), upper (C + E) ÷ (S + E).
- Also reported: definition-fit rate over A1a, A1b, A2 cells (X5); the N × D matrix; per-stratum, per-metric and per-hypothesis tables; adjudicated and equivalence-judged counts; Apple and Shell separately; unfilled slot cells (P7). No accuracy threshold.
- **Recheck (C4, R6, X3):** every non-CORRECT cell (CORRECT_MISSING included), plus a blind re-read of n = min(N, max(10, ceil(0.20 × N))) CORRECT cells, Apple's included, drawn with `random.Random(20261116).sample(sorted(correct_ids), n)`. For example n(5) = 5, n(40) = 10, n(110) = 22. The test checks the floating-point form against integer arithmetic for every population size up to 189: they agree. Disagreements go to `adjudication.csv`; ground truth v1 is never edited.

## 6. Indicators (C1, P5)

A secondary, unscored table, recomputed offline from the ground-truth inputs with the definitions in `fra.analysis.formulas.FORMULAS` and compared at 4 significant figures (D4). Never part of the 176 cells or any measure.

| Indicator | FY0 | FYm4 |
|---|---|---|
| gross_margin, operating_margin, current_ratio, debt_to_equity, roe, roa, free_cash_flow | computable | not computable (inputs not in the FYm4 cells) |
| net_margin | computable | computable |
| revenue_growth_yoy, net_income_growth_yoy | not computable | not computable |

The two growth indicators need the prior fiscal year, which is not a pilot cell. "Computable" means the inputs exist as cells. The existing semantics of `fra.analysis.formulas.compute` apply unchanged (this pilot changes no formula): a zero denominator gives "not meaningful" for every formula; a negative denominator gives "not meaningful" only for formulas whose `FORMULAS` entry sets `positive_denominator`; otherwise the formula is computed as implemented. The denominator is the formula's last input, so for `free_cash_flow` a capex of zero also gives "not meaningful".

## 7. Hypotheses: risk-factor wording (owner-approved at CP2)

> **Status: wording approved by the owner at CP2 (2026-11-19) as risk-factor language, not scoring criteria.** The IDs and cell mappings are approved (C6, B1). The wording below was written from the recorded strata and approved rules only, without looking at any FRA output, filing or SEC page. It states what could make a cell hard to extract or to judge. It does not predict any outcome, does not affect ground-truth selection or scoring, and keeps the wording out of the TOML so that changing it cannot change the frozen hash.

| ID | Cells | Risk factor to investigate | Rules most involved |
|---|---|---|---|
| **H-CTRL+** | Apple, all 16 | Positive control. The question is whether the pilot procedure itself (recording, joining, classification) works on a filer whose statements follow the common commercial layout that FRA's live evaluations already exercised. Results here describe the procedure and are reported separately, never in headline figures. | D1, R6 |
| **H-CTRL−** | Shell, 13 out-of-scope cells | Negative control. A 20-F filer reporting under IFRS is outside FRA's US-GAAP USD scope. The risk is that a figure is produced for a company the tool should report as out of scope. | D5, C5 |
| **H-BANK** | JPMorgan, all 16 | A bank's statements are laid out around interest and noninterest revenue, an unclassified balance sheet and bank-specific cash lines. Concepts and labels built for commercial companies may not correspond, and several metrics may have no qualifying printed line. | J2, J11, G6 |
| **H-INS** | Progressive, all 16 | An insurer's revenue mixes premiums, investment income and investment gains, and its balance sheet is unclassified. The risks are in what counts as operating revenue under the printed presentation, and in finding a non-current debt total. | J1, X6, J9, J10 |
| **H-REIT** | Realty Income, all 16 | A REIT's spending is mostly on real estate held for lease, not on PP&E used in operations, and gross profit is not a usual line. Capex and gross profit cells may legitimately have no qualifying line, and real-estate lines may be mistaken for PP&E. | J6, G6 |
| **H-UTIL** | Duke Energy, all 16 | A utility holding company may file a combined 10-K with subsidiary registrants and present regulated-utility layouts (operating revenues, construction of its own plant). The risks are picking a subsidiary's figure and the capex boundary. | G1, J3, J6 |
| **H-5253** | Target, all 16 | A 52/53-week fiscal year ending in late January or early February. The fiscal-year label differs from the calendar year of the period end, and some years have 53 weeks. The risks are period matching and year labelling. | P4, R4, R2, P1, P2 |
| **H-NCI** | Chevron, all 16 | Noncontrolling interests and equity-method income. The risks are values including NCI where the parent's share is required, and revenue totals that add income from equity affiliates. | J1, J4, J8 |
| **H-RECAST** | General Electric, all 16 | Spin-offs and recasts change how earlier years are presented in later filings. The risks are the vintage of the FYm4 values, continuing versus total operations, and split operating cash flow. | D3, G2, J5, ADR-0006 |
| **H-NEGEQ** | Boeing, all 16 | Negative equity (a stockholders' deficit). The risks are sign handling for equity and the effect on indicators with a positive-denominator rule. | D4 (sign), J8, P5 |
| **H-LOSS** | Rivian, all 16 | Losses. Several income and cash-flow figures may be negative, so the risk is sign handling (parentheses, leading minus) across many cells. | D4 (sign), G5 |
| **H-SMALL** | small-cap slot, all 16 | A smaller filer may use less common concepts or company-specific extensions and fewer tagged facts, so the risk is concepts outside FRA's candidate list. Applies only once the slot is filled (P7). | X5, P7 |
| **H-LTD** | long_term_debt cell of all 11 in-scope companies | Long-term debt is presented in many ways (current maturities, leases, unclassified balance sheets, note totals). The risks are selecting a total that is not the non-current portion and concept mismatches. | J9, J10 |

## 8. WS1 decisions (owner-approved 2026-11-18)
- **B1** hypothesis-to-cell mapping (§1, §7 "Cells"). **B2** template header (§3). **P3** valid pairs (§4). **P4** FY0 from `fy_focus`, FYm4 = FY0 − 4, D3 decides the filing and column only (§2). **R4** the FY0 fallback and flag `fy_focus_missing` (§2). **P5** indicator computability (§6). **P6** `base_definition_sha256` for any small-cap definition (§1). **P7** unfilled slot placeholders and the 144-cell fallback (§1, §5).

## 9. Learning: what the owner should be able to explain
- Why the definition is frozen by hash **before** collection, and why a small-cap selection is a new file that names the v1 hash instead of an edit.
- Why the hypothesis wording lives in this document and not in the hashed TOML.
- Why N and D are separate, and why COINCIDENTAL_MATCH is right for one measure and wrong for the other.
- Why unfilled slot cells are excluded rather than classified as AMBIGUOUS or N_NA.

## Appendix A — approved rules, verbatim from `docs/PROGRESS.md` (at `bc247b5`)

The lines below are copied unchanged. If this appendix and `docs/PROGRESS.md` ever differ, `docs/PROGRESS.md` is authoritative.

### A.1 D1–D5 (lines 68–79)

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

### A.2 D9 (line 82)

- **D9 Blind protocol:** the cell list comes from the frozen pilot definition, not from FRA's output; the owner records the ground truth, including the Inline XBRL fact on each ground-truth line, before seeing FRA's values. Equivalence judgments (`D_EQUIVALENT`) are the one non-blind step and are flagged.

### A.3 J10 (lines 98–117)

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

### A.4 K-0 to K-5 (lines 137–215)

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
