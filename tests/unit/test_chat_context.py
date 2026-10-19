"""Phase 2.5, stage 1: what a chat turn leaves for the next, and the exact text the loop receives.

These are deterministic rules (ADR-0009, Decisions 1, 3, 5). They test what code offers the
model, not what the model does with it: that is measured in the live probe.
"""

import re

import pytest

from fra.agent.chat import (
    ContextCompany,
    PendingClarification,
    TurnContext,
    compose,
    context_usage,
    turn_context,
)
from fra.agent.schemas import MAX_COMPANIES, CompanyData, ResearchData, ResearchPlan
from fra.data.provider import Company

APPLE = Company(source="sec_edgar", source_company_id="0000320193", name="Apple Inc.", tickers=["AAPL"])
MSFT = Company(source="sec_edgar", source_company_id="0000789019", name="MICROSOFT CORP", tickers=["MSFT", "MSFT2"])
TSLA = Company(source="sec_edgar", source_company_id="0001318605", name="Tesla, Inc.", tickers=["TSLA"])
NOTICK = Company(source="sec_edgar", source_company_id="0000000042", name="Private Example Corp", tickers=[])
JNJ = ContextCompany(company_id="0000200406", name="JOHNSON & JOHNSON", ticker="JNJ")
JCI = ContextCompany(company_id="0000833444", name="Johnson Controls International plc", ticker="JCI")


def company_data(company: Company, years: list[int]) -> CompanyData:
    return CompanyData(company=company, fiscal_years=years, metrics={}, formulas={})


def research_data(*companies: CompanyData) -> ResearchData:
    return ResearchData(resolutions=[], companies=list(companies), sources={}, source_facts={}, limitations=[])


def plan(metrics=("revenue",), formulas=("net_margin",)) -> ResearchPlan:
    return ResearchPlan(interpretation="x", companies=[], metrics=list(metrics), formulas=list(formulas),
                        num_years=5, fiscal_years=[], is_advice_request=False)


def apple_context() -> TurnContext:
    return turn_context(plan(), research_data(company_data(APPLE, [2023, 2024, 2025])))


def digits_outside_years(text: str, years: list[int]) -> list[str]:
    for year in years:
        text = text.replace(str(year), "")
    return re.findall(r"\d", text)


# ----------------------------------------------------------------------------------------
# turn_context: what a finished turn leaves behind
# ----------------------------------------------------------------------------------------

def test_turn_context_takes_companies_from_the_data_and_names_from_the_plan():
    data = research_data(company_data(APPLE, [2024, 2025]), company_data(MSFT, [2023, 2024]))
    context = turn_context(plan(metrics=["revenue", "net_income"], formulas=["net_margin"]), data)

    assert context == TurnContext(
        companies=[ContextCompany(company_id="0000320193", name="Apple Inc.", ticker="AAPL"),
                   ContextCompany(company_id="0000789019", name="MICROSOFT CORP", ticker="MSFT")],
        metrics=["revenue", "net_income"], formulas=["net_margin"], fiscal_years=[2023, 2024, 2025])


def test_turn_context_is_none_when_no_company_has_data():
    assert turn_context(plan(), research_data()) is None


def test_a_company_without_ticker_is_carried_by_name_only():
    context = turn_context(plan(), research_data(company_data(NOTICK, [2024])))
    assert context.companies[0].ticker is None
    assert "Private Example Corp\n" in compose("And its margin?", context=context)


def test_turn_context_never_carries_more_than_the_company_limit():
    extra = [Company(source="sec_edgar", source_company_id=f"{i:010d}", name=f"Company {chr(65 + i)}")
             for i in range(MAX_COMPANIES + 2)]
    context = turn_context(plan(), research_data(*(company_data(c, [2024]) for c in extra)))
    assert len(context.companies) == MAX_COMPANIES


def test_the_context_has_no_field_for_earlier_question_text():
    # ADR-0009 Decision 1: the previous question is not carried verbatim.
    assert set(TurnContext.model_fields) == {"companies", "metrics", "formulas", "fiscal_years"}


def test_context_types_round_trip_through_json():
    pending = PendingClarification(original_question="How did Johnson's revenue evolve?",
                                   asked="Which Johnson do you mean?", candidates=[JNJ, JCI],
                                   context=apple_context(), attempts=1)
    assert PendingClarification.model_validate_json(pending.model_dump_json()) == pending


# ----------------------------------------------------------------------------------------
# compose: the exact text the loop receives
# ----------------------------------------------------------------------------------------

def test_without_context_or_pending_the_input_is_sent_unchanged():
    # Exactly what `fra ask --mode agent` sends today.
    assert compose("How did Apple's revenue evolve?") == "How did Apple's revenue evolve?"


def test_the_context_block_is_exactly_this_text():
    # Pins what reaches the model: a change here is a change in model input and needs review.
    assert compose("And its free cash flow?", context=apple_context()) == (
        "[Conversation context, supplied by the research tool from the previous question. "
        "It is not part of the user's question and contains no financial data.]\n"
        "- Use it only if the user's question refers to it (for example \"it\", \"the same company\", "
        "or no company named).\n"
        "- A company named in the user's question takes precedence: do not add the companies below "
        "unless the user's question asks to compare with them or relate to them.\n"
        "- Resolve every company you use with resolve_company, as usual.\n"
        "Companies researched in the previous question: Apple Inc. (AAPL)\n"
        "Metrics shown then: revenue\n"
        "Indicators shown then: net_margin\n"
        "Fiscal years shown then: 2023, 2024, 2025\n"
        "[Current question from the user]\n"
        "And its free cash flow?"
    )


