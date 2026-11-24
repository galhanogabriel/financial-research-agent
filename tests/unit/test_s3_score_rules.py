"""S3 WS4a: the scoring rules on synthetic cells. Offline; no sealed data, no network.

Each test builds a ground-truth row as the owner would record it, an FRA series in the
shape the collector seals (`MetricSeries.model_dump`), and a companyfacts-shaped snapshot,
then checks the class the frozen rules give.
"""

import sys
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[2] / "evals" / "pilot" / "s3"))

import collect  # noqa: E402
import score  # noqa: E402

PLAN = score.load_plan()
HEADER = PLAN.definition["ground_truth_template"]["header"]
CELLS = {c.id: c for c in PLAN.headline}
ACCN = "0000093410-26-000010"
OTHER_ACCN = "0000093410-27-000004"


def gt_row(cell_id="chevron:revenue:FY0", **fields):
    company, metric, period = cell_id.split(":")
    row = dict.fromkeys(HEADER, "")
    row.update(
        cell_id=cell_id, company_key=company, cik=str(PLAN.ciks[company]), metric=metric, period_key=period,
        period_end="2025-12-31", filing_form="10-K", filing_accession=ACCN, filing_date="2026-02-20",
        presence="value", printed_figure="1,234", printed_sign="", decimals="0",
        unit_header="(Millions of dollars)", ixbrl_concept="us-gaap:Revenues",
    )
    row.update(fields)
    return row


def truth(cell_id="chevron:revenue:FY0", **fields):
    return score.parse_truth(CELLS[cell_id], gt_row(cell_id, **fields), PLAN)


def fra_value(value=1_234_000_000.0, *, year=2025, end="2025-12-31", start="2025-01-01",
              concept="us-gaap:Revenues", accn=ACCN):
    return {"fiscal_year": year, "period_start": start, "period_end": end, "value": value, "currency": "USD",
            "concept": concept, "source": {"accession": accn, "form": "10-K", "filed": "2026-02-20"}}


def series(*values):
    return {"metric": "revenue", "status": "ok" if values else "not_reported", "values": list(values)}


def snapshot(*rows, concept="us-gaap:Revenues"):
    taxonomy, _, name = concept.partition(":")
    return {"facts": {taxonomy: {name: {"units": {"USD": list(rows)}}}}}


def fact(val, *, accn=ACCN, end="2025-12-31", start="2025-01-01"):
    return {"start": start, "end": end, "val": val, "accn": accn, "fy": 2025, "fp": "FY", "form": "10-K"}


def classify(t, s, snap=None, label=2025, judgment=None):
    return score.classify(t, label, s, snap if snap is not None else snapshot(), PLAN, judgment)


# -- the plan ----------------------------------------------------------------------------

def test_the_plan_is_the_reduced_scope_of_the_frozen_definition():
    assert len(PLAN.headline) == 144 and len(PLAN.shell) == 13
    companies = {c.company for c in PLAN.headline}
    assert companies == {"jpmorgan", "progressive", "realty_income", "duke_energy", "target", "chevron",
                         "general_electric", "boeing", "rivian"}
    assert all(sum(c.company == k for c in PLAN.headline) == 16 for k in companies)
    assert "apple" not in companies and "small_cap_slot" not in companies
    assert len(PLAN.pairs) == 12


def test_a_modified_definition_is_refused_by_hash(tmp_path):
    copy = tmp_path / "definition-v1.toml"
    copy.write_bytes(collect.DEFINITION_PATH.read_bytes().replace(b"tolerance_days = 7", b"tolerance_days = 9"))
    with pytest.raises(collect.Refused, match="hash mismatch"):
        score.load_plan(copy)


# -- parsing printed figures and unit headers (D4, G5) -----------------------------------

