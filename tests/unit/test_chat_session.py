"""Phase 2.5, Step 2: session limits and the comparison-word check (ADR-0009, Decisions 5 and 6).

The limits are on *estimated* cost, at list prices. They are checked before a turn starts;
inside a turn the existing runtime check runs before every model call.
"""

import pytest

from fra.agent.chat import (
    MAX_SESSION_TURNS,
    MIN_TURN_BUDGET_USD,
    SESSION_BUDGET_USD,
    ChatSession,
    ContextCompany,
    TurnContext,
    mentions_comparison,
)


def test_the_approved_limits():
    assert (MAX_SESSION_TURNS, SESSION_BUDGET_USD, MIN_TURN_BUDGET_USD) == (20, 0.10, 0.005)


@pytest.mark.parametrize(("spent", "per_run", "expected"), [
    (0.0, 0.10, 0.10),       # a fresh session: the per-run limit
    (0.0, 0.05, 0.05),       # a lower configured per-run limit wins
    (0.07, 0.10, 0.03),      # later: what is left of the session budget
    (0.095, 0.10, 0.005),
])
def test_the_turn_limit_is_the_smaller_of_the_two(spent, per_run, expected):
    assert ChatSession(spent_usd=spent).turn_limit(per_run) == pytest.approx(expected)


def test_a_turn_may_start_until_the_turn_limit():
    assert ChatSession(turns=MAX_SESSION_TURNS - 1).refusal() is None
    refusal = ChatSession(turns=MAX_SESSION_TURNS).refusal()
    assert refusal is not None and "20 of 20" in refusal


def test_a_turn_needs_the_minimum_of_the_session_budget():
    assert ChatSession(spent_usd=SESSION_BUDGET_USD - MIN_TURN_BUDGET_USD).refusal() is None
    refusal = ChatSession(spent_usd=SESSION_BUDGET_USD - MIN_TURN_BUDGET_USD + 0.0001).refusal()
    assert refusal is not None
    assert "estimated cost" in refusal and "session budget" in refusal


def test_refusal_wording_never_claims_a_bill():
    for session in (ChatSession(turns=MAX_SESSION_TURNS), ChatSession(spent_usd=0.099)):
        text = session.refusal().lower()
        assert "charged" not in text and "billed" not in text


def test_reset_clears_the_context_but_not_the_limits():
    context = TurnContext(companies=[ContextCompany(company_id="1", name="Example Corp", ticker="EXMP")])
    session = ChatSession(context=context, turns=4, spent_usd=0.012)
    session.reset()
    assert session.context is None
    assert (session.turns, session.spent_usd) == (4, 0.012)


@pytest.mark.parametrize("text", [
    "Compare it with Microsoft", "How does it compare to Tesla?", "Apple vs Microsoft", "Apple vs. Microsoft",
    "Apple versus Microsoft", "Show both companies", "Was its margin higher than Acme's?",
    "relative to Acme", "against Acme", "Compare com a Tesla", "Comparar com a Microsoft",
    "comparação entre as duas", "e em relação à Acme?", "ambas as empresas", "maior do que a Acme",
])
def test_comparison_wording_is_recognised(text):
    assert mentions_comparison(text)


@pytest.mark.parametrize("text", [
    "And Tesla?", "What about Microsoft's revenue?", "E a Tesla?", "Net margin for Acme United",
    "bothered", "comparable stores", "contraband",          # word boundaries, not substrings
])
def test_other_wording_is_not_a_comparison(text):
    assert not mentions_comparison(text)
