"""Offline checks of the frozen S3 pilot definition (WS1).

The definition (`evals/pilot/s3/definition-v1.toml`) and the ground-truth template are
frozen by SHA-256 (C9). These tests check that the file encodes the owner-approved
decisions recorded in docs/PROGRESS.md and that it has not changed. Expected values are
written out here independently of the file, so a wrong edit to either side fails.
"""

from __future__ import annotations

import hashlib
import math
import random
import tomllib
from collections import Counter
from pathlib import Path

import pytest

from fra.analysis.formulas import FORMULAS
from fra.data.provider import METRICS

PILOT_DIR = Path(__file__).resolve().parents[2] / "evals" / "pilot" / "s3"
DEFINITION = PILOT_DIR / "definition-v1.toml"
TEMPLATE = PILOT_DIR / "ground_truth_template.csv"

# The freeze (C9). Re-pinned once before the first push (owner-approved Option A; earlier
# definition hash 71a984cd…c0080 at 1da87f6). Once pushed, a change means a new version, never a new pin.
DEFINITION_V1_SHA256 = "1bfa3f777ea316478e28e57c80af6ec47806dd4677b92622a835b172505d0aac"
TEMPLATE_SHA256 = "b3df284a51fe4f27db1c42222500664de55fb5b8a28473bf21c5daa9a995925d"

CIKS = {  # D1, as recorded (C8)
    "apple": 320193, "jpmorgan": 19617, "progressive": 80661, "realty_income": 726728,
    "duke_energy": 1326160, "target": 27419, "chevron": 93410, "general_electric": 40545,
    "boeing": 12927, "rivian": 1874178, "shell": 1306965,
}
CANDIDATES = [("utah_medical", 706698), ("escalade", 33488), ("ultralife", 875657), ("lakeland", 798081)]  # C3
FYM4_METRICS = {"revenue", "net_income", "operating_cash_flow"}
WHOLE_COMPANY = {  # B1
    "apple": "H-CTRL+", "jpmorgan": "H-BANK", "progressive": "H-INS", "realty_income": "H-REIT",
    "duke_energy": "H-UTIL", "target": "H-5253", "chevron": "H-NCI", "general_electric": "H-RECAST",
    "boeing": "H-NEGEQ", "rivian": "H-LOSS", "small_cap_slot": "H-SMALL", "shell": "H-CTRL−",
}
HYPOTHESIS_IDS = {*WHOLE_COMPANY.values(), "H-LTD"}  # C6 (H-CAPEX removed)
VALID_PAIRS = {  # P3, with the D4 summary class
    ("N_MATCH", "D_FIT"): "CORRECT",
    ("N_MATCH", "D_EQUIVALENT"): "CORRECT",
    ("N_MATCH", "D_MISFIT"): "COINCIDENTAL_MATCH",
    ("N_MISMATCH", "D_FIT"): "WRONG_VALUE",
    ("N_MISMATCH", "D_EQUIVALENT"): "WRONG_VALUE",
    ("N_MISMATCH", "D_MISFIT"): "DEFINITION_MISMATCH",
    ("N_SPURIOUS", "D_MISFIT"): "DEFINITION_MISMATCH",
    ("N_FALSE_ABSENT", "D_CANDIDATE_GAP"): "FALSE_MISSING",
    ("N_FALSE_ABSENT", "D_FILTER_GAP"): "FALSE_MISSING",
    ("N_FALSE_ABSENT", "D_NA"): "FALSE_MISSING",
    ("N_CORRECT_ABSENT", "D_NA"): "CORRECT_MISSING",
    ("N_NA", "D_NA"): "AMBIGUOUS",
}
CSV_HEADER = ("cell_id,company_key,cik,metric,period_key,period_end,filing_form,filing_accession,"
              "filing_date,statement,page,line_label,presence,printed_figure,printed_sign,decimals,"
              "unit_header,ixbrl_concept,ixbrl_dimensions,ixbrl_scale,ixbrl_sign,anomaly_flags,notes")


def _load(path: Path = DEFINITION) -> dict:
    return tomllib.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def d() -> dict:
    return _load()


@pytest.fixture(scope="module")
def cells(d: dict) -> list[dict]:
    return d["population"]["cells"]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# --- freeze -------------------------------------------------------------------------------

def test_definition_hash_is_pinned():
    assert _sha256(DEFINITION) == DEFINITION_V1_SHA256


