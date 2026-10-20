"""`fra chat` (Phase 2.5): follow-up questions through structured context (ADR-0009).

A chat turn is an ordinary agent run. What makes it a follow-up is only the text the loop
receives: code composes it from the user's input and a short context block built from the
previous turn's *data*, never from anything a model wrote. Earlier assistant and tool
messages are never replayed, so no provider data (Gemini's thought signatures) has to
survive between turns.

    previous turn's (plan, data) --turn_context--> TurnContext   (names, tickers, metric names, years)
    TurnContext + user input      --compose------> the loop's question

Step 1 added the pure parts (types, `turn_context`, `compose`, `context_usage`). Step 2 added
the session and its limits (`ChatSession`) and one turn (`run_turn`). Step 3 adds the
clarification state machine: IDLE or AWAITING an answer, one parked request, and the
transitions of ADR-0009 Decision 4, decided from company ids and the reply text only.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field

from fra.agent.schemas import MAX_COMPANIES, ResearchData, ResearchPlan
from fra.data.provider import Company

if TYPE_CHECKING:
    from fra.agent.loop import AgentResearch
    from fra.agent.workflow import RunResult

# Session limits (ADR-0009, Decision 6). On *estimated* cost at list prices: not a billing limit.
MAX_SESSION_TURNS = 20
SESSION_BUDGET_USD = 0.10
MIN_TURN_BUDGET_USD = 0.005     # about twice a measured agent turn; less would start a turn that cannot finish

# Words that ask to compare or relate companies (en, pt). Used only to flag a turn for review,
# never to decide which companies a question means (ADR-0009, Decision 5).
_COMPARISON = re.compile(
    r"\b(compare|compared|comparing|comparison|versus|vs|against|relative to|both|than|"
    r"comparar|comparado|comparada|comparação|comparacao|contra|em relação|em relacao|ambas|ambos|"
    r"do que|frente a)\b",
    re.IGNORECASE,
)

ContextUpdate = Literal["replaced", "cleared", "unchanged"]


class ContextCompany(BaseModel):
    """A company a later turn may refer to. `company_id` is for code only and is never sent."""

    company_id: str
    name: str
    ticker: str | None = None


class TurnContext(BaseModel):
    """What one completed turn leaves for the next. No question text, no figures (ADR-0009, Decision 1)."""

    companies: list[ContextCompany] = Field(min_length=1, max_length=MAX_COMPANIES)
    metrics: list[str] = Field(default_factory=list)
    formulas: list[str] = Field(default_factory=list)
    fiscal_years: list[int] = Field(default_factory=list)


class PendingClarification(BaseModel):
    """A research question waiting for the user's answer to the agent's clarification.

    `original_question` is never overwritten while the clarification is pending. `context` is
    the context in force when it was asked, so a question such as "compare it with Johnson"
    keeps its referent when the answer comes later.
    """

    original_question: str
    asked: str                                   # the agent's question, already checked for figures by the loop
    candidates: list[ContextCompany] = Field(default_factory=list)
    context: TurnContext | None = None
    attempts: int = 0


@dataclass(frozen=True)
class ContextUsage:
    """Which companies of a turn's data came from the context, and which are new (by company id)."""

    used: list[ContextCompany]
    new: list[ContextCompany]


def context_company(company: Company) -> ContextCompany:
    return ContextCompany(company_id=company.source_company_id, name=company.name,
                          ticker=company.tickers[0] if company.tickers else None)


def turn_context(plan: ResearchPlan, data: ResearchData) -> TurnContext | None:
    """The context a turn leaves: companies present in its data, what was shown for them, and the years.

    None when no company has data: nothing then refers back to this turn.
    """
    if not data.companies:
        return None
    years = sorted({year for company in data.companies for year in company.fiscal_years})
    return TurnContext(companies=[context_company(c.company) for c in data.companies[:MAX_COMPANIES]],
                       metrics=list(plan.metrics), formulas=list(plan.formulas), fiscal_years=years)


def compose(text: str, *, context: TurnContext | None = None, pending: PendingClarification | None = None) -> str:
    """The question the loop receives for this input.

    - No context and nothing pending: the input itself, exactly as `fra ask --mode agent` sends it.
    - Context: a labelled block, then the input.
    - A pending clarification: the context stored with it, the original question, the agent's
      question and the candidates, then the input as the user's reply. The `context` argument is
      ignored then: the context that counts is the one in force when the question was asked.
    """
    if not text.strip():
        raise ValueError("Nothing to research: the input is empty.")
    if pending is not None:
        lines = _context_lines(pending.context) if pending.context else []
        candidates = "; ".join(_label(c) for c in pending.candidates) or "none"
        return "\n".join([
            *lines,
            "[Pending clarification, supplied by the research tool. It is not part of the user's reply.]",
            f"The user's original question: {pending.original_question}",
            f"The research tool asked the user: {pending.asked}",
            f"Candidates the data source listed: {candidates}",
            "- Treat the reply below as the user's answer and research the original question.",
            "- Resolve a candidate only if the reply identifies it. If it does not, call ask_clarification again.",
            "[The user's reply]",
            text,
        ])
    if context is None:
        return text
    return "\n".join([*_context_lines(context), "[Current question from the user]", text])