@pytest.mark.parametrize(
    "figure, sign, expected, decimals",
    [
        ("1,234", "", Decimal(1234), 0),
        ("(1,234.5)", "", Decimal("-1234.5"), 1),
        ("-12.75", "", Decimal("-12.75"), 2),
        ("−3", "", Decimal(-3), 0),
        ("$ 1,000", "", Decimal(1000), 0),
        ("1,000", "()", Decimal(-1000), 0),
    ],
)
def test_printed_figures_parse_verbatim(figure, sign, expected, decimals):
    assert score.parse_figure(figure, sign, "t") == (expected, decimals)


@pytest.mark.parametrize(
    "figure, sign, message",
    [("1.2.3", "", "not a number"), ("—", "", "not a number"), ("(5)", "+", "contradicts"), ("5", "?", "not a recognised sign")],
)
def test_unparseable_figures_and_signs_are_input_errors(figure, sign, message):
    with pytest.raises(score.InputError, match=message):
        score.parse_figure(figure, sign, "t")


@pytest.mark.parametrize(
    "header, multiplier",
    [("(In millions, except per share amounts)", 10**6), ("in thousands", 10**3), ("$ billions", 10**9),
     ("none printed", 1), ("(Dollars)", 1)],
)
def test_unit_headers(header, multiplier):
    assert score.unit_multiplier(header, "t") == multiplier


@pytest.mark.parametrize(
    "header, message",
    [("", "empty"), ("(in millions of euros)", "other than USD"), ("in thousands, shares in millions", "more than one")],
)
def test_bad_unit_headers_are_input_errors(header, message):
    with pytest.raises(score.InputError, match=message):
        score.unit_multiplier(header, "t")


def test_decimals_must_match_the_printed_figure():
    with pytest.raises(score.InputError, match="decimals"):
        truth(printed_figure="1,234.5", decimals="0")


def test_a_printed_zero_must_use_presence_zero():
    with pytest.raises(score.InputError, match="presence 'zero'"):
        truth(printed_figure="0")


# -- the tolerance (D4): |FRA - GT| <= p/2, inclusive ------------------------------------

@pytest.mark.parametrize("value, n", [(1_234_500_000.0, "N_MATCH"), (1_233_500_000.0, "N_MATCH"),
                                      (1_234_500_001.0, "N_MISMATCH")])
def test_the_tolerance_is_half_the_printed_precision_and_inclusive(value, n):
    assert classify(truth(), series(fra_value(value))).n == n


def test_more_printed_decimals_tighten_the_tolerance():
    t = truth(printed_figure="1,234.0", decimals="1")
    assert classify(t, series(fra_value(1_234_050_000.0))).n == "N_MATCH"
    assert classify(t, series(fra_value(1_234_050_001.0))).n == "N_MISMATCH"


# -- A1a: N_MATCH and the definition dimension (D4, P3) -----------------------------------

def test_match_with_the_same_concept_is_correct():
    r = classify(truth(), series(fra_value()))
    assert (r.case, r.n, r.d, r.summary) == ("A1a", "N_MATCH", "D_FIT", "CORRECT")


def test_match_with_a_different_concept_is_coincidental_until_judged():
    r = classify(truth(ixbrl_concept="us-gaap:SalesRevenueNet"), series(fra_value()))
    assert (r.d, r.d_subtype, r.summary, r.judgment_pending) == ("D_MISFIT", "other", "COINCIDENTAL_MATCH", True)


def test_an_owner_equivalence_judgment_makes_it_correct():
    judgment = score.Judgment("D_EQUIVALENT", "", "identical scope: the face total is tagged with this concept")
    r = classify(truth(ixbrl_concept="us-gaap:SalesRevenueNet"), series(fra_value()), judgment=judgment)
    assert (r.d, r.summary, r.judgment_pending) == ("D_EQUIVALENT", "CORRECT", False)


def test_a_dimensional_ground_truth_fact_is_always_a_dimensional_misfit():
    r = classify(truth(ixbrl_dimensions="srt:ConsolidationItemsAxis=Segment"), series(fra_value()))
    assert (r.d, r.d_subtype, r.summary) == ("D_MISFIT", "dimensional_context", "COINCIDENTAL_MATCH")
    with pytest.raises(score.InputError, match="dimensions"):
        classify(truth(ixbrl_dimensions="x:Axis=Member"), series(fra_value()),
                 judgment=score.Judgment("D_EQUIVALENT", "", "reason"))