def test_template_hash_is_pinned():
    assert _sha256(TEMPLATE) == TEMPLATE_SHA256


def test_frozen_files_use_lf_line_endings():
    for path in (DEFINITION, TEMPLATE):
        assert b"\r" not in path.read_bytes(), path.name


def check_derived_definition(path: Path) -> None:
    """P6: a small-cap-specific definition must name the v1 hash it builds on."""
    doc = _load(path)
    if doc.get("base_definition_sha256") != DEFINITION_V1_SHA256:
        raise ValueError(f"{path.name}: base_definition_sha256 must be the definition-v1 SHA-256")


def test_every_derived_definition_names_the_v1_hash(d: dict):
    derived = sorted(PILOT_DIR.glob(d["small_cap"]["derived_definition_glob"]))
    for path in derived:
        check_derived_definition(path)


def test_derived_definition_check_accepts_v1_hash_and_rejects_others(tmp_path: Path):
    good = tmp_path / "definition-v1-smallcap.toml"
    good.write_text(f'base_definition_sha256 = "{DEFINITION_V1_SHA256}"\n', encoding="utf-8")
    check_derived_definition(good)
    for body in ("", 'base_definition_sha256 = "' + "0" * 64 + '"\n'):
        bad = tmp_path / "definition-v1-bad.toml"
        bad.write_text(body, encoding="utf-8")
        with pytest.raises(ValueError):
            check_derived_definition(bad)


# --- companies ----------------------------------------------------------------------------

def test_twelve_company_entries_with_recorded_ciks(d: dict):
    companies = {c["key"]: c for c in d["company"]}
    assert len(d["company"]) == 12 == len(companies)
    assert {k: c["cik"] for k, c in companies.items() if k != "small_cap_slot"} == CIKS
    assert companies["small_cap_slot"]["cik"] == 0  # not selected


def test_controls_and_roles(d: dict):
    companies = {c["key"]: c for c in d["company"]}
    assert companies["apple"]["role"] == "positive_control" and companies["apple"]["headline"] is False
    shell = companies["shell"]
    assert shell["role"] == "negative_control" and shell["scope"] == "out_of_scope"
    assert shell["manual_ground_truth"] is False
    assert [k for k, c in companies.items() if not c["manual_ground_truth"]] == ["shell"]
    assert d["pilot"]["headline_excludes"] == ["apple"]
    assert d["measures"]["excluded_companies"] == ["apple"]


def test_small_cap_order_stop_rule_and_no_substitute(d: dict):
    sc = d["small_cap"]
    assert [(c["key"], c["cik"]) for c in sc["candidate"]] == CANDIDATES
    assert sc["screening_order"] == [k for k, _ in CANDIDATES]
    assert sc["stop_rule"] == "stop_at_first_candidate_meeting_all_approved_criteria"
    assert sc["substitute_allowed"] is False
    assert sc["selected"] is False


def test_unfilled_slot_cells_are_unscored_placeholders(d: dict, cells: list[dict]):
    sc = d["small_cap"]
    assert sc["placeholder_scored"] is False and sc["placeholder_classes_allowed"] == []
    assert d["measures"]["excluded_unfilled_slot_cells"] is True
    slot = [c for c in cells if c["company"] == "small_cap_slot"]
    assert len(slot) == 16 and all(c["headline"] for c in slot)
    # P7: if no candidate qualifies, 160 planned headline cells become 144 evaluable ones.
    headline = [c for c in cells if c["headline"]]
    assert len(headline) - len(slot) == 144 == d["expected_counts"]["headline_cells_if_slot_unfilled"]


# --- cells --------------------------------------------------------------------------------

def test_cell_counts(d: dict, cells: list[dict]):
    expected = d["expected_counts"]
    in_scope = [c for c in cells if c["scope"] == "in_scope"]
    assert len(in_scope) == 176 == expected["in_scope_cells"]
    assert sum(c["company"] == "small_cap_slot" for c in in_scope) == 16 == expected["small_cap_slot_cells"]
    assert sum(c["headline"] for c in cells) == 160 == expected["headline_cells_planned"]
    out = [c for c in cells if c["scope"] == "out_of_scope"]
    assert len(out) == 13 == expected["out_of_scope_cells"]
    assert {c["company"] for c in out} == {"shell"}


def test_cell_ids_are_unique_and_well_formed(cells: list[dict]):
    ids = [c["id"] for c in cells]
    assert len(ids) == len(set(ids))
    for c in cells:
        assert c["id"] == f'{c["company"]}:{c["metric"]}:{c["period"]}'


