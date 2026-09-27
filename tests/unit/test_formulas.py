import pytest

from fra.analysis.formulas import FORMULAS, compute, required_metrics
from fra.data.edgar.provider import extract_annual_metrics
from fra.data.provider import Company

COMPANY = Company(source="sec_edgar", source_company_id="0001234567", name="Example Corp")


@pytest.fixture
def metrics(example_companyfacts):
    names = sorted(required_metrics(list(FORMULAS)))
    return extract_annual_metrics(example_companyfacts, COMPANY, names)


def value(series, fy):
    return next(v for v in series.values if v.fiscal_year == fy)


def test_net_margin(metrics):
    v = value(compute("net_margin", metrics, [2024]), 2024)
    assert v.status == "ok"
    assert v.value == pytest.approx(270 / 1800)
    assert [i.metric for i in v.inputs] == ["net_income", "revenue"]


def test_growth_uses_previous_year_and_restated_value(metrics):
    v = value(compute("revenue_growth_yoy", metrics, [2024]), 2024)
    assert v.value == pytest.approx(1800 / 1450 - 1)  # FY2023 as restated, not 1,500
    assert [i.fiscal_year for i in v.inputs] == [2024, 2023]


def test_missing_input_is_explicit(metrics):
    v = value(compute("gross_margin", metrics, [2024]), 2024)
    assert v.status == "missing_input" and v.value is None
    assert "gross_profit FY2024" in v.note


def test_free_cash_flow(metrics):
    v = value(compute("free_cash_flow", metrics, [2024]), 2024)
    assert v.value == pytest.approx((400 - 100) * 1_000_000)


def test_current_ratio_and_roe(metrics):
    assert value(compute("current_ratio", metrics, [2024]), 2024).value == pytest.approx(2.0)
    assert value(compute("roe", metrics, [2024]), 2024).value == pytest.approx(270 / 2500)


def test_negative_equity_is_not_meaningful(metrics):
    metrics["stockholders_equity"].values[-1].value = -100.0
    v = value(compute("roe", metrics, [2024]), 2024)
    assert v.status == "not_meaningful" and v.value is None


def test_every_formula_has_both_languages():
    for f in FORMULAS.values():
        assert f.label_en and f.label_pt and f.definition_en and f.definition_pt