def test_a_judgment_on_a_d_fit_cell_is_refused():
    with pytest.raises(score.InputError, match="no judgment applies"):
        classify(truth(), series(fra_value()), judgment=score.Judgment("D_MISFIT", "other", ""))


# -- A1b: mismatch subtypes, first that fits ----------------------------------------------

@pytest.mark.parametrize(
    "value, subtype",
    [
        (1_234_000.0, "scale"),             # FRA in thousands of the printed figure
        (1_234_000_000_000.0, "scale"),
        (-1_234_000_000.0, "sign"),
        (-1_234_000.0, "sign_scale"),
        (1_300_000_000.0, "unexplained"),
    ],
)
def test_a1b_subtypes(value, subtype):
    r = classify(truth(), series(fra_value(value)))
    assert (r.case, r.n, r.n_subtype) == ("A1b", "N_MISMATCH", subtype)


def test_a_value_from_another_filing_is_vintage():
    r = classify(truth(), series(fra_value(1_300_000_000.0, accn=OTHER_ACCN)))
    assert r.n_subtype == "vintage"


def test_capex_is_compared_as_a_positive_magnitude():
    t = truth("chevron:capex:FY0", printed_figure="(1,234)", ixbrl_concept="us-gaap:PaymentsToAcquirePropertyPlantAndEquipment")
    fra = fra_value(1_234_000_000.0, concept="us-gaap:PaymentsToAcquirePropertyPlantAndEquipment")
    assert classify(t, series(fra)).summary == "CORRECT"
    off = fra_value(-1_300_000_000.0, concept="us-gaap:PaymentsToAcquirePropertyPlantAndEquipment")
    assert classify(t, series(off)).n_subtype == "unexplained"  # no sign subtype for capex


# -- A2: right label, wrong period (P2) ---------------------------------------------------

def test_wrong_period_is_year_label_even_when_the_number_matches():
    r = classify(truth(), series(fra_value(end="2025-12-20")))
    assert (r.case, r.n, r.n_subtype, r.flags) == ("A2", "N_MISMATCH", "year_label", ["numeric_coincidence"])
    assert r.summary == "WRONG_VALUE"  # D_FIT, but the period condition fails: a confirmed wrong value
    assert r.source_conflict_conditions["same_period_and_no_dimensions"] is False


def test_seven_days_apart_is_still_the_right_period():
    assert classify(truth(), series(fra_value(end="2026-01-07"))).case == "A1a"
    assert classify(truth(), series(fra_value(end="2026-01-08"))).case == "A2"


def test_p2_takes_precedence_over_scale():
    assert classify(truth(), series(fra_value(1_234_000.0, end="2024-12-31"))).n_subtype == "year_label"


# -- absent FRA values: B1, B2 and X5 ------------------------------------------------------

def test_b1_the_period_exists_under_another_label():
    r = classify(truth(), series(fra_value(year=2024)))
    assert (r.case, r.n, r.d, r.summary) == ("B1", "N_FALSE_ABSENT", "D_NA", "FALSE_MISSING")


def test_b2_candidate_gap_when_the_concept_is_not_a_candidate():
    r = classify(truth(ixbrl_concept="cvx:SalesAndOtherOperatingRevenues"), series())
    assert (r.case, r.d) == ("B2", "D_CANDIDATE_GAP")


def test_b2_filter_gap_when_the_candidate_concept_is_in_the_snapshot():
    r = classify(truth(), series(), snapshot(fact(1_234_000_000, end="2026-01-03")))
    assert (r.case, r.d) == ("B2", "D_FILTER_GAP")


def test_b2_d_na_when_the_candidate_concept_is_not_in_the_snapshot():
    assert classify(truth(), series(), snapshot(fact(5, end="2024-12-31"))).d == "D_NA"
    assert classify(truth(ixbrl_concept=""), series()).d == "D_NA"