def test_headline_is_in_scope_without_apple(cells: list[dict]):
    for c in cells:
        assert c["headline"] == (c["scope"] == "in_scope" and c["company"] != "apple"), c["id"]


def test_each_in_scope_company_has_all_metrics_at_fy0_and_three_at_fym4(d: dict, cells: list[dict]):
    in_scope = [c["key"] for c in d["company"] if c["scope"] == "in_scope"]
    assert len(in_scope) == 11
    for key in in_scope:
        mine = [c for c in cells if c["company"] == key]
        assert {c["metric"] for c in mine if c["period"] == "FY0"} == set(METRICS)
        assert {c["metric"] for c in mine if c["period"] == "FYm4"} == FYM4_METRICS
        assert len(mine) == 16
    shell = [c for c in cells if c["company"] == "shell"]
    assert {c["period"] for c in shell} == {"FY0"} and {c["metric"] for c in shell} == set(METRICS)


def test_metrics_agree_with_the_provider_vocabulary(d: dict, cells: list[dict]):
    assert {c["metric"] for c in cells} == set(METRICS)
    assert d["pilot"]["fy0_metric_count"] == len(METRICS) == 13
    assert set(d["pilot"]["fym4_metrics"]) == FYM4_METRICS
    assert {c["metric"] for c in cells if c["period"] == "FYm4"} == FYM4_METRICS


def test_period_rules(d: dict):
    p = d["periods"]
    assert p["period_tolerance_days"] == 7 and p["period_tolerance_inclusive"] is True  # R2
    assert p["fym4_offset_years"] == -4                                                  # P4
    assert p["fy0_source"] == "dei:DocumentFiscalYearFocus"
    assert p["fy0_fallback_flag"] == "fy_focus_missing"                                  # R4


# --- hypotheses ---------------------------------------------------------------------------

def test_hypothesis_ids_and_mapping(d: dict, cells: list[dict]):
    h = d["hypotheses"]
    assert set(h["ids"]) == HYPOTHESIS_IDS and len(h["ids"]) == 13
    assert h["whole_company"] == {v: k for k, v in WHOLE_COMPANY.items()}
    assert h["metric_overlay"] == {"H-LTD": "long_term_debt"}
    assert h["affects_scoring"] is False
    for c in cells:
        expected = [WHOLE_COMPANY[c["company"]]]
        if c["scope"] == "in_scope" and c["metric"] == "long_term_debt":
            expected.append("H-LTD")
        assert c["hypotheses"] == expected, c["id"]


def test_every_in_scope_cell_has_a_hypothesis_and_h_ltd_covers_eleven(cells: list[dict]):
    assert all(c["hypotheses"] for c in cells if c["scope"] == "in_scope")
    ltd = [c for c in cells if "H-LTD" in c["hypotheses"]]
    assert len(ltd) == 11 and all(c["metric"] == "long_term_debt" for c in ltd)
    counts = Counter(h for c in cells for h in c["hypotheses"])
    assert counts["H-CTRL−"] == 13
    assert all(counts[h] == 16 for h in WHOLE_COMPANY.values() if h != "H-CTRL−")


# --- classification -----------------------------------------------------------------------

def test_valid_nd_pairs_each_exactly_once(d: dict):
    pairs = d["classes"]["nd_pairs"]
    keys = [(p["n"], p["d"]) for p in pairs]
    assert len(keys) == len(set(keys)) == 12 == d["expected_counts"]["valid_nd_pairs"]
    assert {(p["n"], p["d"]): p["summary"] for p in pairs} == VALID_PAIRS
    assert {n for n, _ in keys} == set(d["classes"]["n"])
    assert {dd for _, dd in keys} == set(d["classes"]["d"])
    assert {p["summary"] for p in pairs} | {"SOURCE_CONFLICT"} == set(d["classes"]["summary"])


def test_source_conflict_is_conditional_and_needs_d_fit(d: dict):
    conditional = [p for p in d["classes"]["nd_pairs"] if "conditional_summary" in p]
    assert [(p["n"], p["d"], p["conditional_summary"]) for p in conditional] == [
        ("N_MISMATCH", "D_FIT", "SOURCE_CONFLICT")]
    assert d["classes"]["source_conflict_conditions"][0] == "n_mismatch_with_d_fit"
    assert len(d["classes"]["source_conflict_conditions"]) == 8
    assert d["classes"]["source_conflict_unverifiable"] == {"summary": "WRONG_VALUE", "flag": "sc_unverifiable"}