def context_usage(context: TurnContext | None, data: ResearchData) -> ContextUsage:
    """Split the companies of a turn's data into carried ones and new ones.

    Code cannot tell from the wording which companies the user meant (ADR-0009, Decision 5);
    it can only report what the data contains, so a possible precedence failure is visible.
    """
    carried = {c.company_id: c for c in context.companies} if context else {}
    used, new = [], []
    for company in data.companies:
        company_id = company.company.source_company_id
        if company_id in carried:
            used.append(carried[company_id])
        else:
            new.append(context_company(company.company))
    return ContextUsage(used=used, new=new)


def _label(company: ContextCompany) -> str:
    return f"{company.name} ({company.ticker})" if company.ticker else company.name


def _context_lines(context: TurnContext) -> list[str]:
    lines = [
        "[Conversation context, supplied by the research tool from the previous question. "
        "It is not part of the user's question and contains no financial data.]",
        "- Use it only if the user's question refers to it (for example \"it\", \"the same company\", "
        "or no company named).",
        "- A company named in the user's question takes precedence: do not add the companies below "
        "unless the user's question asks to compare with them or relate to them.",
        "- Resolve every company you use with resolve_company, as usual.",
        "Companies researched in the previous question: " + "; ".join(_label(c) for c in context.companies),
    ]
    if context.metrics:
        lines.append("Metrics shown then: " + ", ".join(context.metrics))
    if context.formulas:
        lines.append("Indicators shown then: " + ", ".join(context.formulas))
    if context.fiscal_years:
        lines.append("Fiscal years shown then: " + ", ".join(str(y) for y in context.fiscal_years))
    return lines


def mentions_comparison(text: str) -> bool:
    """Whether the text uses comparison wording. An observation for review, not an interpretation."""
    return _COMPARISON.search(text) is not None



# ----------------------------------------------------------------------------------------
# Clarification answers (Step 3): deterministic rules only (ADR-0009, Decision 4)
# ----------------------------------------------------------------------------------------

MAX_CLARIFICATION_ATTEMPTS = 3

Transition = Literal["T3", "T3i", "T4", "T5", "T6", "T6b", "T8"]

# Financial terms: every metric and indicator label in both languages (the closed vocabularies
# the tools accept), their names, and a short fixed list of everyday synonyms.
_SYNONYMS = ("revenue", "revenues", "sales", "profit", "profits", "profitability", "profitable", "earnings",
             "income", "margin", "margins", "cash flow", "debt", "assets", "liabilities", "equity", "capex",
             "growth", "roe", "roa", "receita", "receitas", "faturamento", "vendas", "lucro", "lucros",
             "lucratividade", "margem", "margens", "fluxo de caixa", "dívida", "divida", "ativo", "ativos",
             "passivo", "passivos", "patrimônio", "patrimonio", "crescimento", "liquidez")


def _financial_terms() -> list[str]:
    from fra.analysis.formulas import FORMULAS
    from fra.data.provider import METRICS

    terms = set(_SYNONYMS)
    for item in [*METRICS.values(), *FORMULAS.values()]:
        terms.add(item.name.replace("_", " "))
        for label in (item.label_en, item.label_pt):
            main, _, rest = label.partition("(")
            terms.add(main.strip().lower())
            inner = rest.rstrip(")").strip().lower()
            if inner.isalpha():
                terms.add(inner)                         # "ROE", "capex"
    return sorted(terms, key=len, reverse=True)


_FINANCIAL = re.compile(r"(?<!\w)(" + "|".join(re.escape(t) for t in _financial_terms()) + r")(?!\w)",
                        re.IGNORECASE)


def mentions_financial_term(text: str) -> bool:
    return _FINANCIAL.search(text) is not None


def _names_in(text: str, phrase: str) -> bool:
    phrase = phrase.strip()
    return len(phrase) >= 2 and re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text, re.IGNORECASE) is not None


def ambiguous_candidates(data: ResearchData) -> list[ContextCompany]:
    """The companies the data source listed for ambiguous names in this turn, by id, in order."""
    seen: dict[str, ContextCompany] = {}
    for resolution in data.resolutions:
        if resolution.status == "ambiguous":
            for company in resolution.candidates:
                seen.setdefault(company.source_company_id, context_company(company))
    return list(seen.values())