# X5 (S-3): a duration fact is "present" only if its period end matches within 7 days (R2) and it
# lasts 358-372 days counted inclusively (D12-A1 B.2, extended to X5 by the owner on 2026-11-24).

def test_x5_a_quarterly_only_fact_ending_on_the_year_end_is_not_present():
    quarter = fact(310_000_000, start="2025-10-01", end="2025-12-31")  # 92 days: correctly not annual
    assert classify(truth(), series(), snapshot(quarter)).d == "D_NA"


def test_x5_a_compatible_annual_fact_is_a_filter_gap():
    annual = fact(1_234_000_000, start="2025-01-01", end="2025-12-31")  # 365 days
    assert classify(truth(), series(), snapshot(annual)).d == "D_FILTER_GAP"


def test_x5_the_seven_day_period_end_boundary_is_included():
    annual = fact(1_234_000_000, start="2025-01-07", end="2026-01-07")  # end 7 days late, 366 days
    assert classify(truth(), series(), snapshot(annual)).d == "D_FILTER_GAP"


def test_x5_the_eight_day_period_end_boundary_is_excluded():
    annual = fact(1_234_000_000, start="2025-01-08", end="2026-01-08")  # end 8 days late, 366 days
    assert classify(truth(), series(), snapshot(annual)).d == "D_NA"


@pytest.mark.parametrize(
    "start, d",
    [("2025-01-08", "D_FILTER_GAP"),   # 358 days inclusive
     ("2025-01-09", "D_NA"),           # 357
     ("2024-12-25", "D_FILTER_GAP"),   # 372
     ("2024-12-24", "D_NA")],          # 373
)
def test_x5_the_annual_length_is_358_to_372_days_inclusive(start, d):
    assert score.is_annual_duration(score.date.fromisoformat(start), score.date(2025, 12, 31)) is (d == "D_FILTER_GAP")
    assert classify(truth(), series(), snapshot(fact(1, start=start, end="2025-12-31"))).d == d


def test_x5_instant_facts_keep_the_period_end_rule_alone():
    t = truth("chevron:total_assets:FY0", ixbrl_concept="us-gaap:Assets")
    instant = {"end": "2025-12-31", "val": 5, "accn": ACCN, "fy": 2025, "fp": "Q1", "form": "10-Q"}
    assert classify(t, series(), snapshot(instant, concept="us-gaap:Assets")).d == "D_FILTER_GAP"


def test_a_zero_ground_truth_missed_by_fra_has_subtype_zero():
    r = classify(truth(presence="zero", printed_figure="—", decimals="", unit_header=""), series())
    assert (r.n, r.n_subtype, r.summary) == ("N_FALSE_ABSENT", "zero", "FALSE_MISSING")


def test_a_zero_ground_truth_matches_a_zero_fra_value():
    t = truth(presence="zero", printed_figure="—", decimals="", unit_header="(In millions)")
    assert classify(t, series(fra_value(0.0))).summary == "CORRECT"


# -- no ground-truth value, and undeterminable --------------------------------------------

def test_no_ground_truth_and_no_fra_value_is_correct_missing():
    r = classify(truth(presence="not_presented", printed_figure=""), series())
    assert (r.case, r.n, r.d, r.summary) == ("NGT_ABSENT", "N_CORRECT_ABSENT", "D_NA", "CORRECT_MISSING")


def test_no_ground_truth_but_an_fra_value_is_spurious():
    r = classify(truth(presence="not_applicable", printed_figure=""), series(fra_value()))
    assert (r.case, r.n, r.d, r.summary) == ("NGT_PRESENT", "N_SPURIOUS", "D_MISFIT", "DEFINITION_MISMATCH")


def test_undeterminable_is_ambiguous():
    r = classify(truth(presence="undeterminable", printed_figure=""), series(fra_value()))
    assert (r.n, r.d, r.summary) == ("N_NA", "D_NA", "AMBIGUOUS")


# -- SOURCE_CONFLICT and sc_unverifiable --------------------------------------------------

