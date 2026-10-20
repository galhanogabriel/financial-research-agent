"""Phase 2.5, Step 3: the clarification state machine's deterministic parts (ADR-0009, Decision 4).

Everything here is decided from company ids, resolution records and the reply text. No model
judgement is tested: what the model does with a reply is measured in the live probe.
"""

import pytest

from fra.agent.chat import (
    MAX_CLARIFICATION_ATTEMPTS,
    ChatSession,
    ContextCompany,
    PendingClarification,
    TurnContext,
    ambiguous_candidates,
    classify_answer,
    is_independent_request,
    mentions_financial_term,
)
from fra.agent.schemas import CompanyData, ResearchData
from fra.data.provider import Company, CompanyResolution

ACU = Company(source="sec_edgar", source_company_id="0000000111", name="Acme United Corp", tickers=["ACU"])
ACMX = Company(source="sec_edgar", source_company_id="0000000222", name="Acme Widgets Holdings Inc",
               tickers=["ACMX"])
PFE = Company(source="sec_edgar", source_company_id="0000078003", name="Pfizer Inc.", tickers=["PFE"])
EXMP = Company(source="sec_edgar", source_company_id="0001234567", name="Example Corp", tickers=["EXMP"])
JNJ = Company(source="sec_edgar", source_company_id="0000200406", name="JOHNSON & JOHNSON", tickers=["JNJ"])
JCI = Company(source="sec_edgar", source_company_id="0000833444", name="Johnson Controls International plc",
              tickers=["JCI"])


def cc(company: Company) -> ContextCompany:
    return ContextCompany(company_id=company.source_company_id, name=company.name,
                          ticker=company.tickers[0] if company.tickers else None)


def found(query: str, company: Company) -> CompanyResolution:
    return CompanyResolution(query=query, status="found", company=company)


def ambiguous(query: str, *candidates: Company) -> CompanyResolution:
    return CompanyResolution(query=query, status="ambiguous", candidates=list(candidates))


def data(*companies: Company, resolutions=()) -> ResearchData:
    return ResearchData(resolutions=list(resolutions),
                        companies=[CompanyData(company=c, fiscal_years=[2024], metrics={}, formulas={})
                                   for c in companies],
                        sources={}, source_facts={}, limitations=[])


def acme_pending(**fields) -> PendingClarification:
    base = {"original_question": "How did Acme's revenue evolve?", "asked": "Which Acme do you mean?",
            "candidates": [cc(ACU), cc(ACMX)]}
    return PendingClarification(**{**base, **fields})


# --- candidates and vocabulary ----------------------------------------------------------------

def test_ambiguous_candidates_come_from_ambiguous_resolutions_only_without_duplicates():
    d = data(resolutions=[ambiguous("Acme", ACU, ACMX), found("EXMP", EXMP), ambiguous("acme", ACMX, ACU),
                          CompanyResolution(query="XYZQ", status="not_found")])
    assert ambiguous_candidates(d) == [cc(ACU), cc(ACMX)]


@pytest.mark.parametrize("text", ["Pfizer revenue?", "net margin please", "free cash flow", "ROE", "capex",
                                  "receita da Pfizer", "margem líquida", "lucro", "fluxo de caixa livre",
                                  "How profitable? earnings and sales", "Debt to equity"])
def test_financial_terms_are_recognised(text):
    assert mentions_financial_term(text)


@pytest.mark.parametrize("text", ["JNJ", "the pharma one", "the one that isn't J&J", "Pfizer?", "yes, that one",
                                  "salesforce", "marginal", "o segundo"])
def test_other_text_has_no_financial_term(text):
    assert not mentions_financial_term(text)


# --- independent request: named non-candidate company + financial term + actual data ---------

CANDIDATES = {ACU.source_company_id, ACMX.source_company_id}


@pytest.mark.parametrize(("reply", "d", "expected"), [
    # Short, but the company is named by the user and was found, and its data came back.
    ("Pfizer revenue?", data(PFE, resolutions=[found("Pfizer", PFE)]), True),
    ("PFE revenue", data(PFE, resolutions=[found("Pfizer Inc", PFE)]), True),             # by ticker
    ("receita da Pfizer", data(PFE, resolutions=[found("Pfizer", PFE)]), True),
    # Not independent.
    ("Pfizer?", data(PFE, resolutions=[found("Pfizer", PFE)]), False),                    # no financial term
    ("revenue of the other one", data(PFE, resolutions=[found("Pfizer", PFE)]), False),   # company not named
    ("the one that isn't J&J", data(JNJ, resolutions=[found("J&J", JNJ)]), False),
    ("JNJ", data(JNJ, resolutions=[found("JNJ", JNJ)]), False),
    ("Pfizer revenue?", data(resolutions=[found("Pfizer", PFE)]), False),                 # found, but no data
    ("Pfizer revenue?", data(PFE, EXMP, resolutions=[found("Pfizer", PFE), found("EXMP", EXMP)]), False),  # one unnamed
    ("Acme United revenue", data(ACU, resolutions=[found("Acme United", ACU)]), False),   # a candidate
])
def test_independent_request(reply, d, expected):
    assert is_independent_request(reply, d, CANDIDATES) is expected