def test_the_context_block_holds_no_identifier_and_no_figure_other_than_fiscal_years():
    context = turn_context(plan(), research_data(company_data(APPLE, [2024]), company_data(MSFT, [2025])))
    text = compose("Compare them.", context=context)
    assert "0000320193" not in text and "0000789019" not in text
    assert digits_outside_years(text, context.fiscal_years) == []


def test_empty_metric_or_indicator_lists_are_left_out():
    context = turn_context(plan(metrics=[], formulas=["net_margin"]), research_data(company_data(APPLE, [2024])))
    text = compose("And its margin?", context=context)
    assert "Metrics shown then" not in text
    assert "Indicators shown then: net_margin" in text


def test_the_user_text_appears_once_after_the_marker():
    question = "And its net margin?"
    text = compose(question, context=apple_context())
    assert text.count(question) == 1
    assert text.endswith("[Current question from the user]\n" + question)


def test_compose_refuses_an_empty_input():
    with pytest.raises(ValueError):
        compose("   ", context=apple_context())


def test_compose_is_deterministic():
    assert compose("Same for 2022?", context=apple_context()) == compose("Same for 2022?", context=apple_context())


# ----------------------------------------------------------------------------------------
# compose with a pending clarification
# ----------------------------------------------------------------------------------------

def johnson_pending(**fields) -> PendingClarification:
    return PendingClarification(original_question="How did Johnson's revenue evolve over the last 5 years?",
                                asked="Which Johnson do you mean?", candidates=[JNJ, JCI], **fields)


def test_a_reply_to_a_clarification_is_exactly_this_text():
    assert compose("the pharma one", pending=johnson_pending()) == (
        "[Pending clarification, supplied by the research tool. It is not part of the user's reply.]\n"
        "The user's original question: How did Johnson's revenue evolve over the last 5 years?\n"
        "The research tool asked the user: Which Johnson do you mean?\n"
        "Candidates the data source listed: JOHNSON & JOHNSON (JNJ); Johnson Controls International plc (JCI)\n"
        "- Treat the reply below as the user's answer and research the original question.\n"
        "- Resolve a candidate only if the reply identifies it. If it does not, call ask_clarification again.\n"
        "[The user's reply]\n"
        "the pharma one"
    )


def test_a_pending_clarification_without_candidates_says_so():
    pending = PendingClarification(original_question="Which year had the largest decline in revenue?",
                                   asked="Which company do you mean?")
    assert "Candidates the data source listed: none" in compose("Apple", pending=pending)


def test_the_context_in_force_when_the_question_was_asked_is_kept_with_it():
    # "Compare it with Johnson" was asked while Apple was the context; the answer keeps that referent.
    pending = johnson_pending(context=apple_context())
    text = compose("JNJ", pending=pending)
    assert text.index("Companies researched in the previous question: Apple Inc. (AAPL)") \
        < text.index("[Pending clarification") < text.index("[The user's reply]\nJNJ")


def test_a_pending_clarification_wins_over_a_newer_context_argument():
    # While awaiting an answer, the context that counts is the one stored with the question.
    text = compose("JNJ", context=apple_context(), pending=johnson_pending())
    assert "Apple" not in text


def test_the_reply_may_name_none_of_the_candidates_and_is_still_sent_verbatim():
    # "The one that isn't J&J": whether this resolves anything is decided after the turn
    # (stage 3), by company ids, never by rewriting the reply.
    text = compose("the one that isn't J&J", pending=johnson_pending())
    assert text.endswith("[The user's reply]\nthe one that isn't J&J")


# ----------------------------------------------------------------------------------------
# context_usage: what code can see after a turn (ADR-0009 Decision 5)
# ----------------------------------------------------------------------------------------

def names(companies: list[ContextCompany]) -> list[str]:
    return [c.name for c in companies]


@pytest.mark.parametrize(("scenario", "reported", "used", "new"), [
    ("pronoun or same-company follow-up", [APPLE], ["Apple Inc."], []),
    ("new explicit company, context dropped", [TSLA], [], ["Tesla, Inc."]),
    ("comparison of old and new", [APPLE, MSFT], ["Apple Inc."], ["MICROSOFT CORP"]),
    ("unrelated question without data", [], [], []),
])
def test_context_usage_by_scenario(scenario, reported, used, new):
    usage = context_usage(apple_context(), research_data(*(company_data(c, [2024]) for c in reported)))
    assert names(usage.used) == used, scenario
    assert names(usage.new) == new, scenario


def test_context_usage_matches_by_company_id_not_by_name():
    renamed = Company(source="sec_edgar", source_company_id="0000320193", name="APPLE INC", tickers=["AAPL"])
    usage = context_usage(apple_context(), research_data(company_data(renamed, [2024])))
    assert names(usage.used) == ["Apple Inc."] and usage.new == []


def test_without_context_every_reported_company_is_new():
    usage = context_usage(None, research_data(company_data(TSLA, [2024])))
    assert usage.used == [] and names(usage.new) == ["Tesla, Inc."]