def is_independent_request(reply: str, data: ResearchData, candidate_ids: set[str]) -> bool:
    """Whether a reply to a clarification is itself a research request about another company.

    All three must hold, so that short answers ("JNJ", "the pharma one", "the one that isn't
    J&J") stay attached to the pending question:
    1. the turn returned data, and only for companies that are not candidates;
    2. each of those companies is named in the reply: the query that found it in this turn,
       or its ticker, appears in the reply as whole words (no extra lookup);
    3. the reply names a financial metric or indicator.
    """
    reported = [c.company for c in data.companies]
    if not reported or any(c.source_company_id in candidate_ids for c in reported):
        return False
    for company in reported:
        queries = [r.query for r in data.resolutions
                   if r.status == "found" and r.company and r.company.source_company_id == company.source_company_id]
        if not any(_names_in(reply, phrase) for phrase in [*queries, *company.tickers]):
            return False
    return mentions_financial_term(reply)


def classify_answer(pending: PendingClarification, *, ending: str, data: ResearchData,
                    reply: str) -> Transition:
    """What a turn answering a pending clarification did. Known before the report is written.

    "T3" here means a candidate's data came back; whether the original request was completed
    is judged after the report (`run_turn` turns an incomplete T3 into "T3i").
    """
    old = {c.company_id for c in pending.candidates}
    if ending == "clarification":
        new = {c.company_id for c in ambiguous_candidates(data)}
        return "T6b" if old and new and not (old & new) else "T4"
    reported = {c.company.source_company_id for c in data.companies}
    if (reported & old) if old else reported:
        return "T3"
    if is_independent_request(reply, data, old):
        return "T6"
    return "T5"


# ----------------------------------------------------------------------------------------
# The session and one turn (Steps 2 and 3)
# ----------------------------------------------------------------------------------------

class TurnRefused(Exception):
    """A turn was not started: a session limit is reached. Nothing was sent anywhere."""


@dataclass
class ChatSession:
    """What a chat remembers between turns: the context, a pending and a parked clarification,
    and what the limits have used.

    `spent_usd` is the estimated cost of every model response received in the session,
    including those of failed and interrupted turns. `reset()` clears the context and the
    clarifications, never the limits.
    """

    context: TurnContext | None = None
    pending: PendingClarification | None = None      # set: the session is AWAITING an answer
    parked: PendingClarification | None = None       # one unresolved request set aside
    turns: int = 0
    spent_usd: float = 0.0
    budget_usd: float = SESSION_BUDGET_USD
    max_turns: int = MAX_SESSION_TURNS
    min_turn_usd: float = MIN_TURN_BUDGET_USD

    @property
    def remaining_usd(self) -> float:
        return max(0.0, self.budget_usd - self.spent_usd)

    def refusal(self) -> str | None:
        """Why no further turn may start, or None. Checked before anything is built or sent."""
        if self.turns >= self.max_turns:
            return f"Turn limit reached ({self.turns} of {self.max_turns}). Start a new session to continue."
        if self.remaining_usd < self.min_turn_usd - 1e-12:
            return (f"Session budget reached: estimated cost recorded ${self.spent_usd:.4f} of the "
                    f"${self.budget_usd:.2f} session budget, and a turn needs at least ${self.min_turn_usd:.3f} "
                    "of it. Start a new session to continue.")
        return None

    def turn_limit(self, per_run_usd: float) -> float:
        """The run's budget: the configured per-run limit or what is left of the session, whichever is smaller."""
        return min(per_run_usd, self.remaining_usd)

    def reset(self) -> None:
        self.context = self.pending = self.parked = None

    def park(self, request: PendingClarification) -> PendingClarification | None:
        """Set a request aside. Returns the older parked request it replaces, if any."""
        replaced, self.parked = self.parked, request
        return replaced

    def cancel(self) -> tuple[PendingClarification | None, PendingClarification | None]:
        """T1: park the pending request. Returns (cancelled, replaced parked request)."""
        if self.pending is None:
            return None, None
        cancelled, self.pending = self.pending, None
        return cancelled, self.park(cancelled)

    def resume(self) -> str | None:
        """Make the parked request pending again, with fresh attempts. Returns why not, or None."""
        if self.pending is not None:
            return "A clarification is pending: answer it, or /cancel it first."
        if self.parked is None:
            return "Nothing is parked."
        self.pending, self.parked = self.parked.model_copy(update={"attempts": 0}), None
        return None

    def unresolved(self) -> list[str]:
        """The original questions still waiting: pending first, then parked."""
        return [p.original_question for p in (self.pending, self.parked) if p is not None]


