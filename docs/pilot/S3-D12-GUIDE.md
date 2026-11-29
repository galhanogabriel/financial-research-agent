# S3 D12 collection guide

*Milestone V, S3 financial-correctness pilot, reduced scope: 9 companies, 144 cells. Prepared 2026-11-25, rewritten 2026-11-29.*

> **Status: preparation document.** It does not activate D12 and authorises no browsing, collection, freeze, unsealing or scoring.
>
> **Authority.** It adds no accounting or scoring rule. If it differs from `S3-PILOT-DEFINITION.md` (Appendix A), `definition-v1.toml`, `S3-SCORING.md` or the owner decisions in `docs/PROGRESS.md`, those win. IDs such as D3, G4, J10 or Q2 point there. *(Practice)* marks working advice that is not a rule.
>
> **Synthetic examples only.** "Example Co", its CIK, figures, concepts and filing are invented. The XBRL concept names are deliberately fake, so that they cannot hint at the concepts FRA uses.
>
> **Not verified.** The SEC page and button names, the web addresses in §4.1 and everything about the Inline XBRL viewer come from general knowledge. Nobody opened an SEC page to write this. If a page differs from the description and you are unsure, stop (§2).

| Read once | Use every time |
|---|---|
| §1 the job · §2 when to stop · §3 set-up · §7 columns · §8 traps | §4 filings · §5 FY0 · §6 cells · §9 company page · §10 checklists |

---

## 1. The job in plain language

You read nine companies' annual reports, find up to 16 numbers in each, and copy them exactly as printed into a text file, with where you found them. Later, in a separate step (WS4b), a program compares your numbers with FRA's. You must not see FRA's numbers first; that is the **blind protocol** (D9).

**Words used here**
- **10-K:** the annual report filed with the SEC. **10-K/A:** an amendment to one.
- **Face statement:** one of the main statements (income statement, balance sheet, cash flow statement). **Note:** the numbered explanations after them.
- **Inline XBRL fact:** a number in the filing that carries a hidden label. Clicking it in the SEC viewer shows the label.
- **FY0:** the latest fiscal year. **FYm4:** FY0 minus 4.
- **Duration:** covers a period (a year of revenue). **Instant:** a balance on one date (total assets).
- **Cell:** one company + one metric + one year. **Row:** one line of the file, for one cell.

**Order of work for each company:** filings (§4) → fiscal year (§5) → 13 FY0 cells → 3 FYm4 cells (§6) → check each row (§7.5) → company checklist (§10.1) → back up (§11).

**Time:** 11–14 hours in total (K-8 estimate). D12 ends 45 × 24 hours after its recorded activation timestamp; stop browsing at the recorded expiry.

### 1.1 What you may and may not do

| During D12 you may, by hand, in your own browser | Not allowed |
|---|---|
| open the nine companies' SEC annual filings and their Inline XBRL viewers | any other company (Apple, Shell and the small caps included) or unrelated filings |
| open their filing-index pages, only to inspect the relevant filing and locate the D3 evidence | general SEC browsing; web searches for a company's figures |
| open their filing-history lists, only to find the latest 10-K filed on or before 2026-11-25, any later 10-K/A filed on or before that date, and the older annual filing for FYm4 | scripts, tools or automation that browse, query, download or extract anything; AI features or browser assistants that read or summarise the page |
| write your drafts and tracker on your computer | downloading filings or anything else from the SEC into the repository |
| ask Claude about the approved rules and file format (§12) | asking Claude to browse, choose a line, or give a figure |

**Blind protocol, until the WS4b freeze:**
- no `fra ask` or `fra chat` for a pilot company, and no opening of FRA output for one;
- no opening, decrypting or unsealing of D7a evidence (`evals/pilot/s3/runs/`, or its backup);
- *(Practice)* don't open `src/fra/data/edgar/concepts.py`: it lists the concepts FRA looks for.

---

## 2. Stop and raise: never guess

**How to stop:**
1. Don't write the doubtful value. Leave that row's `presence` empty or, for a fiscal-year problem, leave that company out of `fy0.csv`. `check` then refuses the files, so the problem cannot be frozen by accident.
2. Add the cell or company to the "raised" list in your tracker: what you see, which rule is unclear.
3. Continue with another cell or, for a company-level stop, another company.
4. You decide it; Claude can quote the rule wording (§12). Record the decision before writing the value. Never use `undeterminable` just to get past a stop.

| Stop when | Stops |
|---|---|
| the Q4 search (§5) is unsupported, cannot include hidden facts, or is unclear, or shows more than one value | the **company** |
| you cannot tell which filing D3 selects, a transition report (10-KT) is involved, or a 10-K/A contains only some of the statements | the company, or the affected cells |
| a filing has no Inline XBRL facts to click | the affected cells |
| a unit header is abbreviated or unclear and the filing itself does not settle it (Q2) | the affected cells |
| a sign is neither parentheses nor a leading minus | the cell |
| an operating-income label is outside the closed list and the rules do not unambiguously determine its treatment (§6, card 3) | the cell |
| a dash, an empty cell or an ambiguous presentation, and the filing gives no clear evidence of what it means (§6.1, zero rule) | the cell |
| the printed figure and the clicked fact differ and you don't understand why | keep the printed figure, document it (Q3), and raise it |
| the clicked fact is for another year, another entity or a non-annual period | the cell (first check the line and column) |
| any rule seems to need adding, subtracting or converting | the cell. G4: no arithmetic |

**Stop everything** and tell Claude, without repeating any figure, if you see an FRA value for a pilot company, if D12 has expired, or if a draft was staged, committed or uploaded.