def test_taxonomies(d: dict):
    c = d["classes"]
    assert c["presence"] == ["value", "zero", "not_applicable", "not_presented", "undeterminable"]
    assert c["n_mismatch_subtypes"] == ["scale", "sign", "sign_scale", "year_label", "vintage", "unexplained"]
    assert c["a1b_mismatch_order"] == ["scale", "sign", "sign_scale", "vintage", "unexplained"]
    assert c["p2_year_label_first"] is True
    assert c["n_false_absent_subtypes"] == ["zero"]
    assert c["d_misfit_subtypes"] == ["nci_included", "current_portion_included", "partial_revenue",
                                      "dimensional_context", "other"]
    assert c["out_of_scope_summary"] == ["OUT_OF_SCOPE_OK", "OUT_OF_SCOPE_FAIL", "OUT_OF_SCOPE_INCONCLUSIVE"]


def _summaries(d: dict, n: str, ds: list[str]) -> set[str]:
    table = {(p["n"], p["d"]): p for p in d["classes"]["nd_pairs"]}
    out = set()
    for dd in ds:
        p = table[(n, dd)]  # KeyError = an invalid pair in the accuracy table
        out |= {p["summary"], p.get("conditional_summary", p["summary"])}
    return out


def test_accuracy_table_agrees_with_d4_m1_and_k4(d: dict):
    cases = {c["id"]: c for c in d["classes"]["accuracy_cases"]}
    assert set(cases) == {"A1a", "A1b", "A2", "B1", "B2", "NGT_ABSENT", "NGT_PRESENT", "UNDETERMINABLE"}
    assert _summaries(d, cases["A1a"]["n"], cases["A1a"]["d"]) == {"CORRECT", "COINCIDENTAL_MATCH"}
    assert _summaries(d, cases["A1b"]["n"], cases["A1b"]["d"]) == {"WRONG_VALUE", "SOURCE_CONFLICT",
                                                                   "DEFINITION_MISMATCH"}
    assert cases["A2"]["n_subtype"] == "year_label" and cases["A2"]["flag_if_number_matches"] == "numeric_coincidence"
    assert _summaries(d, "N_FALSE_ABSENT", cases["B1"]["d"]) == {"FALSE_MISSING"}
    assert cases["B1"]["d"] == ["D_NA"]  # X5: B1 is a label problem
    assert _summaries(d, "N_FALSE_ABSENT", cases["B2"]["d"]) == {"FALSE_MISSING"}
    assert _summaries(d, cases["NGT_ABSENT"]["n"], cases["NGT_ABSENT"]["d"]) == {"CORRECT_MISSING"}
    assert _summaries(d, cases["NGT_PRESENT"]["n"], cases["NGT_PRESENT"]["d"]) == {"DEFINITION_MISMATCH"}
    assert _summaries(d, cases["UNDETERMINABLE"]["n"], cases["UNDETERMINABLE"]["d"]) == {"AMBIGUOUS"}
    assert d["measures"]["definition_fit_cases"] == ["A1a", "A1b", "A2"]


def _accuracy(d: dict, classified: list[tuple[str, str, str]]) -> dict[str, tuple[int, int]]:
    """(numeric correct, strict correct) counts and the scorable denominator, per M1 and X1."""
    m = d["measures"]
    scorable = [c for c in classified if c[2] not in m["excluded_summary"]]
    numeric = sum(n in m["numeric_correct_n"] for n, _, _ in scorable)
    strict = sum(s in m["strict_correct_summary"] for _, _, s in scorable)
    return {"numeric": (numeric, len(scorable)), "strict": (strict, len(scorable))}


def test_coincidental_match_is_numerically_but_not_strictly_correct(d: dict):
    result = _accuracy(d, [("N_MATCH", "D_MISFIT", "COINCIDENTAL_MATCH")])
    assert result == {"numeric": (1, 1), "strict": (0, 1)}


@pytest.mark.parametrize("case_id", ["A2", "B1"])
def test_a2_and_b1_are_errors_on_both_measures(d: dict, case_id: str):
    case = next(c for c in d["classes"]["accuracy_cases"] if c["id"] == case_id)
    classified = [(case["n"], dd, s) for dd in case["d"] for s in _summaries(d, case["n"], [dd])
                  if s != "SOURCE_CONFLICT"]
    for cell in classified:
        assert _accuracy(d, [cell]) == {"numeric": (0, 1), "strict": (0, 1)}, cell