def test_source_conflict_when_every_condition_holds():
    # FRA took the tagged fact (1 234.6 m), which disagrees with the printed 1,234 beyond p/2.
    r = classify(truth(), series(fra_value(1_234_600_000.0)), snapshot(fact(1_234_600_000)))
    assert r.n == "N_MISMATCH" and r.d == "D_FIT"
    assert all(r.source_conflict_conditions.values())
    assert r.summary == "SOURCE_CONFLICT" and r.flags == []


def test_a_different_accession_is_a_confirmed_wrong_value():
    snap = snapshot(fact(1_300_000_000, accn=OTHER_ACCN))
    r = classify(truth(), series(fra_value(1_300_000_000.0, accn=OTHER_ACCN)), snap)
    assert r.summary == "WRONG_VALUE" and "sc_unverifiable" not in r.flags
    assert r.source_conflict_conditions["same_filing_accession"] is False


def test_a_snapshot_fact_that_differs_from_fra_is_a_confirmed_wrong_value():
    # The fact is in the snapshot, but FRA's value is not that fact: the conflict is not the tag's.
    r = classify(truth(), series(fra_value(1_304_000_000.0)), snapshot(fact(1_300_000_000)))
    assert r.summary == "WRONG_VALUE" and "sc_unverifiable" not in r.flags
    assert r.source_conflict_conditions["fra_value_equals_that_fact_in_the_snapshot"] is False


def test_sc_unverifiable_when_the_fact_cannot_be_found_in_the_snapshot():
    r = classify(truth(), series(fra_value(1_300_000_000.0)), snapshot())
    assert r.summary == "WRONG_VALUE" and r.flags == ["sc_unverifiable"]
    assert r.source_conflict_conditions["fra_value_equals_that_fact_in_the_snapshot"] is None


def test_d_equivalent_mismatch_is_never_source_conflict():
    judgment = score.Judgment("D_EQUIVALENT", "", "same scope")
    r = classify(truth(ixbrl_concept="us-gaap:SalesRevenueNet"), series(fra_value(1_234_600_000.0)),
                 snapshot(fact(1_234_600_000)), judgment=judgment)
    assert r.summary == "WRONG_VALUE" and r.source_conflict_conditions is None and r.flags == []


# -- measures (M1, X1) ----------------------------------------------------------------------

def _result(summary, n, d="D_NA", case="A1a"):
    return score.CellResult(CELLS["chevron:revenue:FY0"], case, n, "", d, "", summary)


def test_measures_and_x1_bounds():
    results = (
        [_result("CORRECT", "N_MATCH", "D_FIT")] * 6
        + [_result("COINCIDENTAL_MATCH", "N_MATCH", "D_MISFIT")] * 2
        + [_result("CORRECT_MISSING", "N_CORRECT_ABSENT", case="NGT_ABSENT")]
        + [_result("WRONG_VALUE", "N_MISMATCH", "D_FIT", case="A1b")] * 2
        + [_result("SOURCE_CONFLICT", "N_MISMATCH", "D_FIT", case="A1b")]
        + [_result("AMBIGUOUS", "N_NA", case="UNDETERMINABLE")] * 2
    )
    m = score.measures(results, PLAN)
    assert (m["cells"], m["scorable"], m["excluded"]) == (14, 11, 3)
    assert m["numeric"]["point"]["fraction"] == "9/11" and m["strict"]["point"]["fraction"] == "7/11"
    assert m["numeric"]["lower"]["fraction"] == "9/14" and m["numeric"]["upper"]["fraction"] == "12/14"
    assert m["strict"]["lower"]["fraction"] == "7/14" and m["strict"]["upper"]["fraction"] == "10/14"
    assert m["strict"]["point"]["value"] == round(float(Fraction(7, 11)), 4)
    assert m["definition_fit_rate"]["fraction"] == "9/11"  # A1a and A1b cells; D_FIT 9 of 11