---

## 3. Before the first company

**Do nothing in this section until D12 is activated and its record is in `docs/PROGRESS.md`.**

### 3.1 Preparation checklist
- [ ] The activation timestamp and expiry are recorded; both are copied to your tracker.
- [ ] The ground-truth files exist, created as in §3.2, and pass the format check (§7.6).
- [ ] The tracker and backup folder exist (§11), outside the repository and outside OneDrive.
- [ ] Only the files you need are open in VS Code; AI completion (Copilot or similar) is off, so that it cannot suggest figures; the Source Control panel is not used.
- [ ] Browser assistants that can read pages (including Claude in Chrome) are off.
- [ ] You know the danger commands: never `git add .`, `git add -A`, `git clean` or `git stash -u` while drafts exist. `git clean` and `git stash -u` would remove untracked drafts.
- [ ] You have read §2, §7 and §8 once.

### 3.2 Create the two files
Paste this whole block into PowerShell. It stops if either file exists, so it can never overwrite your work. It writes UTF-8 without BOM and LF line endings, with the 144 cell names filled in and everything else empty. It contains no financial data and uses no network.

```powershell
& {
  $dir = 'D:\galha\Claude\Financial AI Agent\financial-research-agent\evals\pilot\s3\ground_truth'
  $gt = Join-Path $dir 'ground_truth.csv'; $fy = Join-Path $dir 'fy0.csv'
  if ((Test-Path -LiteralPath $gt) -or (Test-Path -LiteralPath $fy)) { 'STOP: a file already exists; nothing was written.'; return }
  $companies = @(@('boeing','12927'),@('rivian','1874178'),@('target','27419'),@('chevron','93410'),@('realty_income','726728'),@('duke_energy','1326160'),@('general_electric','40545'),@('progressive','80661'),@('jpmorgan','19617'))
  $fy0 = 'revenue','gross_profit','operating_income','net_income','operating_cash_flow','capex','total_assets','total_liabilities','stockholders_equity','current_assets','current_liabilities','long_term_debt','cash'
  $m4 = 'revenue','net_income','operating_cash_flow'
  $lines = New-Object System.Collections.Generic.List[string]
  $lines.Add('cell_id,company_key,cik,metric,period_key,period_end,filing_form,filing_accession,filing_date,statement,page,line_label,presence,printed_figure,printed_sign,decimals,unit_header,ixbrl_concept,ixbrl_dimensions,ixbrl_scale,ixbrl_sign,anomaly_flags,notes')
  $tail = ',' * 18
  foreach ($c in $companies) {
    foreach ($m in $fy0) { $lines.Add("$($c[0]):${m}:FY0,$($c[0]),$($c[1]),$m,FY0$tail") }
    foreach ($m in $m4) { $lines.Add("$($c[0]):${m}:FYm4,$($c[0]),$($c[1]),$m,FYm4$tail") }
  }
  $utf8 = New-Object System.Text.UTF8Encoding($false)
  [void][System.IO.Directory]::CreateDirectory($dir)
  [System.IO.File]::WriteAllText($gt, (($lines -join "`n") + "`n"), $utf8)
  [System.IO.File]::WriteAllText($fy, "company_key,fy0,fy0_source`n", $utf8)
  "Created: $($lines.Count - 1) rows"
}
```

Expected: `Created: 144 rows`. The files are untracked in git, and must stay so until the WS4b freeze.

**Edit only with VS Code.** The bottom bar must say `UTF-8` and `LF`. Never save these files from Excel: it changes `(1,234)` to `-1234`, changes dates, and can use `;` and CRLF.

---

## 4. Find the two filings (D3, P4, Q5)

> **D3:** "the figure in the most recent annual 10-K or 10-K/A presenting the period, filed on or before the as-of date; face statements first, then notes; 8-K recasts excluded."

The as-of date is **2026-11-25**. Compare it with the **Filing Date**. Ignore anything filed on 2026-11-26 or later.

### 4.1 The filing-history list
Type the company's address from §9 into the browser. The address form is:

`https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=<10-digit CIK>&type=10-K&dateb=&owner=include&count=40`

It should list that company's 10-K-type filings with a filing date each. Check that the company name and CIK are right. Use the list only to find the three kinds of filing in §1.1. If the address doesn't work, stop and ask rather than explore the site.

### 4.2 The filing-index page
On the filing's line, open its documents page. Copy from it:
- **Form type** → `filing_form` (`10-K` or `10-K/A`);
- **SEC Accession No.** (format `0000000000-00-000000`) → `filing_accession`;
- **Filing Date** → `filing_date` (`YYYY-MM-DD`). Do not confuse it with *Period of Report* or *Accepted*.

### 4.3 The filing and the Inline XBRL viewer
In the document table, open the main `10-K` (or `10-K/A`) document. A link marked **iXBRL** usually opens the viewer directly. Do **not** use the "Interactive Data" or "Financial Report" pages, the Excel files or any data download: they are not approved page categories.

In the viewer, tagged numbers can be clicked, and a panel shows the fact's details (concept, period, dimensions, scale, sign).

### 4.4 The FY0 filing
1. Find the **latest 10-K filed on or before 2026-11-25**.
2. Look for a **10-K/A** for the same year, filed later but on or before 2026-11-25. If there are several, start with the latest.
3. Open the 10-K/A and see whether it contains the financial statements for that year:
   - **yes** → the 10-K/A is the FY0 filing. Use its own cover facts and labels, never the original's (P4, R4);
   - **no** (for example only Part III) → it does not present the period; keep the 10-K and say so in `notes`;
   - **only some statements, or unsure** → stop.
4. A 10-KT is not a 10-K → stop.

### 4.5 The FYm4 filing
1. First complete §5. FYm4 = `fy0` − 4.
2. From the newest annual filing backwards (10-K and 10-K/A, filed on or before 2026-11-25), look at the **face** income statement and cash flow statement headings.
3. The first filing with a face column for FYm4 is the D3 filing. This also covers a later 10-K/A that repeats the statements. Confirm from the column headings, never by assumption.
4. D3 works per cell: revenue and net income from the income statement, operating cash flow from the cash flow statement. They are usually in one filing; if not, each row uses its own.
5. **Cross-check:** the column's period end should be four years before FY0's, up to about a week apart for a 52/53-week year. If not, stop.
6. **Q5:** a later filing showing FYm4 only in a note does **not** count. If you notice one, write it in `notes`. You need not search the notes for it.
7. **Recast (G2):** use the column that the D3 filing presents, even if labelled recast or "as adjusted". Never an 8-K, and never the older filing just because it was first.

---

## 5. Fiscal year and `fy0.csv` (R4, Q4, L3): do this before any cell

Apply to the FY0 filing only, in this order.

**Step 1 — the fact.** Search the viewer's facts for `DocumentFiscalYearFocus`. If found with one value, that year is FY0: write `<company_key>,<year>,dei`. Done.

**Step 2 — not found: the Q4 absence test.** *The viewer's ability to do this is not verified.*
1. Open the list of the viewer's facts, and its search and filters.
2. Find the setting that includes **hidden facts** and turn it on. If there is no such setting, or you can't tell → **stop the company**.
3. *(Practice)* Check that the search works by searching for a fact you can see on the cover, such as `DocumentType`. If that is not found either, the search is unreliable → **stop the company**.
4. Search for `DocumentFiscalYearFocus` with hidden facts included.
5. Write in the tracker: date, accession, exact search text, that hidden facts were included (and how you know), the result.
6. One clear result "none" = absence established. Anything else → **stop the company**.

| Result | Do |
|---|---|
| found, one value | `dei` |
| absence established | Step 3 |
| unsupported, hidden facts not included, unclear, several values | **no fallback; no `fy0.csv` row; stop and raise the company** |

**Step 3 — fallback, only after absence is established.**
1. A fiscal-year number printed on the cover or in the face column heading for the period (such as "Fiscal 2031") → `printed_fiscal_year`.
2. Only if none is printed: the calendar year of the printed period-end date → `period_end_year`. For a January year-end this can be one more than the company's own label. That is intended; do not adjust it.

**L3, whenever a fallback is used, do both:**
- record the actual source in `fy0.csv` (`fy0_source`);
- write `fy_focus_missing` in `anomaly_flags` on **all 16 rows** of that company, FYm4 rows and rows without a value included.

Synthetic `fy0.csv` (with fake companies):
```
company_key,fy0,fy0_source
example_co,2031,dei
example_two,2031,printed_fiscal_year
```
`fy0` is four digits. The real file has exactly nine rows. A wrong year silently shifts all 16 cells, and `check` cannot see it: read it twice.

---

## 6. The 16 cells

### 6.1 The same routine for every cell
1. Right filing, right statement, right **annual** column: for FY0 the latest fiscal year in the FY0 filing, for FYm4 the column found in §4.5. Never a quarterly column, a 10-Q, MD&A, segment table, non-GAAP table or "selected financial data" (G2, G3).
2. Only the registrant's own **consolidated** statements (G1).
3. Find the one printed line that the card below allows. **Face first.** A note only for a printed consolidated total that the face does not show (G3).
4. **No arithmetic** (G4). No qualifying single line → no value.
5. Choose `presence`:

| You see | `presence` |
|---|---|
| one qualifying line with a non-zero number | `value` |
| one qualifying line, and the filing gives **clear evidence** that the value is zero (zero rule below) | `zero` |
| the business model has no such concept (G6) | `not_applicable` |
| the concept exists, but no qualifying line is printed | `not_presented` |
| two or more plausible lines, different amounts, and the rules do not choose (G7) | `undeterminable` |

   Two plausible lines with the **same** amount: select it and record every label in `notes` (X2).
   **Zero rule (owner, 2026-11-29).** Record `zero` only when the filing provides clear evidence that the value is zero. Absence of a value, an empty cell or an ambiguous presentation is **not** evidence of zero. Raise uncertain cases. A printed `0` is clear. A dash alone is not. *(Practice)* If a dash's clicked fact explicitly shows 0, raise the first such case so that you can decide whether that is clear evidence; a fact shown as nil or blank is not.
6. `value` or `zero`: click **that** figure and copy its fact (G8). Never look for a "better" fact.
7. Compare your typed number with the fact's value (Q3). The viewer may show it in full (`12,345,600,000`) where the page prints `12,345.6` in millions: that is a difference of scale, not a discrepancy.
8. Write the row (§7.3) and check it (§7.5).

### 6.2 The metric cards

Cells 1–6 are durations, 7–13 instants. Cells 14–16 repeat cards 1, 4 and 5 in the FYm4 filing and column. "None" below means `not_presented` unless it says otherwise.

| # | `metric`, where | Select | Never use | If none / notes |
|---|---|---|---|---|
| 1 | `revenue` (FY0), income statement | The total of **operating revenues**. Lines inside the revenue section and labelled as revenue count, investment gains included, if the filing presents them so (X6). If a bigger total adds "other income" or equity-method income, take the operating-revenue total above it (J1). **Bank:** printed "Total net revenue" (J2). | segment sums; contract-revenue note figure when the face total is larger; a total that adds other or equity-method income; bank gross interest income | Only a total that includes other income is printed → none (A-J1). Bank with no such total → none. |
| 2 | `gross_profit` (FY0), income statement | a printed gross profit or gross margin line, **in currency** | revenue − cost; a percentage | `not_presented`, or `not_applicable` if the business has no such concept |
| 3 | `operating_income` (FY0), income statement | a line labelled "Operating income (loss)", "Income (loss) from operations", "Earnings (loss) from operations" or "Operating profit (loss)" (A-J3), even below other income: then flag `oi_position` (J3) | pre-tax income; computed EBIT; segment or adjusted figures | No line at all → none. **Owner rule (2026-11-29):** a presented operating-income label outside the closed list, where the existing rules do not unambiguously determine its treatment → leave the cell unresolved (`presence` empty) and **raise it**. Never invent a classification. |
| 4 | `net_income` (FY0), income statement | net income **attributable to the parent**, before preferred dividends; or "Net income" if the face shows no noncontrolling (NCI) split (J4) | including NCI; continuing operations only; "available/applicable to common"; comprehensive income | none |
| 5 | `operating_cash_flow` (FY0), cash flow statement | the **single consolidated total** (J5) | the continuing-operations subtotal | Only continuing and discontinued printed separately → none + flag `ocf_split` |
| 6 | `capex` (FY0), investing section | the PP&E purchase line for the company's own operations (J6). A generic "Capital expenditures" is fine; if a note says it includes software, ignore the note and flag `note_mentions_software` (A-J7). | total investing; acquisitions; real-estate purchases; development or improvement of property held for lease or sale; separate software or intangibles; amounts net of proceeds | Face label itself combines PP&E with software or intangibles, no PP&E-only amount printed on the face or as a consolidated note total → none, write `combined_ppe_software` in `notes` (J7). Two or more PP&E lines with no total → `undeterminable`. A separate development line not labelled PP&E, beside a PP&E line → `undeterminable` (J6). **REIT:** only a printed non-real-estate PP&E line; else none. |
| 7 | `total_assets` (FY0), balance sheet | "Total assets" | amounts in parentheses for variable interest entities (VIEs) | none |
| 8 | `total_liabilities` (FY0) | a printed "Total liabilities" | any sum or difference | none |
| 9 | `stockholders_equity` (FY0) | the **parent's** printed total, preferred stock included if it includes it (J8); or total equity if the face shows no NCI | total equity including NCI; temporary equity; total − NCI | NCI shown but no parent subtotal → none; describe the anomaly in `notes` (it has no flag name) |
| 10 | `current_assets` (FY0) | "Total current assets" | sums | Balance sheet not split into current and non-current ("unclassified") → none |
| 11 | `current_liabilities` (FY0) | "Total current liabilities" | sums | same |
| 12 | `long_term_debt` (FY0) | see §6.3 | leases (finance and operating); current maturities; total debt; short-term borrowings; sums | §6.3 |
| 13 | `cash` (FY0), balance sheet | a line labelled "Cash and cash equivalents" | restricted cash included; cash plus investments; "Cash and due from banks"; "Deposits with banks" | none; a bank's printed cash labels go in `notes` (J11) |
| 14–16 | `revenue`, `net_income`, `operating_cash_flow` (FYm4) | cards 1, 4, 5 | same | same |

### 6.3 Long-term debt, step by step (J9, J10)
Ignore every lease line. Never add components or maturity-table years.
1. Does the balance sheet separate current from non-current liabilities?
   - **Yes (classified):** look for an eligible face line in non-current liabilities: a printed subtotal of the non-current debt lines, or the only non-current debt line. Exactly one → select it, and do not consult the note. Two or more with different amounts and no rule choosing → `undeterminable`. None → step 2.
   - **No (unclassified):** do not select the face "Long-term debt" line. Step 2.
2. In the debt note, look for a single printed total, labelled or presented as **consolidated** debt that is non-current or due after one year, **excluding current maturities**.
   - exactly one → select it;
   - two or more, different amounts → `undeterminable`; same amount → select it, record every label;
   - none → `not_presented`, with the face label in `notes`.

---

## 7. The file, column by column

### 7.1 CSV rules
- 23 fields per row, separated by commas.
- Put `"…"` around any text. Inside it, double every quote: `"see ""Debt"" note"`. `""` is empty.
- No line breaks inside a field, and no comment lines.

### 7.2 Columns

"Parser" is what `score.py check` enforces. What it does not enforce still matters.

| # | Column | Write | Parser |
|---|---|---|---|
| 1–5 | `cell_id`, `company_key`, `cik`, `metric`, `period_key` | already filled by §3.2; do not change. The CIK has no leading zeros. | must be one of the 144, once, all agreeing |
| 6 | `period_end` | balance-sheet date, or last day of the fiscal year, `YYYY-MM-DD`. *(Practice)* If the page prints only a year, use the end date in the clicked fact and say so in `notes`. | required and valid for `value`/`zero` |
| 7 | `filing_form` | `10-K` or `10-K/A` | not checked |
| 8 | `filing_accession` | with dashes | required and format-checked for `value`/`zero`; a wrong but well-formed one is **not** detected |
| 9 | `filing_date` | `YYYY-MM-DD` | not checked |
| 10 | `statement` | printed statement or note title | not checked |
| 11 | `page` | printed page number; empty if none | not checked |
| 12 | `line_label` | printed label, verbatim; empty for rows without a value *(Practice)* | not checked |
| 13 | `presence` | one of the five values (§6.1), lower case | must be one of five; **empty is refused** |
| 14 | `printed_figure` | the number as printed, number only: keep commas, point, `$`, minus or parentheses; no footnote marker (Q3) | must parse as a number for `value`; empty, a dash or `0` for `zero` |
| 15 | `printed_sign` | `()` for parentheses, `-` for a leading minus, otherwise empty | must not contradict; see trap T4 |
| 16 | `decimals` | number of printed decimals: `12,345` → `0`, `12,345.6` → `1` | must match the figure for `value`, if filled |
| 17 | `unit_header` | the monetary unit clause: `in millions`; `none printed` if there is none (§8.1) | required for `value`; see traps T1–T3 |
| 18 | `ixbrl_concept` | the clicked fact's concept, `prefix:Name` | format only; may be empty, but then the cell cannot be CORRECT without a later judgment |
| 19 | `ixbrl_dimensions` | the fact's dimensions, as shown; **truly empty** if it has none | any text counts as "has dimensions" |
| 20 | `ixbrl_scale` | exactly as displayed; empty if none shown | not checked |
| 21 | `ixbrl_sign` | exactly as displayed; empty if none shown | not checked |
| 22 | `anomaly_flags` | only `oi_position`, `ocf_split`, `note_mentions_software`, `fy_focus_missing`; `;` between them, no spaces (Q7, L3) | not checked |
| 23 | `notes` | evidence, see §7.4 | not checked |

Never write the word `none` in columns 18–22 (Q6).

### 7.3 Fill-in patterns
Each prepared row ends with 18 commas. Replace **those 18 commas** with one of these, and put your text in place of the capitals.

With a figure (for a zero, write `zero` instead of `value`, and `0` or the dash, without `$`, as FIGURE):
```
,PERIOD_END,FORM,ACCESSION,FILING_DATE,"STATEMENT",PAGE,"LINE LABEL",value,"FIGURE",SIGN,DECIMALS,"UNIT HEADER",CONCEPT,"DIMENSIONS",SCALE,ISIGN,FLAGS,"NOTES"
```
Without a value (shown for `not_presented`; write `not_applicable` or `undeterminable` where that applies):
```
,PERIOD_END,FORM,ACCESSION,FILING_DATE,"STATEMENT",PAGE,,not_presented,,,,,,,,,FLAGS,"NOTES"
```
If something is empty, leave nothing between the commas, or `""` where quotes are shown.

**L4, rows without a value:** fill `filing_form`, `filing_accession`, `filing_date`, `statement` and `period_end` whenever the information is available, **and** put the evidence and the relevant source labels in `notes`. Never invent missing information.

### 7.4 What goes in `notes`
| Situation | Write |
|---|---|
| shares or per-share scale in the header (Q1) | the complete original header |
| abbreviated unit (Q2) | the original header, and where the filing makes its meaning unambiguous |
| footnote marker, or printed and tagged values differ (Q3) | the marker; both values and that the printed one was kept |
| rows without a value (Q8, L4) | form, accession, filing date, statement; the labels you saw; why none qualifies (J9–J11, G6, G7) |
| `zero` | the evidence |
| 10-K/A not used; FYm4 seen only in a later note (Q5) | which filing, and why it does not count |
| capex label combining software (J7) | `combined_ppe_software` |

### 7.5 See one row as a list (read-only)
Save, then change the cell name in the last line. Every value must be beside its own column.
```powershell
Import-Csv -LiteralPath 'D:\galha\Claude\Financial AI Agent\financial-research-agent\evals\pilot\s3\ground_truth\ground_truth.csv' -Encoding UTF8 |
  Where-Object { $_.cell_id -eq 'boeing:revenue:FY0' } | Format-List