@dataclass
class TurnOutcome:
    result: RunResult | None        # None for T5: no report was written
    composed: str
    ending: str
    usage: ContextUsage
    precedence_review: bool         # carried and new companies together, without comparison wording
    context_update: ContextUpdate
    transition: Transition | None = None              # None for a turn that was not an answer
    replaced_parked: PendingClarification | None = None   # an older parked request this turn replaced


def run_turn(session: ChatSession, research: AgentResearch, text: str) -> TurnOutcome:
    """One chat turn: an ordinary agent run, with the composed text for the loop only.

    The loop (and the classification call) get the composed text; the writer, the page and
    `report.json` get the user's own words, or for an answer to a clarification the original
    research question (ADR-0009, Decision 3). Whatever happens, the run's estimated cost is
    added to the session once, from its trace. The session changes only after the turn ended
    without an error; an error leaves it exactly as it was (T7).
    """
    refusal = session.refusal()
    if refusal:
        raise TurnRefused(refusal)
    pending = session.pending
    offered = pending.context if pending else session.context
    composed = compose(text, context=session.context, pending=pending)
    session.turns += 1
    trace = research.trace
    chat = {"turn": session.turns, "composed": composed, "context_offered": offered is not None}
    saved = {"turn": session.turns, "original": text, "composed": composed,
             "context_offered": offered.model_dump() if offered else None}
    if pending:
        chat["reply"] = text
        saved["pending"] = pending.model_dump()
    question = pending.original_question if pending else text
    transition: Transition | None = None
    result = None
    try:
        # The fields of ResearchWorkflow.run()'s run_start, plus what makes it a chat turn.
        trace.event({"event": "run_start", "question": question, "lang": research.lang, "model": research.llm.model,
                     "provider": research.provider.name, "mode": research.mode, "chat": chat})
        trace.save("context.json", json.dumps(saved, indent=2, ensure_ascii=False))
        plan, data = research.research(composed)
        ending = research.outcome.ending
        if pending:
            transition = classify_answer(pending, ending=ending, data=data, reply=text)
            if transition in ("T6", "T6b"):
                question = text                     # a new question: the page shows the reply itself
        if transition == "T5":
            # Intentionally no writer and no page: the reply did not answer the question.
            trace.event({"event": "run_end", "llm_calls": trace.llm_calls, "input_tokens": trace.input_tokens,
                         "output_tokens": trace.output_tokens,
                         "cost_usd": trace.cost_usd if trace.cost_known else None, "validation_ok": None,
                         "ended": "clarification_needed"})
        else:
            result = research.report(question, plan, data)
    finally:
        session.spent_usd += trace.cost_usd      # every response that came back, once; none in flight

    # From here on nothing can fail: the session changes only for a turn that ended normally.
    completed = ending == "finished" and result is not None and result.validation is not None and result.validation.ok
    update: ContextUpdate = "unchanged"
    if transition is None or transition in ("T3", "T6"):
        if completed:
            session.context, update = turn_context(plan, data), "replaced"
        elif ending == "finished" and not data.companies:
            session.context, update = None, "cleared"
    replaced = None
    if transition is None and ending == "clarification":
        session.pending = PendingClarification(original_question=text, asked=research.outcome.clarification,
                                               candidates=ambiguous_candidates(data), context=session.context)
    elif transition == "T3" and not completed:
        transition = "T3i"                          # a candidate identified, the request not completed
    if transition == "T3":
        session.pending = None
    elif transition == "T6":
        session.pending, replaced = None, session.park(pending)
    elif transition == "T6b":
        replaced = session.park(pending)
        session.pending = PendingClarification(original_question=text, asked=research.outcome.clarification,
                                               candidates=ambiguous_candidates(data), context=session.context)
    elif transition in ("T3i", "T4", "T5"):
        update_fields: dict = {"attempts": pending.attempts + 1}
        if transition == "T4":
            update_fields["asked"] = research.outcome.clarification
            update_fields["candidates"] = ambiguous_candidates(data) or pending.candidates
        session.pending = pending.model_copy(update=update_fields)
        if session.pending.attempts >= MAX_CLARIFICATION_ATTEMPTS:
            transition = "T8"
            session.pending, replaced = None, session.park(session.pending)

    usage = context_usage(offered, data)
    review = bool(usage.used and usage.new and not mentions_comparison(text))
    trace.event({"event": "chat_turn", "used": [c.name for c in usage.used], "new": [c.name for c in usage.new],
                 "precedence_review": review, "context_update": update, "transition": transition,
                 "state": "AWAITING" if session.pending else "IDLE"})
    return TurnOutcome(result=result, composed=composed, ending=ending, usage=usage, precedence_review=review,
                       context_update=update, transition=transition, replaced_parked=replaced)