def test_sc_unverifiable_stays_in_the_denominator_as_an_error():
    unverifiable = _result("WRONG_VALUE", "N_MISMATCH", "D_FIT", case="A1b")
    unverifiable.flags = ["sc_unverifiable"]
    m = score.measures([_result("CORRECT", "N_MATCH", "D_FIT"), unverifiable], PLAN)
    assert m["scorable"] == 2 and m["strict"]["point"]["fraction"] == "1/2" and m["excluded"] == 0


# -- ground-truth and fy0 files -------------------------------------------------------------

def write_csv(path, header, rows):
    lines = [",".join(header)] + [",".join(f'"{r[h]}"' for h in header) for r in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def full_rows():
    return [gt_row(c.id, presence="not_presented", printed_figure="") for c in PLAN.headline]


def test_a_complete_ground_truth_loads(tmp_path):
    truths = score.load_ground_truth(write_csv(tmp_path / "gt.csv", HEADER, full_rows()), PLAN)
    assert len(truths) == 144


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda rows: rows[:-1], "have no row"),
        (lambda rows: rows + [gt_row("chevron:revenue:FY0")], "more than once"),
        (lambda rows: rows + [dict(gt_row("chevron:revenue:FY0"), cell_id="apple:revenue:FY0", company_key="apple")], "outside the 144"),
        (lambda rows: [dict(rows[0], cik="1")] + rows[1:], "cik does not match"),
        (lambda rows: [dict(rows[0], presence="blank")] + rows[1:], "presence must be one of"),
        (lambda rows: [dict(rows[0], metric="capex")] + rows[1:], "must match the cell id"),
    ],
)
def test_ground_truth_errors(tmp_path, change, message):
    with pytest.raises(score.InputError, match=message):
        score.load_ground_truth(write_csv(tmp_path / "gt.csv", HEADER, change(full_rows())), PLAN)


def test_the_ground_truth_header_must_be_the_frozen_template_header(tmp_path):
    with pytest.raises(score.InputError, match="header must be exactly"):
        score.load_ground_truth(write_csv(tmp_path / "gt.csv", HEADER[:-1], [{h: "" for h in HEADER}]), PLAN)


def fy0_rows(**overrides):
    rows = [{"company_key": k, "fy0": "2025", "fy0_source": "dei"} for k in sorted({c.company for c in PLAN.headline})]
    return [dict(r, **overrides.get(r["company_key"], {})) for r in rows]


def test_fy0_loads_one_year_per_company(tmp_path):
    fy0 = score.load_fy0(write_csv(tmp_path / "fy0.csv", score.FY0_HEADER, fy0_rows(target={"fy0": "2024"})), PLAN)
    assert fy0["target"] == 2024 and len(fy0) == 9


@pytest.mark.parametrize(
    "rows, message",
    [
        (fy0_rows()[:-1], "one row is needed"),
        (fy0_rows(target={"fy0": "24"}), "four-digit"),
        (fy0_rows(target={"fy0_source": "guess"}), "fy0_source"),
        (fy0_rows() + [{"company_key": "apple", "fy0": "2025", "fy0_source": "dei"}], "unexpected or repeated"),
    ],
)
def test_fy0_errors(tmp_path, rows, message):
    with pytest.raises(score.InputError, match=message):
        score.load_fy0(write_csv(tmp_path / "fy0.csv", score.FY0_HEADER, rows), PLAN)


def test_fym4_cells_use_fy0_minus_four():
    t = truth("chevron:revenue:FYm4", period_end="2021-12-31")
    r = score.classify(t, 2025 - 4, series(fra_value(year=2021, end="2021-12-31", start="2021-01-01")), snapshot(), PLAN, None)
    assert r.summary == "CORRECT"


@pytest.mark.parametrize(
    "row, message",
    [
        ({"d": "D_EQUIVALENT", "misfit_subtype": "", "reason": ""}, "written reason"),
        ({"d": "D_MISFIT", "misfit_subtype": "weird", "reason": ""}, "misfit_subtype"),
        ({"d": "D_FIT", "misfit_subtype": "", "reason": "x"}, "D_EQUIVALENT or D_MISFIT"),
    ],
)
def test_judgment_errors(tmp_path, row, message):
    path = write_csv(tmp_path / "j.csv", score.JUDGMENT_HEADER, [dict(row, cell_id="chevron:revenue:FY0")])
    with pytest.raises(score.InputError, match=message):
        score.load_judgments(path, PLAN)