def test_a_query_matches_as_a_whole_word_only():
    d = data(PFE, resolutions=[found("PF", PFE)])
    assert not is_independent_request("PFIZER-like revenue", d, CANDIDATES)


# --- classify_answer --------------------------------------------------------------------------

@pytest.mark.parametrize(("ending", "d", "reply", "expected"), [
    # T3: a candidate's data, whatever else (completion is judged after the report, in run_turn).
    ("finished", data(ACU, resolutions=[found("ACU", ACU)]), "ACU", "T3"),
    ("text", data(ACU, resolutions=[found("ACU", ACU)]), "ACU", "T3"),
    ("finished", data(ACU, EXMP, resolutions=[found("ACU", ACU), found("EXMP", EXMP)]), "ACU and EXMP", "T3"),
    # T4: asked again with overlapping candidates.
    ("clarification", data(resolutions=[ambiguous("Acme", ACU, ACMX)]), "the big one", "T4"),
    ("clarification", data(), "hmm", "T4"),                                              # no new candidates
    # T6b: a new ambiguity, disjoint candidates.
    ("clarification", data(resolutions=[ambiguous("Johnson", JNJ, JCI)]), "and Johnson?", "T6b"),
    # T6: a named non-candidate with a financial term, and its data.
    ("finished", data(PFE, resolutions=[found("Pfizer", PFE)]), "Pfizer revenue?", "T6"),
    # T5: everything else.
    ("finished", data(EXMP, resolutions=[found("EXMP", EXMP)]), "the one that isn't ACU", "T5"),
    ("finished", data(resolutions=[CompanyResolution(query="XYZQ", status="not_found")]), "XYZQ", "T5"),
    ("stalled", data(), "?", "T5"),
    ("finished", data(PFE, resolutions=[found("Pfizer", PFE)]), "Pfizer?", "T5"),
])
def test_classify_answer(ending, d, reply, expected):
    assert classify_answer(acme_pending(), ending=ending, data=d, reply=reply) == expected


def test_without_candidates_any_company_data_resolves():
    pending = PendingClarification(original_question="Which year had the largest decline in revenue?",
                                   asked="Which company do you mean?")
    assert classify_answer(pending, ending="finished", data=data(EXMP, resolutions=[found("EXMP", EXMP)]),
                           reply="EXMP") == "T3"
    assert classify_answer(pending, ending="clarification", data=data(resolutions=[ambiguous("Acme", ACU, ACMX)]),
                           reply="Acme") == "T4"


# --- the session's pending and parked slots ---------------------------------------------------

def test_the_attempt_limit():
    assert MAX_CLARIFICATION_ATTEMPTS == 3


def test_park_replaces_an_older_parked_request_and_says_so():
    session = ChatSession()
    first, second = acme_pending(), acme_pending(original_question="Other?")
    assert session.park(first) is None
    assert session.park(second) == first
    assert session.parked == second


def test_cancel_parks_the_pending_request():
    session = ChatSession(pending=acme_pending(attempts=2))
    cancelled, replaced = session.cancel()
    assert session.pending is None and session.parked == cancelled and cancelled.attempts == 2
    assert replaced is None


def test_cancel_with_nothing_pending():
    assert ChatSession().cancel() == (None, None)


def test_resume_restores_the_parked_request_with_fresh_attempts():
    session = ChatSession(parked=acme_pending(attempts=3))
    assert session.resume() is None
    assert session.parked is None and session.pending == acme_pending(attempts=0)


def test_resume_is_refused_while_something_is_pending_or_nothing_is_parked():
    pending = ChatSession(pending=acme_pending(), parked=acme_pending(original_question="Other?"))
    assert "pending" in pending.resume() and pending.pending.original_question == "How did Acme's revenue evolve?"
    assert "Nothing is parked" in ChatSession().resume()


def test_reset_clears_context_pending_and_parked_but_not_the_limits():
    context = TurnContext(companies=[cc(EXMP)])
    session = ChatSession(context=context, pending=acme_pending(), parked=acme_pending(), turns=3, spent_usd=0.01)
    session.reset()
    assert (session.context, session.pending, session.parked) == (None, None, None)
    assert (session.turns, session.spent_usd) == (3, 0.01)


def test_unresolved_questions_lists_pending_then_parked():
    session = ChatSession(pending=acme_pending(), parked=acme_pending(original_question="Other?"))
    assert session.unresolved() == ["How did Acme's revenue evolve?", "Other?"]
    assert ChatSession().unresolved() == []
