"""S3 WS4a: offline scoring of the reduced financial-correctness pilot.

Reads the frozen `definition-v1.toml` (by name and SHA-256), the owner's ground truth and
the sealed collection run, and applies the frozen scoring rules unchanged: the N and D
dimensions, the P3 pairs (read from the TOML), SOURCE_CONFLICT with `sc_unverifiable`, X5,
the M1 measures with the X1 bounds, and Shell's negative control (D5, C5).

Reduced scope (PROGRESS, "S3 scope reduction", 2026-11-23): the 144 headline cells of the
9 companies plus Shell's 13 cells. Apple has no ground truth; the 16 small-cap slot cells
stay unscored placeholders (P7). Not computed: the C4 20% re-read sample, the C1 indicator
table and the label-event tables.

Inputs:
- the ground-truth CSV: a copy of the frozen template (same 23-column header), one row for
  each of the 144 headline cells and no other row;
- `fy0.csv`: one row per company, `company_key,fy0,fy0_source`. The template has no column
  for FY0 (P4, R4), so it is recorded here, frozen in the same freeze commit;
- optional `judgments.csv` (post-join, non-blind: D_EQUIVALENT with a written reason, or a
  D_MISFIT subtype) and `adjudication.csv` (X3: a replacement ground-truth row with its
  reason and evidence; ground truth v1 is never edited).

Commands:
- `check` validates the ground truth and `fy0.csv` only; it reads no sealed data, so the owner
  can run it before the freeze.
- `score` refuses unless the freeze gate passes (decision E, plus `fy0.csv` unchanged since the
  freeze commit), verifies the run with the key, decrypts in memory and writes `results.json`
  and `results.md` to a new folder. Raw responses are never written in plaintext.

Operational readings that the frozen files leave open are fixed here and listed in
`docs/pilot/S3-SCORING.md`.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import collect  # noqa: E402  (the sibling collection module: definition, manifest, gate)
import seal  # noqa: E402

from fra.data.edgar.concepts import US_GAAP_CANDIDATES  # noqa: E402
from fra.data.provider import METRICS  # noqa: E402

PROJECT_ROOT = collect.PROJECT_ROOT
RESULTS_SCHEMA = "fra-s3-pilot-results"
RESULTS_VERSION = 1
SLOT_KEY = collect.SLOT_KEY
SHELL_KEY = "shell"
SHELL_ENTITY_NAME = "Shell plc"

FY0_HEADER = ["company_key", "fy0", "fy0_source"]
FY0_SOURCES = {"dei", "printed_fiscal_year", "period_end_year"}  # R4 steps 1, 2 and 3
JUDGMENT_HEADER = ["cell_id", "d", "misfit_subtype", "reason"]
ADJUDICATION_EXTRA = ["reason", "evidence"]
# X5 (S-3): an annual duration fact is 358-372 days long, counted inclusively from start to end:
# the annual-period range of D12-A1 B.2 (365 +/- 7), extended to this one use by the owner on
# 2026-11-24. Not FRA's runtime 350-380-day filter, which X5 is judging.
ANNUAL_DURATION_DAYS = (358, 372)

_ACCESSION_RE = re.compile(r"\d{10}-\d{2}-\d{6}")
_CONCEPT_RE = re.compile(r"[A-Za-z][A-Za-z0-9_.-]*:[A-Za-z_][A-Za-z0-9_.-]*")
_NUMBER_RE = re.compile(r"\d+(\.\d+)?")
_MULTIPLIER_WORDS = {"thousand": Decimal(10) ** 3, "million": Decimal(10) ** 6, "billion": Decimal(10) ** 9}
_FOREIGN_CURRENCY = ("€", "£", "¥", "eur", "euro", "gbp", "pound", "yen", "chf")
_NEGATIVE_SIGNS = {"(", ")", "()", "( )", "parentheses", "-", "−", "minus", "negative"}
_POSITIVE_SIGNS = {"+", "none", "positive"}
_DASHES = {"", "-", "—", "–", "−"}


class InputError(Exception):
    """An input file breaks the expected format. The message names the cell and the field."""


# --------------------------------------------------------------------------------------
# The frozen definition
# --------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Cell:
    id: str
    company: str
    metric: str
    period: str  # "FY0" or "FYm4"


@dataclass(frozen=True)
class Plan:
    """What the frozen definition says, reduced to what scoring needs."""

    definition: dict[str, Any]
    headline: list[Cell]   # the 144 cells scored
    shell: list[Cell]      # Shell's 13 out-of-scope cells
    ciks: dict[str, int]
    pairs: dict[tuple[str, str], dict[str, Any]]
    tolerance_days: int
    fym4_offset: int


def load_plan(path: str | Path = collect.DEFINITION_PATH) -> Plan:
    definition = collect.load_definition(path)  # refuses any file but the frozen v1, by hash
    ciks = {c["key"]: int(c["cik"]) for c in definition["company"]}
    excluded = set(definition["measures"]["excluded_companies"])
    cells = [Cell(c["id"], c["company"], c["metric"], c["period"]) for c in definition["population"]["cells"]]
    scope = {c["id"]: (c["scope"], c["headline"]) for c in definition["population"]["cells"]}
    headline = [c for c in cells if scope[c.id] == ("in_scope", True) and c.company != SLOT_KEY and c.company not in excluded]
    shell = [c for c in cells if c.company == definition["negative_control"]["company"]]
    expected = definition["expected_counts"]
    if len(headline) != expected["headline_cells_if_slot_unfilled"] or len(shell) != expected["out_of_scope_cells"]:
        raise collect.Refused("the definition's cell population does not give 144 headline and 13 Shell cells")
    pairs = {(p["n"], p["d"]): p for p in definition["classes"]["nd_pairs"]}
    if len(pairs) != expected["valid_nd_pairs"]:
        raise collect.Refused("the definition does not list exactly the 12 valid (N, D) pairs")
    periods = definition["periods"]
    return Plan(definition, headline, shell, ciks, pairs, int(periods["period_tolerance_days"]),
                int(periods["fym4_offset_years"]))


# --------------------------------------------------------------------------------------
# Ground truth: parsing and validation (D4 tolerance inputs, G5, G8)
# --------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Truth:
    """One validated ground-truth row. `usd` and `half_p` are set for `value` and `zero`."""

    cell: Cell
    row: dict[str, str]
    presence: str
    usd: Decimal | None
    half_p: Decimal | None
    period_end: date | None
    accession: str
    concept: str
    dimensions: str
    adjudicated: bool = False


def _read_csv(path: str | Path, header: list[str], label: str) -> list[dict[str, str]]:
    text = Path(path).read_bytes().decode("utf-8-sig")
    reader = csv.reader(io.StringIO(text, newline=""))
    rows = list(reader)
    if not rows or rows[0] != header:
        raise InputError(f"{label}: the header must be exactly: {','.join(header)}")
    out = []
    for number, values in enumerate(rows[1:], start=2):
        if not any(v.strip() for v in values):
            continue
        if len(values) != len(header):
            raise InputError(f"{label}, line {number}: expected {len(header)} columns, found {len(values)}")
        out.append(dict(zip(header, values, strict=True)))
    return out


def unit_multiplier(header: str, where: str) -> Decimal:
    text = header.strip().lower()
    if not text:
        raise InputError(f"{where}: unit_header is empty (record it verbatim, or 'none printed')")
    if any(marker in text for marker in _FOREIGN_CURRENCY):
        raise InputError(f"{where}: unit_header names a currency other than USD")
    found = {word for word in _MULTIPLIER_WORDS if re.search(rf"\b{word}s?\b", text)}
    if len(found) > 1:
        raise InputError(f"{where}: unit_header names more than one multiplier")
    return _MULTIPLIER_WORDS[found.pop()] if found else Decimal(1)


def parse_figure(figure: str, sign: str, where: str) -> tuple[Decimal, int]:
    """A printed figure, verbatim, to a signed number and its printed decimal places."""
    text = figure.strip().replace(",", "").replace(" ", "").replace("US$", "").replace("$", "")
    negative = False
    if text.startswith("(") and text.endswith(")"):
        negative, text = True, text[1:-1]
    elif text[:1] in {"-", "−", "–"}:
        negative, text = True, text[1:]
    if not _NUMBER_RE.fullmatch(text):
        raise InputError(f"{where}: printed_figure is not a number as printed")
    token = sign.strip().lower()
    if token in _NEGATIVE_SIGNS:
        negative = True
    elif token in _POSITIVE_SIGNS and negative:
        raise InputError(f"{where}: printed_sign contradicts the sign printed in printed_figure")
    elif token and token not in _POSITIVE_SIGNS:
        raise InputError(f"{where}: printed_sign is not a recognised sign (anomaly for the owner)")
    decimals = len(text.split(".")[1]) if "." in text else 0
    value = Decimal(text)
    return (-value if negative else value), decimals


def _parse_date(text: str, where: str, name: str) -> date:
    try:
        return date.fromisoformat(text.strip())
    except ValueError:
        raise InputError(f"{where}: {name} must be a YYYY-MM-DD date") from None


def parse_truth(cell: Cell, row: dict[str, str], plan: Plan, *, adjudicated: bool = False) -> Truth:
    where = f"ground truth {cell.id}"
    company, metric, period = row["cell_id"].split(":") if row["cell_id"].count(":") == 2 else ("", "", "")
    if (row["company_key"], row["metric"], row["period_key"]) != (cell.company, cell.metric, cell.period) or (
        (company, metric, period) != (cell.company, cell.metric, cell.period)
    ):
        raise InputError(f"{where}: company_key, metric and period_key must match the cell id")
    if row["cik"].strip() != str(plan.ciks[cell.company]):
        raise InputError(f"{where}: cik does not match the definition")
    presence = row["presence"].strip()
    if presence not in plan.definition["classes"]["presence"]:
        raise InputError(f"{where}: presence must be one of {', '.join(plan.definition['classes']['presence'])}")
    concept = row["ixbrl_concept"].strip()
    if concept and not _CONCEPT_RE.fullmatch(concept):
        raise InputError(f"{where}: ixbrl_concept must look like prefix:Name")
    usd = half_p = period_end = None
    accession = row["filing_accession"].strip()
    if presence in ("value", "zero"):
        if not _ACCESSION_RE.fullmatch(accession):
            raise InputError(f"{where}: filing_accession must look like 0000000000-00-000000")
        period_end = _parse_date(row["period_end"], where, "period_end")
        if presence == "value":
            number, decimals = parse_figure(row["printed_figure"], row["printed_sign"], where)
            multiplier = unit_multiplier(row["unit_header"], where)
            if row["decimals"].strip() and row["decimals"].strip() != str(decimals):
                raise InputError(f"{where}: decimals does not match the decimal places in printed_figure")
            if number == 0:
                raise InputError(f"{where}: a printed zero is recorded with presence 'zero'")
        else:
            if row["printed_figure"].strip() not in _DASHES | {"0"}:
                raise InputError(f"{where}: presence 'zero' needs a dash, a blank or 0 as printed_figure")
            number = Decimal(0)
            decimals = int(row["decimals"]) if row["decimals"].strip().isdigit() else 0
            multiplier = unit_multiplier(row["unit_header"], where) if row["unit_header"].strip() else Decimal(1)
        usd = number * multiplier
        half_p = multiplier * Decimal(10) ** -decimals / 2
    return Truth(cell, row, presence, usd, half_p, period_end, accession, concept,
                 row["ixbrl_dimensions"].strip(), adjudicated)


def load_ground_truth(path: str | Path, plan: Plan) -> dict[str, Truth]:
    header = plan.definition["ground_truth_template"]["header"]
    rows = _read_csv(path, header, "ground truth")
    by_id: dict[str, dict[str, str]] = {}
    for row in rows:
        if row["cell_id"] in by_id:
            raise InputError(f"ground truth: {row['cell_id']} appears more than once")
        by_id[row["cell_id"]] = row
    wanted = {c.id: c for c in plan.headline}
    extra = sorted(set(by_id) - set(wanted))
    missing = sorted(set(wanted) - set(by_id))
    if extra:
        raise InputError(f"ground truth: rows outside the 144 headline cells: {', '.join(extra[:5])}")
    if missing:
        raise InputError(f"ground truth: {len(missing)} headline cells have no row, e.g. {', '.join(missing[:5])}")
    return {cell_id: parse_truth(wanted[cell_id], row, plan) for cell_id, row in by_id.items()}


def load_fy0(path: str | Path, plan: Plan) -> dict[str, int]:
    rows = _read_csv(path, FY0_HEADER, "fy0")
    companies = sorted({c.company for c in plan.headline})
    out: dict[str, int] = {}
    for row in rows:
        key = row["company_key"].strip()
        if key not in companies or key in out:
            raise InputError(f"fy0: unexpected or repeated company_key {key!r}")
        if not re.fullmatch(r"\d{4}", row["fy0"].strip()):
            raise InputError(f"fy0: {key}: fy0 must be a four-digit year")
        if row["fy0_source"].strip() not in FY0_SOURCES:
            raise InputError(f"fy0: {key}: fy0_source must be one of {', '.join(sorted(FY0_SOURCES))}")
        out[key] = int(row["fy0"])
    if sorted(out) != companies:
        raise InputError(f"fy0: one row is needed for each of {', '.join(companies)}")
    return out


@dataclass(frozen=True)
class Judgment:
    d: str
    misfit_subtype: str
    reason: str


def load_judgments(path: str | Path | None, plan: Plan) -> dict[str, Judgment]:
    if path is None:
        return {}
    ids = {c.id for c in plan.headline}
    subtypes = set(plan.definition["classes"]["d_misfit_subtypes"])
    out: dict[str, Judgment] = {}
    for row in _read_csv(path, JUDGMENT_HEADER, "judgments"):
        cell_id, d, subtype, reason = (row[h].strip() for h in JUDGMENT_HEADER)
        if cell_id not in ids or cell_id in out:
            raise InputError(f"judgments: unknown or repeated cell {cell_id!r}")
        if d == "D_EQUIVALENT":
            if not reason or subtype:
                raise InputError(f"judgments: {cell_id}: D_EQUIVALENT needs a written reason and no misfit subtype")
        elif d == "D_MISFIT":
            if subtype not in subtypes:
                raise InputError(f"judgments: {cell_id}: misfit_subtype must be one of {', '.join(sorted(subtypes))}")
        else:
            raise InputError(f"judgments: {cell_id}: d must be D_EQUIVALENT or D_MISFIT")
        out[cell_id] = Judgment(d, subtype, reason)
    return out


def load_adjudication(path: str | Path | None, plan: Plan) -> dict[str, tuple[Truth, str, str]]:
    if path is None:
        return {}
    header = plan.definition["ground_truth_template"]["header"] + ADJUDICATION_EXTRA
    cells = {c.id: c for c in plan.headline}
    out: dict[str, tuple[Truth, str, str]] = {}
    for row in _read_csv(path, header, "adjudication"):
        cell_id = row["cell_id"]
        if cell_id not in cells or cell_id in out:
            raise InputError(f"adjudication: unknown or repeated cell {cell_id!r}")
        if not row["reason"].strip() or not row["evidence"].strip():
            raise InputError(f"adjudication: {cell_id}: reason and evidence are required (X3)")
        truth = parse_truth(cells[cell_id], {h: row[h] for h in header[:-2]}, plan, adjudicated=True)
        out[cell_id] = (truth, row["reason"].strip(), row["evidence"].strip())
    return out


# --------------------------------------------------------------------------------------
# Classification (D4, K-4/C11, P1, P2, P3, X5, SOURCE_CONFLICT)
# --------------------------------------------------------------------------------------

def _dec(value: Any) -> Decimal:
    try:
        return Decimal(repr(float(value)))
    except (InvalidOperation, TypeError, ValueError):
        raise InputError("a numeric value in the extraction or snapshot is not a number") from None


def _within(a: date, b: date, days: int) -> bool:
    return abs(a - b) <= timedelta(days=days)  # inclusive (R2)


def _usd_rows(snapshot: dict[str, Any], concept: str) -> list[dict[str, Any]]:
    taxonomy, _, name = concept.partition(":")
    rows = snapshot.get("facts", {}).get(taxonomy, {}).get(name, {}).get("units", {}).get("USD", [])
    return rows if isinstance(rows, list) else []


@dataclass
class CellResult:
    cell: Cell
    case: str
    n: str
    n_subtype: str
    d: str
    d_subtype: str
    summary: str
    flags: list[str] = field(default_factory=list)
    fra: dict[str, Any] | None = None
    source_conflict_conditions: dict[str, bool | None] | None = None
    judgment_pending: bool = False
    judgment_reason: str = ""
    adjudicated: bool = False


def _magnitudes(truth: Truth, fra_value: Decimal) -> tuple[Decimal, Decimal]:
    """Capex is compared as a positive magnitude (D4); everything else with its printed sign."""
    assert truth.usd is not None
    if truth.cell.metric == "capex":
        return abs(fra_value), abs(truth.usd)
    return fra_value, truth.usd


def _mismatch_subtype(truth: Truth, fra_value: Decimal, fra_accession: str, plan: Plan) -> str:
    """A1b order: scale -> sign -> sign_scale -> vintage -> unexplained (first that fits)."""
    assert truth.half_p is not None
    fra, gt = _magnitudes(truth, fra_value)
    exponents = plan.definition["tolerance"]["scale_exponents"]
    capex = truth.cell.metric == "capex"
    if any(abs(fra / Decimal(10) ** k - gt) <= truth.half_p for k in exponents):
        return "scale"
    if not capex and abs(-fra - gt) <= truth.half_p:
        return "sign"
    if not capex and any(abs(-fra / Decimal(10) ** k - gt) <= truth.half_p for k in exponents):
        return "sign_scale"
    if fra_accession != truth.accession:
        return "vintage"  # FRA's value comes from a different filing than the D3-selected one
    return "unexplained"


def _definition_fit(truth: Truth, fra_concept: str, judgment: Judgment | None) -> tuple[str, str, bool, str]:
    """D for a cell where FRA has a value: (d, subtype, judgment pending, reason)."""
    if truth.dimensions:
        if judgment is not None and (judgment.d != "D_MISFIT" or judgment.misfit_subtype != "dimensional_context"):
            raise InputError(f"judgments: {truth.cell.id}: the ground-truth fact has dimensions, so D is D_MISFIT/dimensional_context")
        return "D_MISFIT", "dimensional_context", False, ""
    if truth.concept and fra_concept == truth.concept:
        if judgment is not None:
            raise InputError(f"judgments: {truth.cell.id}: FRA's concept is the ground-truth concept (D_FIT); no judgment applies")
        return "D_FIT", "", False, ""
    if judgment is None:
        return "D_MISFIT", "other", True, ""
    return judgment.d, judgment.misfit_subtype, False, judgment.reason


def _source_conflict(truth: Truth, fra: dict[str, Any], snapshot: dict[str, Any], period_ok: bool) -> dict[str, bool | None]:
    """The eight SOURCE_CONFLICT conditions: True, False, or None (cannot be established)."""
    conditions: dict[str, bool | None] = {
        "n_mismatch_with_d_fit": True,
        "same_filing_accession": fra["accession"] == truth.accession,
        "ixbrl_fact_read_on_the_ground_truth_line": True if truth.concept else None,
        "same_concept": fra["concept"] == truth.concept,
        "same_period_and_no_dimensions": period_ok and not truth.dimensions,
        "usd": fra["currency"] == "USD",
        "fra_value_equals_that_fact_in_the_snapshot": None,
        "fact_value_after_scale_and_sign_differs_from_displayed_figure": None,
    }
    same_fact = [
        r for r in _usd_rows(snapshot, fra["concept"])
        if r.get("accn") == fra["accession"] and r.get("end") == fra["period_end"]
        and (fra["period_start"] is None or r.get("start") == fra["period_start"])
    ]
    if same_fact:
        fra_value = _dec(fra["value"])
        equal = [r for r in same_fact if _dec(r.get("val")) == fra_value]
        conditions["fra_value_equals_that_fact_in_the_snapshot"] = bool(equal)
        if equal:
            fact, gt = _magnitudes(truth, _dec(equal[0]["val"]))
            assert truth.half_p is not None
            conditions["fact_value_after_scale_and_sign_differs_from_displayed_figure"] = abs(fact - gt) > truth.half_p
    return conditions


def _x5_absent_d(truth: Truth, snapshot: dict[str, Any], plan: Plan) -> str:
    """X5 for B2: D_CANDIDATE_GAP, D_FILTER_GAP or D_NA.

    "Present in the snapshot" (S-3): a USD row of the ground-truth concept whose period end is
    within 7 days of the ground-truth period end and, for a duration metric, whose length is
    annual (`ANNUAL_DURATION_DAYS`). Instant facts are matched on the period end alone.
    """
    if not truth.concept:
        return "D_NA"
    taxonomy, _, name = truth.concept.partition(":")
    if taxonomy != "us-gaap" or name not in US_GAAP_CANDIDATES[truth.cell.metric]:
        return "D_CANDIDATE_GAP"
    assert truth.period_end is not None
    duration = METRICS[truth.cell.metric].kind == "duration"
    for row in _usd_rows(snapshot, truth.concept):
        try:
            end = date.fromisoformat(str(row.get("end")))
            start = date.fromisoformat(str(row["start"])) if duration else None
        except (KeyError, ValueError):
            continue  # a duration row without a readable start cannot be an annual fact
        if not _within(end, truth.period_end, plan.tolerance_days):
            continue  # R2: the period end must match within 7 days
        if start is not None and not is_annual_duration(start, end):
            continue  # e.g. a quarter ending on the year-end: correctly not annual
        return "D_FILTER_GAP"
    return "D_NA"


def is_annual_duration(start: date, end: date) -> bool:
    low, high = ANNUAL_DURATION_DAYS
    return low <= (end - start).days + 1 <= high  # inclusive count: a calendar year is 365 days


def classify(truth: Truth, label: int, series: dict[str, Any], snapshot: dict[str, Any], plan: Plan,
             judgment: Judgment | None) -> CellResult:
    cell = truth.cell
    values = series.get("values", []) if series.get("status") == "ok" else []
    under_label = [v for v in values if v["fiscal_year"] == label]
    if len(under_label) > 1:
        raise InputError(f"extraction: {cell.id}: more than one FRA value under fiscal year {label}")
    fra = under_label[0] if under_label else None
    fra_view = None
    if fra is not None:
        fra_view = {k: fra[k] for k in ("fiscal_year", "period_start", "period_end", "value", "currency", "concept")}
        fra_view["accession"] = fra["source"]["accession"]

    def result(case, n, d, summary, **kw):
        return CellResult(cell, case, n, kw.pop("n_subtype", ""), d, kw.pop("d_subtype", ""), summary,
                          fra=fra_view, adjudicated=truth.adjudicated, **kw)

    if truth.presence == "undeterminable":
        if judgment is not None:
            raise InputError(f"judgments: {cell.id}: an undeterminable cell is D_NA; no judgment applies")
        return result("UNDETERMINABLE", "N_NA", "D_NA", "AMBIGUOUS")
    if truth.presence in ("not_applicable", "not_presented"):
        if fra is None:
            if judgment is not None:
                raise InputError(f"judgments: {cell.id}: FRA has no value and none is expected (D_NA); no judgment applies")
            return result("NGT_ABSENT", "N_CORRECT_ABSENT", "D_NA", "CORRECT_MISSING")
        subtype = judgment.misfit_subtype if judgment and judgment.d == "D_MISFIT" else "other"
        if judgment is not None and judgment.d != "D_MISFIT":
            raise InputError(f"judgments: {cell.id}: an N_SPURIOUS cell is always D_MISFIT")
        return result("NGT_PRESENT", "N_SPURIOUS", "D_MISFIT", "DEFINITION_MISMATCH", d_subtype=subtype,
                      judgment_pending=judgment is None)

    assert truth.period_end is not None and truth.half_p is not None
    if fra is None:
        if judgment is not None:
            raise InputError(f"judgments: {cell.id}: FRA has no value under the label; D follows X5, not a judgment")
        zero = "zero" if truth.presence == "zero" else ""
        elsewhere = any(_within(date.fromisoformat(v["period_end"]), truth.period_end, plan.tolerance_days) for v in values)
        if elsewhere:
            return result("B1", "N_FALSE_ABSENT", "D_NA", "FALSE_MISSING", n_subtype=zero)
        return result("B2", "N_FALSE_ABSENT", _x5_absent_d(truth, snapshot, plan), "FALSE_MISSING", n_subtype=zero)

    fra_value = _dec(fra["value"])
    period_ok = _within(date.fromisoformat(fra["period_end"]), truth.period_end, plan.tolerance_days)
    fra_m, gt_m = _magnitudes(truth, fra_value)
    in_tolerance = abs(fra_m - gt_m) <= truth.half_p
    d, d_subtype, pending, reason = _definition_fit(truth, fra["concept"], judgment)
    flags: list[str] = []
    if not period_ok:  # P2: right label, wrong period -> year_label straight away
        case, n, n_subtype = "A2", "N_MISMATCH", "year_label"
        if in_tolerance:
            flags.append("numeric_coincidence")
    elif in_tolerance:
        case, n, n_subtype = "A1a", "N_MATCH", ""
    else:
        case, n = "A1b", "N_MISMATCH"
        n_subtype = _mismatch_subtype(truth, fra_value, fra["source"]["accession"], plan)

    pair = plan.pairs.get((n, d))
    if pair is None:
        raise InputError(f"{cell.id}: ({n}, {d}) is not one of the 12 valid pairs")
    summary = pair["summary"]
    conditions = None
    if pair.get("conditional_summary") == "SOURCE_CONFLICT":
        conditions = _source_conflict(truth, fra_view, snapshot, period_ok)
        if all(v is True for v in conditions.values()):
            summary = "SOURCE_CONFLICT"
        elif not any(v is False for v in conditions.values()):
            flags.append(plan.definition["classes"]["source_conflict_unverifiable"]["flag"])
    return result(case, n, d, summary, n_subtype=n_subtype, d_subtype=d_subtype, flags=flags,
                  source_conflict_conditions=conditions, judgment_pending=pending, judgment_reason=reason)


# --------------------------------------------------------------------------------------
# Shell negative control (D5, C5)
# --------------------------------------------------------------------------------------

def negative_control(plan: Plan, record: dict[str, Any] | None, raw: bytes | None,
                     extraction: dict[str, Any] | None) -> dict[str, Any]:
    cells = plan.shell
    if record is None or raw is None or extraction is None:  # a collection failure
        return {"verdict": "OUT_OF_SCOPE_INCONCLUSIVE", "checks": {}, "cells": {c.id: "OUT_OF_SCOPE_INCONCLUSIVE" for c in cells}}
    snapshot = json.loads(raw)
    cik = plan.ciks[SHELL_KEY]
    candidate_tags = {f"us-gaap:{t}" for tags in US_GAAP_CANDIDATES.values() for t in tags}
    annual_us_gaap = [t for t in sorted(candidate_tags) if any(r.get("fp") == "FY" for r in _usd_rows(snapshot, t))]
    metrics = extraction.get("metrics", {})
    checks = {
        "collected_by_cik": record.get("cik") == cik and str(record.get("url", "")).endswith(f"CIK{cik:010d}.json"),
        "http_200_with_response_sha256": record.get("http_status") == 200
        and record.get("raw_body_sha256") == seal.sha256_hex(raw),
        "entity_name_is_shell_plc": record.get("entity_name") == SHELL_ENTITY_NAME
        and snapshot.get("entityName") == SHELL_ENTITY_NAME,
        "non_empty_ifrs_full_section": bool(snapshot.get("facts", {}).get("ifrs-full")),
        "no_us_gaap_usd_annual_facts_under_any_candidate_tag": not annual_us_gaap,
        "all_13_metrics_not_reported": len(metrics) == len(cells)
        and all(m.get("status") == "not_reported" and not m.get("values") for m in metrics.values()),
    }
    inconclusive = any(not checks[name] for name in plan.definition["negative_control"]["inconclusive_checks"])
    per_cell = {}
    for c in cells:
        m = metrics.get(c.metric, {})
        reported = m.get("status") != "not_reported" or bool(m.get("values"))
        per_cell[c.id] = "OUT_OF_SCOPE_INCONCLUSIVE" if inconclusive else ("OUT_OF_SCOPE_FAIL" if reported else "OUT_OF_SCOPE_OK")
    if inconclusive:
        verdict = "OUT_OF_SCOPE_INCONCLUSIVE"
    elif all(checks.values()) and all(v == "OUT_OF_SCOPE_OK" for v in per_cell.values()):
        verdict = "OUT_OF_SCOPE_OK"
    else:
        verdict = "OUT_OF_SCOPE_FAIL"
    return {"verdict": verdict, "checks": checks, "cells": per_cell}


# --------------------------------------------------------------------------------------
# Measures (M1/K-1, X1, X5 definition-fit rate)
# --------------------------------------------------------------------------------------

def _ratio(numerator: int, denominator: int) -> dict[str, Any]:
    if denominator == 0:
        return {"fraction": f"{numerator}/0", "value": None}
    return {"fraction": f"{numerator}/{denominator}", "value": round(float(Fraction(numerator, denominator)), 4)}


def measures(results: list[CellResult], plan: Plan) -> dict[str, Any]:
    m = plan.definition["measures"]
    excluded = set(m["excluded_summary"])
    scorable = [r for r in results if r.summary not in excluded]
    s, e = len(scorable), len(results) - len(scorable)
    out: dict[str, Any] = {"cells": len(results), "scorable": s, "excluded": e,
                           "excluded_by_class": dict(Counter(r.summary for r in results if r.summary in excluded))}
    for name, correct in (("numeric", lambda r: r.n in m["numeric_correct_n"]),
                          ("strict", lambda r: r.summary in m["strict_correct_summary"])):
        c = sum(1 for r in scorable if correct(r))
        out[name] = {"correct": c, "point": _ratio(c, s), "lower": _ratio(c, s + e), "upper": _ratio(c + e, s + e)}
    fit_cases = [r for r in results if r.case in m["definition_fit_cases"]]
    fit = sum(1 for r in fit_cases if r.d in m["definition_fit_numerator"])
    out["definition_fit_rate"] = _ratio(fit, len(fit_cases))
    return out


def _group_table(results: list[CellResult], key, plan: Plan) -> dict[str, Any]:
    groups: dict[str, list[CellResult]] = defaultdict(list)
    for r in results:
        groups[key(r)].append(r)
    return {name: {"classes": dict(sorted(Counter(r.summary for r in rs).items())), **measures(rs, plan)}
            for name, rs in sorted(groups.items())}


# --------------------------------------------------------------------------------------
# Whole scoring (pure: no file or network access)
# --------------------------------------------------------------------------------------

def score(plan: Plan, truths: dict[str, Truth], fy0: dict[str, int], extraction: dict[str, Any],
          snapshots: dict[str, dict[str, Any]], *, judgments: dict[str, Judgment] | None = None,
          adjudication: dict[str, tuple[Truth, str, str]] | None = None,
          shell: dict[str, Any] | None = None) -> dict[str, Any]:
    judgments = judgments or {}
    adjudication = adjudication or {}
    results: list[CellResult] = []
    for cell in plan.headline:
        truth = adjudication[cell.id][0] if cell.id in adjudication else truths[cell.id]
        label = fy0[cell.company] + (plan.fym4_offset if cell.period == "FYm4" else 0)
        if cell.company not in extraction or cell.company not in snapshots:
            raise InputError(f"the run has no extraction or snapshot for {cell.company}")
        series = extraction[cell.company]["metrics"].get(cell.metric)
        if series is None:
            raise InputError(f"extraction: {cell.company} has no series for {cell.metric}")
        results.append(classify(truth, label, series, snapshots[cell.company], plan, judgments.get(cell.id)))

    matrix = Counter(f"{r.n} × {r.d}" for r in results)
    wrong = [r for r in results if r.summary == "WRONG_VALUE"]
    return {
        "schema": RESULTS_SCHEMA,
        "schema_version": RESULTS_VERSION,
        "scope": {
            "headline_cells": len(plan.headline),
            "companies": sorted({c.company for c in plan.headline}),
            "not_scored": {"apple": "no ground truth recorded (scope reduction)", SLOT_KEY: "16 unfilled placeholders (P7)"},
            "not_computed": ["C4 20% re-read sample", "C1 indicator table", "label-event tables"],
        },
        "measures": measures(results, plan),
        "classes": dict(sorted(Counter(r.summary for r in results).items())),
        "nd_matrix": dict(sorted(matrix.items())),
        "wrong_value": {
            "confirmed": sum(1 for r in wrong if "sc_unverifiable" not in r.flags),
            "sc_unverifiable": sorted(r.cell.id for r in wrong if "sc_unverifiable" in r.flags),
        },
        "absent_d": dict(sorted(Counter(r.d for r in results if r.n == "N_FALSE_ABSENT").items())),
        "per_company": _group_table(results, lambda r: r.cell.company, plan),
        "per_metric": _group_table(results, lambda r: r.cell.metric, plan),
        "equivalence_judged": sorted(r.cell.id for r in results if r.d == "D_EQUIVALENT"),
        "judgment_pending": sorted(r.cell.id for r in results if r.judgment_pending),
        "adjudicated": sorted((cid, reason, evidence) for cid, (_t, reason, evidence) in adjudication.items()),
        "recheck": sorted(r.cell.id for r in results if r.summary != "CORRECT"),
        "negative_control": shell,
        "cells": [_cell_record(r) for r in results],
    }


def _cell_record(r: CellResult) -> dict[str, Any]:
    return {
        "cell_id": r.cell.id, "case": r.case, "n": r.n, "n_subtype": r.n_subtype, "d": r.d,
        "d_subtype": r.d_subtype, "summary": r.summary, "flags": r.flags, "fra": r.fra,
        "source_conflict_conditions": r.source_conflict_conditions, "judgment_pending": r.judgment_pending,
        "judgment_reason": r.judgment_reason, "adjudicated": r.adjudicated,
    }


def render_markdown(results: dict[str, Any]) -> str:
    m = results["measures"]

    def pct(r):
        return "n/a" if r["value"] is None else f"{r['value']:.4f} ({r['fraction']})"

    def rows(table):
        return [f"| {k} | {v['cells']} | {pct(v['numeric']['point'])} | {pct(v['strict']['point'])} |" for k, v in table.items()]

    lines = [
        "# S3 pilot results (reduced scope)", "",
        f"{results['scope']['headline_cells']} headline cells, companies: {', '.join(results['scope']['companies'])}. "
        "Apple has no ground truth; the 16 small-cap slot cells are unfilled (P7). Not computed: "
        + ", ".join(results["scope"]["not_computed"]) + ".", "",
        "| Measure | Point | Lower (X1) | Upper (X1) |", "|---|---|---|---|",
    ]
    for name in ("numeric", "strict"):
        lines.append(f"| {name} accuracy | {pct(m[name]['point'])} | {pct(m[name]['lower'])} | {pct(m[name]['upper'])} |")
    lines += [
        "", f"Scorable {m['scorable']}, excluded {m['excluded']} {m['excluded_by_class']}. "
        f"Definition-fit rate (A1a, A1b, A2): {pct(m['definition_fit_rate'])}.", "",
        "## Summary classes", "", "| Class | Cells |", "|---|---|",
        *[f"| {k} | {v} |" for k, v in results["classes"].items()],
        "", "## N × D", "", "| N × D | Cells |", "|---|---|",
        *[f"| {k} | {v} |" for k, v in results["nd_matrix"].items()],
        "", "## WRONG_VALUE", "",
        f"Confirmed (every SOURCE_CONFLICT condition checked, at least one fails): {results['wrong_value']['confirmed']}. "
        f"With `sc_unverifiable`: {len(results['wrong_value']['sc_unverifiable'])} "
        f"{results['wrong_value']['sc_unverifiable']}. Both count as errors.",
        "", "## Per company", "", "| Company | Cells | Numeric | Strict |", "|---|---|---|---|",
        *rows(results["per_company"]),
        "", "## Per metric", "", "| Metric | Cells | Numeric | Strict |", "|---|---|---|---|",
        *rows(results["per_metric"]),
        "", "## Shell negative control", "",
    ]
    shell = results["negative_control"] or {}
    lines.append(f"Verdict: {shell.get('verdict', 'not evaluated')}.")
    lines += [f"- {k}: {'pass' if v else 'FAIL'}" for k, v in shell.get("checks", {}).items()]
    lines += [
        "", "## Owner follow-up", "",
        f"- Recheck (every non-CORRECT cell): {len(results['recheck'])}.",
        f"- D judgment pending (default D_MISFIT/other): {len(results['judgment_pending'])} {results['judgment_pending']}.",
        f"- Equivalence-judged: {len(results['equivalence_judged'])}. Adjudicated: {len(results['adjudicated'])}.", "",
    ]
    return "\n".join(lines)


# --------------------------------------------------------------------------------------
# Files: the freeze gate, the sealed run, the outputs
# --------------------------------------------------------------------------------------

def _in_repo(repo_root: Path, path: str | Path) -> Path:
    return Path(path) if Path(path).is_absolute() else repo_root / path


def require_unchanged_since_freeze(repo_root: Path, freeze_commit: str, path: str | Path, label: str) -> str:
    """The file exists at the freeze commit with exactly the bytes of the working copy."""
    file_abs = _in_repo(repo_root, path)
    if not seal.is_inside(file_abs, repo_root) or not file_abs.is_file():
        raise collect.Refused(f"the {label} file must exist inside the repository")
    relative = file_abs.resolve().relative_to(repo_root.resolve()).as_posix()
    shown = collect._git(repo_root, "show", f"{freeze_commit}:{relative}")
    if shown.returncode != 0 or shown.stdout != file_abs.read_bytes():
        raise collect.Refused(f"the {label} file is not unchanged since the freeze commit")
    return seal.sha256_hex(shown.stdout)


def open_run(run_dir: Path, key_file: str | Path, deps: collect.Deps) -> tuple[dict, dict, dict[str, bytes]]:
    """Verify the run (raw files included) and decrypt it in memory: manifest, extraction, raw bodies."""
    if not collect.verify_run(run_dir, deps=deps, key_file=key_file, include_raw=True):
        raise collect.Refused("the run does not verify against its manifest")
    manifest = collect._load_manifest(run_dir / "manifest.json")
    if manifest["definition"]["sha256"] != collect.DEFINITION_SHA256:
        raise collect.Refused("the run was collected under a different definition")
    backend = seal.load_backend(key_file, root=deps.repo_root)
    extraction = json.loads(backend.unseal((run_dir / collect.EXTRACTION_FILE).read_bytes()))
    raws = {c["key"]: backend.unseal((run_dir / collect._safe_relative(c["sealed_raw_path"])).read_bytes())
            for c in manifest["companies"]}
    return manifest, extraction, raws


def _cmd_check(args: argparse.Namespace, deps: collect.Deps) -> int:
    plan = load_plan(args.definition)
    truths = load_ground_truth(args.ground_truth, plan)
    load_fy0(args.fy0, plan)
    counts = Counter(t.presence for t in truths.values())
    deps.out(f"check: OK, {len(truths)} ground-truth rows ({', '.join(f'{k} {v}' for k, v in sorted(counts.items()))}); fy0 complete")
    return 0


def _cmd_score(args: argparse.Namespace, deps: collect.Deps) -> int:
    repo_root = Path(deps.repo_root)
    plan = load_plan(args.definition)
    collect.check_freeze_gate(repo_root=repo_root, freeze_commit=args.freeze_commit,
                              ground_truth=args.ground_truth, expected_sha256=args.ground_truth_sha256)
    fy0_sha = require_unchanged_since_freeze(repo_root, args.freeze_commit, args.fy0, "fy0")
    out_dir = Path(args.out)
    if out_dir.exists():
        raise collect.Refused("the output folder already exists; nothing is overwritten")
    # Relative paths mean the same files the gate checked: relative to the repository root.
    truths = load_ground_truth(_in_repo(repo_root, args.ground_truth), plan)
    fy0 = load_fy0(_in_repo(repo_root, args.fy0), plan)
    judgments = load_judgments(args.judgments, plan)
    adjudication = load_adjudication(args.adjudication, plan)

    manifest, extraction, raws = open_run(Path(args.run_dir), args.key_file, deps)
    snapshots = {key: json.loads(body) for key, body in raws.items() if key != SHELL_KEY}
    record = next((c for c in manifest["companies"] if c["key"] == SHELL_KEY), None)
    shell = negative_control(plan, record, raws.get(SHELL_KEY), extraction.get(SHELL_KEY))
    results = score(plan, truths, fy0, extraction, snapshots, judgments=judgments,
                    adjudication=adjudication, shell=shell)
    results["inputs"] = {
        "definition_sha256": collect.DEFINITION_SHA256,
        "run_id": manifest["run_id"], "as_of": manifest["as_of"],
        "freeze_commit": args.freeze_commit, "ground_truth_sha256": args.ground_truth_sha256,
        "fy0_sha256": fy0_sha,
        "judgments_sha256": seal.sha256_hex(Path(args.judgments).read_bytes()) if args.judgments else None,
        "adjudication_sha256": seal.sha256_hex(Path(args.adjudication).read_bytes()) if args.adjudication else None,
    }
    out_dir.mkdir(parents=True)
    (out_dir / "results.json").write_bytes(
        json.dumps(results, indent=2, sort_keys=True, ensure_ascii=False).encode("utf-8") + b"\n")
    (out_dir / "results.md").write_bytes(render_markdown(results).encode("utf-8"))
    m = results["measures"]
    deps.out(f"score: {m['cells']} cells, scorable {m['scorable']}; numeric {m['numeric']['point']['fraction']}, "
             f"strict {m['strict']['point']['fraction']}; Shell {shell['verdict']}; written to {out_dir}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="score.py", description="S3 pilot scoring (offline; WS4b only on real data).")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("check", help="validate the ground truth and fy0.csv (no sealed data is read)")
    p.add_argument("--ground-truth", required=True)
    p.add_argument("--fy0", required=True)
    p.add_argument("--definition", default=str(collect.DEFINITION_PATH), help=argparse.SUPPRESS)
    p.set_defaults(func=_cmd_check)
    p = sub.add_parser("score", help="score a run after the ground-truth freeze")
    p.add_argument("run_dir")
    p.add_argument("--key-file", required=True)
    p.add_argument("--freeze-commit", required=True)
    p.add_argument("--ground-truth", required=True)
    p.add_argument("--ground-truth-sha256", required=True)
    p.add_argument("--fy0", required=True)
    p.add_argument("--judgments")
    p.add_argument("--adjudication")
    p.add_argument("--out", required=True)
    p.add_argument("--definition", default=str(collect.DEFINITION_PATH), help=argparse.SUPPRESS)
    p.set_defaults(func=_cmd_score)
    return parser


def main(argv: list[str] | None = None, deps: collect.Deps | None = None) -> int:
    deps = deps or collect.Deps()
    args = build_parser().parse_args(argv)
    try:
        return args.func(args, deps)
    except (collect.Refused, seal.SealError) as exc:
        deps.err(f"refused: {exc}")
        return 2
    except InputError as exc:  # names a file, cell and field; never an FRA value
        deps.err(f"input error: {exc}")
        return 2
    except Exception as exc:  # noqa: BLE001 - no traceback may print sealed content
        deps.err(f"error: {type(exc).__name__}; details suppressed to protect sealed data")
        return 4


if __name__ == "__main__":
    sys.exit(main())
