from fra.data.edgar.concepts import US_GAAP_CANDIDATES
from fra.data.edgar.tickers import resolve
from fra.data.provider import METRICS


def test_exact_ticker(tickers_json):
    r = resolve("aapl", tickers_json)
    assert r.status == "found" and r.company.source_company_id == "0000320193"


def test_name_match_ignores_suffixes_and_prefers_exact(tickers_json):
    r = resolve("Apple", tickers_json)  # must not be confused with Apple Hospitality REIT
    assert r.status == "found" and r.company.name == "Apple Inc."


def test_one_company_with_two_tickers(tickers_json):
    r = resolve("Alphabet", tickers_json)
    assert r.status == "found"
    assert set(r.company.tickers) == {"GOOGL", "GOOG"}


def test_ticker_with_dot(tickers_json):
    assert resolve("BRK.B", tickers_json).status == "found"


def test_ambiguous_name(tickers_json):
    r = resolve("Acme", tickers_json)
    assert r.status == "ambiguous" and len(r.candidates) == 2


def test_not_found(tickers_json):
    assert resolve("XYZQ", tickers_json).status == "not_found"


def test_every_metric_has_an_edgar_mapping():
    assert set(METRICS) == set(US_GAAP_CANDIDATES)