def test_excluded_classes_and_bounds(d: dict):
    m = d["measures"]
    assert m["excluded_summary"] == ["AMBIGUOUS", "SOURCE_CONFLICT"]
    assert _accuracy(d, [("N_NA", "D_NA", "AMBIGUOUS"), ("N_MISMATCH", "D_FIT", "SOURCE_CONFLICT")]) == {
        "numeric": (0, 0), "strict": (0, 0)}
    assert (m["point"], m["lower_bound"], m["upper_bound"]) == ("C / S", "C / (S + E)", "(C + E) / (S + E)")
    assert m["accuracy_threshold"] is False


def test_events_never_count_as_classes(d: dict):
    e = d["events"]
    assert e["kinds"] == ["label_wrong_period", "label_shift"] and e["max_per_cell"] == 1
    assert e["counted_in_class_counts"] is False
    assert e["recorded_only_when_presence"] == ["value", "zero"] and e["recorded_for_n_spurious"] is False


def test_negative_control(d: dict):
    nc = d["negative_control"]
    assert nc["company"] == "shell" and len(nc["checks"]) == 6
    assert set(nc["inconclusive_checks"]) <= set(nc["checks"])


# --- recheck ------------------------------------------------------------------------------

def _recheck_size(d: dict, population: int) -> int:
    r = d["recheck"]
    exact = -(-population * r["correct_fraction_percent"] // 100)  # integer ceil, no float
    return min(population, max(r["correct_minimum"], exact))


@pytest.mark.parametrize(("population", "n"), [(0, 0), (5, 5), (10, 10), (40, 10), (55, 11), (110, 22), (176, 36)])
def test_recheck_size(d: dict, population: int, n: int):
    assert _recheck_size(d, population) == n
    assert min(population, max(10, math.ceil(0.20 * population))) == n  # C4's own wording


def test_recheck_float_formula_matches_integer_arithmetic_for_every_pilot_size(d: dict):
    for population in range(0, 190):
        assert min(population, max(10, math.ceil(0.20 * population))) == _recheck_size(d, population)


def test_recheck_draw_is_deterministic(d: dict):
    r = d["recheck"]
    assert r["seed"] == 20261116 and r["recheck_all_non_correct"] is True
    assert r["apple_correct_in_population"] is True and r["correct_missing_is_non_correct"] is True
    ids = [f"c{i}" for i in range(40)]
    first = random.Random(r["seed"]).sample(sorted(ids), _recheck_size(d, len(ids)))
    assert first == random.Random(20261116).sample(sorted(reversed(ids)), 10)


# --- indicators ---------------------------------------------------------------------------

def test_indicators_follow_the_formula_registry(d: dict):
    ind = d["indicators"]
    assert ind["scored"] is False
    fy0 = {m for m in METRICS}
    fym4 = FYM4_METRICS

    def computable(available: set[str]) -> set[str]:
        return {name for name, f in FORMULAS.items() if not f.uses_prior_year and set(f.inputs) <= available}

    assert set(ind["fy0_computable"]) == computable(fy0) and len(ind["fy0_computable"]) == 8
    assert set(ind["fym4_computable"]) == computable(fym4) == {"net_margin"}
    assert set(ind["not_computable"]) == {n for n, f in FORMULAS.items() if f.uses_prior_year}
    assert set(ind["fy0_computable"]) | set(ind["not_computable"]) == set(FORMULAS) and len(FORMULAS) == 10


def test_no_indicator_is_a_cell(cells: list[dict]):
    assert not {c["metric"] for c in cells} & set(FORMULAS)


# --- ground-truth template ----------------------------------------------------------------

def test_template_header_is_exactly_the_approved_one(d: dict):
    assert TEMPLATE.read_text(encoding="utf-8") == CSV_HEADER + "\n"
    assert d["ground_truth_template"]["header"] == CSV_HEADER.split(",")
    assert d["ground_truth_template"]["file"] == TEMPLATE.name


def test_template_has_no_forbidden_columns():
    columns = CSV_HEADER.split(",")
    assert len(columns) == len(set(columns)) == 23
    for column in columns:
        lowered = column.lower()
        assert not lowered.startswith("fra"), column
        assert "hypothes" not in lowered and "candidate" not in lowered, column
        assert "usd" not in lowered and "value" not in lowered, column