def test_adjudication_requires_reason_and_evidence(tmp_path):
    header = HEADER + score.ADJUDICATION_EXTRA
    row = dict(gt_row(), reason="re-read the face statement", evidence="")
    with pytest.raises(score.InputError, match="reason and evidence"):
        score.load_adjudication(write_csv(tmp_path / "a.csv", header, [row]), PLAN)
    row["evidence"] = "10-K p. 54, consolidated statement of income"
    adjudicated = score.load_adjudication(write_csv(tmp_path / "a.csv", header, [row]), PLAN)
    assert adjudicated["chevron:revenue:FY0"][0].adjudicated is True


# -- Shell negative control (D5, C5) -----------------------------------------------------

SHELL_RAW_FACTS = {"cik": 1306965, "entityName": "Shell plc",
                   "facts": {"ifrs-full": {"Revenue": {"units": {"USD": [{"end": "2025-12-31", "val": 1, "fp": "FY"}]}}}}}


def shell_inputs(facts=None, *, status=200, name="Shell plc", reported=()):
    import json

    raw = json.dumps(facts or SHELL_RAW_FACTS).encode("utf-8")
    record = {"key": "shell", "cik": 1306965, "url": "https://data.sec.gov/api/xbrl/companyfacts/CIK0001306965.json",
              "http_status": status, "entity_name": name, "raw_body_sha256": score.seal.sha256_hex(raw)}
    metrics = {c.metric: {"status": "not_reported", "values": []} for c in PLAN.shell}
    for metric in reported:
        metrics[metric] = {"status": "ok", "values": [fra_value()]}
    return record, raw, {"metrics": metrics}


def test_shell_ok_when_every_check_passes():
    result = score.negative_control(PLAN, *shell_inputs())
    assert result["verdict"] == "OUT_OF_SCOPE_OK" and all(result["checks"].values())
    assert set(result["cells"].values()) == {"OUT_OF_SCOPE_OK"} and len(result["cells"]) == 13


def test_shell_fail_when_fra_gives_a_figure():
    result = score.negative_control(PLAN, *shell_inputs(reported=["revenue"]))
    assert result["verdict"] == "OUT_OF_SCOPE_FAIL"
    assert result["cells"]["shell:revenue:FY0"] == "OUT_OF_SCOPE_FAIL"
    assert result["cells"]["shell:net_income:FY0"] == "OUT_OF_SCOPE_OK"


def test_shell_fail_when_us_gaap_annual_usd_facts_exist_under_a_candidate_tag():
    facts = {"entityName": "Shell plc", "facts": {**SHELL_RAW_FACTS["facts"],
             "us-gaap": {"Assets": {"units": {"USD": [{"end": "2025-12-31", "val": 1, "fp": "FY"}]}}}}}
    result = score.negative_control(PLAN, *shell_inputs(facts))
    assert result["verdict"] == "OUT_OF_SCOPE_FAIL"
    assert result["checks"]["no_us_gaap_usd_annual_facts_under_any_candidate_tag"] is False


@pytest.mark.parametrize(
    "kwargs, facts",
    [({"status": 503}, None), ({"name": "Shell Synthetic"}, None),
     ({}, {"entityName": "Shell plc", "facts": {"ifrs-full": {}}})],
)
def test_shell_inconclusive_when_http_name_or_ifrs_checks_fail(kwargs, facts):
    result = score.negative_control(PLAN, *shell_inputs(facts, **kwargs))
    assert result["verdict"] == "OUT_OF_SCOPE_INCONCLUSIVE"
    assert set(result["cells"].values()) == {"OUT_OF_SCOPE_INCONCLUSIVE"}


def test_shell_inconclusive_when_not_collected():
    assert score.negative_control(PLAN, None, None, None)["verdict"] == "OUT_OF_SCOPE_INCONCLUSIVE"