```

### 7.6 Check UTF-8 and LF (read-only)
```powershell
foreach ($name in 'ground_truth.csv','fy0.csv') {
  $b = [System.IO.File]::ReadAllBytes("D:\galha\Claude\Financial AI Agent\financial-research-agent\evals\pilot\s3\ground_truth\$name")
  $cr = 0; foreach ($x in $b) { if ($x -eq 13) { $cr++ } }
  $bom = $b.Length -ge 3 -and $b[0] -eq 0xEF -and $b[1] -eq 0xBB -and $b[2] -eq 0xBF
  $ok = $true; try { [void](New-Object System.Text.UTF8Encoding($false,$true)).GetString($b) } catch { $ok = $false }
  "$name  bytes=$($b.Length)  CR=$cr  BOM=$bom  UTF8=$ok"
}
```
Expected for both: `CR=0  BOM=False  UTF8=True`. If CR is not 0: in VS Code click `CRLF` in the bottom bar, choose `LF`, save, check again. If UTF8 is False, or BOM is True: click the encoding, **Save with Encoding**, `UTF-8`. Never change `.gitattributes` or git settings. (Why it matters: the WS4b gate compares bytes; PROGRESS, "S3 ground-truth file format".)

### 7.7 `check`
From the repository folder:
```powershell
Set-Location -LiteralPath 'D:\galha\Claude\Financial AI Agent\financial-research-agent'
uv run --offline python evals/pilot/s3/score.py check --ground-truth evals/pilot/s3/ground_truth/ground_truth.csv --fy0 evals/pilot/s3/ground_truth/fy0.csv
```
It reads no sealed data and uses no network.
- It reports **one problem at a time**, in file order, and checks `ground_truth.csv` before `fy0.csv`.
- On an unfinished file, `input error: ground truth <cell>: presence must be one of …` names the **first unfinished or raised row**. That is normal. Rows above it are well-formed; rows below it have **not** been checked, except for their number of columns. If a raised row blocks the view, ask Claude for a structural check of the finished rows (§12.1).
- `error: UnicodeDecodeError` means the file is not UTF-8: §7.6.
- `expected 23 columns` gives the line number of a comma or quote mistake.
- Finished: `check: OK, 144 ground-truth rows (…); fy0 complete`.
- **OK means well-formed, not correct.** It cannot see any trap marked "silent" in §8. In particular, it does **not** reject every unit header it cannot understand: an unrecognised word or abbreviation becomes a multiplier of 1.

### 7.8 Synthetic rows
```
example_co:revenue:FY0,example_co,9999999,revenue,FY0,2031-12-31,10-K,0009999999-32-000001,2032-02-20,"Consolidated Statements of Operations",52,"Total net sales",value,"12,345.6",,1,"in millions",example:ConceptA,"",6,,,"Complete header: (in millions, except per share data) (Q1). Footnote marker (a) beside the figure (Q3)"
example_co:net_income:FY0,example_co,9999999,net_income,FY0,2031-12-31,10-K,0009999999-32-000001,2032-02-20,"Consolidated Statements of Operations",52,"Net loss attributable to Example Co",value,"(987)",(),0,"in thousands",example:ConceptB,"",3,,,""
example_two:operating_income:FY0,example_two,9999998,operating_income,FY0,2031-12-31,10-K,0009999998-32-000001,2032-02-20,"Consolidated Statements of Operations",52,"Operating income",value,"2,222",,0,"in millions",example:ConceptC,"",6,,oi_position;fy_focus_missing,"Printed below other income (J3). Example Two used an FY0 fallback, so fy_focus_missing is on all 16 of its rows (L3)"
example_co:capex:FY0,example_co,9999999,capex,FY0,2031-12-31,10-K,0009999999-32-000001,2032-02-20,"Consolidated Statements of Cash Flows",55,"Purchases of property and equipment",value,"(4,321)",(),0,"in millions",example:ConceptD,"",6,,,""
example_co:total_assets:FY0,example_co,9999999,total_assets,FY0,2031-12-31,10-K,0009999999-32-000001,2032-02-20,"Consolidated Balance Sheets",50,"Total assets",value,"5,432",,0,"($000) [thousands]",example:ConceptE,"",3,,,"Original header: ($000). [thousands] added under Q2: page 48 of the filing states that amounts are in thousands of dollars"
example_co:gross_profit:FY0,example_co,9999999,gross_profit,FY0,2031-12-31,10-K,0009999999-32-000001,2032-02-20,"Consolidated Statements of Operations",52,"Gross profit",zero,"0",,0,"in millions",example:ConceptF,"",6,,,"The filing prints 0 on this line (clear evidence for zero)"
example_co:total_liabilities:FY0,example_co,9999999,total_liabilities,FY0,2031-12-31,10-K,0009999999-32-000001,2032-02-20,"Consolidated Balance Sheets",50,"Total liabilities",value,"3,333",,0,"in millions",example:ConceptG,"example:EntityAxis = example:PartMember",6,,,"The clicked fact shows a dimension; recorded as shown"
example_co:long_term_debt:FY0,example_co,9999999,long_term_debt,FY0,2031-12-31,10-K,0009999999-32-000001,2032-02-20,"Consolidated Balance Sheets",50,,not_presented,,,,,,,,,,"10-K, 0009999999-32-000001, filed 2032-02-20. Unclassified balance sheet; face label ""Debt""; debt note prints only ""Total debt"" incl. current maturities (J9, J10)"
example_two:capex:FY0,example_two,9999998,capex,FY0,2031-12-31,10-K,0009999998-32-000001,2032-02-20,"Consolidated Statements of Cash Flows",55,,undeterminable,,,,,,,,,fy_focus_missing,"10-K, 0009999998-32-000001, filed 2032-02-20. Two lines: ""Purchases of property and equipment"" and ""Plant development"", the latter not labelled PP&E (J6)"
example_co:operating_cash_flow:FYm4,example_co,9999999,operating_cash_flow,FYm4,2027-12-31,10-K,0009999999-30-000001,2030-02-20,"Consolidated Statements of Cash Flows",55,"Net cash used in operating activities",value,"-250",-,0,"in millions",example:ConceptH,"",6,,,""
```

---

## 8. Safeguards and traps

### 8.1 Units (Q1, Q2)
1. Find the printed header of **that** statement.
2. Write only the clause for money: `in millions`, `in dollars`. If the header also gives another scale for shares or per-share amounts, copy the whole header to `notes`.
3. Compare it with the three words **thousand, million, billion**. If none appears:
   - no header → `none printed`;
   - header says plain dollars → that clause (`in dollars`);
   - **abbreviation** (`$000`, `000s`, `MM`, `M`, `bn`) → only if the **filing itself** makes it unambiguous, append the word: `($000) [thousands]`, with the explanation in `notes`. Otherwise **stop**.
4. Check the spelling. A misspelt word is read as multiplier 1.
5. Read the figure aloud with its unit. Is it plausible next to the rest of that statement?

### 8.2 Traps

| Trap | Example | What the parser does | Your safeguard |
|---|---|---|---|
| **T1** abbreviation | `($000)`, `MM` | **silent**: ×1 | §8.1 step 3 |
| **T2** share scale left in | `in dollars, except shares in thousands` | **silent**: ×1,000 | money clause only |
| **T3** misspelt or unusual word | `[milions]`, `in hundreds` | **silent**: ×1 | §8.1 steps 3–4; stop for unusual |
| **T4** sign column on a positive figure | `987` with `-` | **silent**: −987 | sign column repeats what is printed, nothing else |
| **T5** Brazilian number format | `1.234`; `1,5` | **silent**: 1.234; 15 | copy US format: comma = thousands, point = decimals |
| **T6** pasted superscript | `1,2341`; `1,234 1` | **silent**: 12341 | type by hand; compare with the fact |
| **T7** text meaning "no dimensions" | `none`, `n/a` | **silent**: counts as a dimension | leave empty |
| **T8** wrong `fy0`, accession, date, line or column | — | **silent** if well-formed | §7.5, then read back against the filing |
| **T9** footnote marker, non-breaking space, trailing minus; `$` on a zero | `12(a)`, `987-`, `$0` | refused | number only; an odd sign → stop |
| **T10** two multipliers, or another currency | `in thousands, shares in millions` | refused | money clause only; another currency → stop |
| **T11** negative shown without sign column | `(987)` and empty | accepted as −987 | still write `()` |
| **T12** dash or blank as 0 | `—`, empty | accepted if you write `zero`: **silent** | zero rule, §6.1 |

### 8.3 Other safeguards
- **Dimensions:** record what the fact on the selected line shows, even though that is scored as `dimensional_context`. Never hunt for another fact. If the dimension names a subsidiary or other legal entity, first check that you are on the parent's statement.
- **Scale and sign of the fact:** copy as displayed. They are not used for scoring; the multiplier comes only from `unit_header`.
- **Capex:** keep the printed parentheses; magnitudes are compared later.
- **Printed figure and fact differ:** keep the printed figure, document both. Do not decide whether it is a "source conflict": that is a scoring class with its own conditions, decided in WS4b.
- **Period:** a duration fact should cover the fiscal year and an instant fact the year-end date. The 358–372-day and 7-day rules are applied by the scorer, not by you.

---

## 9. The nine companies

Same workflow for each: §4 → §5 → cells 1–13 → cells 14–16 → §10.1. The notes are approved *risk factors* (hypotheses), not predictions: they say which rule to re-read. Work in the order listed *(Practice)*: the file is in the same order, so `check` names the next unfinished row.

| Company (`company_key`) | List address: replace `<CIK>` in §4.1 by | Re-read first | Watch for |
|---|---|---|---|
| **1 Boeing** (`boeing`) | `0000012927` | J8, D4 sign rule | negative equity: printed sign |
| **2 Rivian** (`rivian`) | `0001874178` | G5, D4 sign rule | losses: parentheses or minus on many lines |
| **3 Target** (`target`) | `0000027419` | P4, R4, R2, §4.5 step 5 | 52/53-week year ending in January or February: the year label and the calendar year differ |
| **4 Chevron** (`chevron`) | `0000093410` | J1, J4, J8 | NCI; equity-method income beside revenue |
| **5 Realty Income** (`realty_income`) | `0000726728` | J6, G6 | REIT: real-estate spending is not PP&E; gross profit |
| **6 Duke Energy** (`duke_energy`) | `0001326160` | G1, J3, J6 | combined 10-K: use Duke Energy Corporation's own consolidated statements, not a subsidiary registrant's; own-plant spending |
| **7 General Electric** (`general_electric`) | `0000040545` | D3, G2, J5 | recasts; continuing and total operations; split cash flow; FYm4 filing |
| **8 Progressive** (`progressive`) | `0000080661` | J1, X6, J9, J10 | insurer: what is printed inside revenue; unclassified balance sheet |
| **9 JPMorgan** (`jpmorgan`) | `0000019617` | J2, J9, J10, J11, G6 | bank: total net revenue; cash lines; unclassified balance sheet |

All nine: §6.3 for long-term debt. If the registrant name on the page is not the company you expect, stop.

---

## 10. Checklists

### 10.1 Per company (copy to the tracker, nine times)
**Filings and year**
- [ ] Right company and CIK. FY0 filing: latest 10-K filed on or before 2026-11-25; later 10-K/A checked; accession and Filing Date copied from the index page.
- [ ] `fy0.csv` row written from `dei`; **or** absence established under Q4, evidence in the tracker, fallback source written; **or** company raised and no row written.
- [ ] If a fallback was used: `fy_focus_missing` on all 16 rows (L3).
- [ ] FYm4 = `fy0` − 4; filing found by face columns, newest first; 10-K/As included; period end cross-checked.

**Rows**
- [ ] 16 rows complete, or raised with `presence` empty.
- [ ] Every row viewed as a list (§7.5); FYm4 rows carry the FYm4 filing.
- [ ] Every figure typed by hand, in US format, compared with its fact (Q3).
- [ ] Every unit header through §8.1.
- [ ] Every `value` row, and every `zero` row with a tagged figure, has `ixbrl_concept`; dimensions empty or as shown.
- [ ] Rows without a value: L4 columns and notes filled, nothing invented.
- [ ] No arithmetic, quarterly, segment, MD&A or non-GAAP figure.
- [ ] Flags only from the four names.

**Close**
- [ ] `check` names a row of a later company (or a raised row, with Claude's structural check of the rest); format check passes (§7.6).
- [ ] Tracker updated; backup made (§11).

### 10.2 All nine companies
- [ ] Nothing raised is still open.
- [ ] 144 rows; nine `fy0.csv` rows; `check` prints OK.
- [ ] Format check passes for both files.
- [ ] For every `fy0_source` other than `dei`: Q4 evidence in the tracker and the flag on 16 rows.
- [ ] Silent traps T1–T8 and T12 reviewed by reading all `unit_header`, `printed_figure`, `printed_sign` and `ixbrl_dimensions` values, and every `zero` row, once more.
- [ ] Both files untracked; nothing staged: `git status --short` shows `?? evals/pilot/s3/ground_truth/`.
- [ ] Final backup made. No FRA value or sealed evidence seen.
- [ ] Browsing stopped. Ask for WS4b (§12.3).

---

## 11. Pause, resume, back up

All of this is outside the repository and outside OneDrive. Nothing needs a commit.

**First time** (stops nothing, overwrites nothing):
```powershell
New-Item -ItemType Directory -Force 'C:\Users\galha\FRA-S3-d12-notes' | Out-Null
$t = 'C:\Users\galha\FRA-S3-d12-notes\progress.md'; if (-not (Test-Path -LiteralPath $t)) { New-Item -ItemType File $t | Out-Null }; $t
```
**Tracker content** (no financial figures):
```
Activated:                 Expires:
Company | FY0 filing | 10-K/A checked | FY0 done | FYm4 filing | rows done /16 | checklist | backup | minutes
Last cell finished:        Next cell:
RAISED (cell or company | date | what I see | rule unclear | decision)
Q4 SEARCHES (company | date | accession | search text | hidden facts included? how known | result)
QUESTIONS TO CLAUDE (date | question | answer)
```
**Backup after every session** (a new folder each time; confirms the copies are identical):
```powershell
& {
  $src = 'D:\galha\Claude\Financial AI Agent\financial-research-agent\evals\pilot\s3\ground_truth'
  $dst = 'C:\Users\galha\FRA-S3-d12-notes\backup-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
  New-Item -ItemType Directory $dst | Out-Null
  foreach ($n in 'ground_truth.csv','fy0.csv') {
    Copy-Item -LiteralPath (Join-Path $src $n) -Destination $dst
    $same = (Get-FileHash (Join-Path $src $n)).Hash -eq (Get-FileHash (Join-Path $dst $n)).Hash
    "$n identical=$same"
  }
}
```
**To pause:** finish the row, save, run §7.6, back up, write "Next cell". **To resume:** check that D12 has not expired, run §7.6 and §7.7; the first unfinished row is named.

**If a file is damaged:** stop, copy the damaged file aside, and ask Claude before restoring a backup.

---

## 12. What Claude may do, and what must wait

### 12.1 During D12, on request, offline
- Quote the approved rule for a situation you describe **without figures**, and say where the rules leave it open. Claude should not choose the line or the concept: it has seen FRA's concept mapping, so its opinion is not blind (LEARNING_NOTES §29). Log each question in the tracker.
- Run `check` and the format check; count rows, `presence` values and missing cells; list the distinct `unit_header` texts with the multiplier the parser gives each. It reports cell names and messages, not figures.
- Check the structure of finished rows below a raised row, printing cell names and messages only.
- Convert line endings only, if you ask, with byte counts before and after; `git status`; date arithmetic; frozen-hash checks; offline tests.

### 12.2 Not during D12
Claude does not browse or make SEC requests, supply or judge figures, run FRA for a pilot company, open FRA output, open, decrypt or unseal D7a evidence, use the key, or commit, push or publish drafts. You need none of these for D12.

### 12.3 Only under a separate WS4b (Tier 3) authorisation
Committing the two files as the freeze, with the S-1 record (freeze commit; SHA-256 of both files; definition identity and SHA-256; `check` confirmation) · unsealing · `score` · `judgments.csv` · recheck and `adjudication.csv` · results. The external offline backup must be done before WS4b; it is **not** needed for D12. WS5 and D11 come later. D12 activation authorises none of this.

---

## 13. Owner decisions and limitations

| ID | Decision (short form; verbatim in `docs/PROGRESS.md`) | Where |
|---|---|---|
| Q1 | money clause in `unit_header`; complete header in `notes` when shares or per-share scale differs | §8.1 |
| Q2 | abbreviation annotated only when the filing makes it unambiguous; otherwise stop | §8.1 |
| Q3 | number only, typed, compared; printed figure kept | §6.1, §7.2 |
| Q4 | absence only by the hidden-fact search; otherwise stop the company | §5 |
| Q5 | note-only FYm4 does not select a filing | §4.5 |
| Q6 | scale and sign as displayed; empty, never `none` | §7.2 |
| Q7 | defined flags only; semicolons, no spaces | §7.2 |
| Q8, L4 | rows without a value: provenance columns when available, and `notes`; nothing invented | §7.3 |
| OI | operating-income label outside the closed list and not unambiguously determined: unresolved, raised | §6 card 3 |
| ZR | `zero` only with clear evidence in the filing; otherwise raised | §6.1 |
| PS | this guide's local, offline PowerShell blocks and `check` are authorised for D12; nothing that reaches the web, extracts figures automatically or touches D7a evidence | §3, §7, §11 |
| L3 | fallback: `fy0_source` **and** `fy_focus_missing` on all 16 rows | §5 |

**Limitations**
- **N1, operating-income label (A-J3).** "Any other label → G7", but G7 speaks of two or more plausible lines, so the outcome for a single off-list line is not stated. Owner rule: unresolved and raised; its outcome is decided case by case.
- **N2, viewer.** Hidden-fact search, display and labels are unverified; Q4 may stop companies.
- **N3, raised items block the freeze.** `check` and `score` need all 144 rows and nine `fy0` rows. A raised item needs your decision before WS4b.
- **N4, silent traps.** `score.py` does not detect T1–T8 or T12, reads neither `anomaly_flags` nor the fact's scale or sign, and does not report `fy0_source`. The safeguards are procedural.
- **N5, `zero`.** Clear evidence is required (owner rule). What counts beyond a printed 0 is decided case by case: raise.
- **N6, one anomaly has no flag name** (card 9): `notes` only.
