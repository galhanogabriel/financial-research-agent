"""`fra chat` (Phase 2.5): follow-up questions through structured context (ADR-0009).

A chat turn is an ordinary agent run. What makes it a follow-up is only the text the loop
receives: code composes it from the user's input and a short context block built from the
previous turn's *data*, never from anything a model wrote. Earlier assistant and tool
messages are never replayed, so no provider data (Gemini's thought signatures) has to
survive between turns.

    previous turn's (plan, data) --turn_context--> TurnContext   (names, tickers, metric names, years)
    TurnContext + user input      --compose------> the loop's question

Step 1 added the pure parts (types, `turn_context`, `compose`, `context_usage`). Step 2 adds
the session and its limits (`ChatSession`) and one turn (`run_turn`). The clarification
state machine comes in Step 3: until then a clarification ending leaves the context as it was.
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
# The session and one turn (Step 2)
# ----------------------------------------------------------------------------------------

class TurnRefused(Exception):
    """A turn was not started: a session limit is reached. Nothing was sent anywhere."""


@dataclass
class ChatSession:
    """What a chat remembers between turns: the context, and what the limits have used.

    `spent_usd` is the estimated cost of every model response received in the session,
    including those of failed and interrupted turns. `reset()` clears the context only.
    """

    context: TurnContext | None = None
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
        self.context = None


@dataclass
class TurnOutcome:
    result: RunResult
    composed: str
    ending: str
    usage: ContextUsage
    precedence_review: bool         # carried and new companies together, without comparison wording
    context_update: ContextUpdate


def run_turn(session: ChatSession, research: AgentResearch, text: str) -> TurnOutcome:
    """One chat turn: an ordinary agent run, with the composed text for the loop only.

    The loop (and the classification call) get `compose(text, context)`; the writer, the page
    and `report.json` get the user's own words (ADR-0009, Decision 3). Whatever happens, the
    run's estimated cost is added to the session once, from its trace. The context changes
    only after a turn that finished with a validated report, or finished with no data.
    """
    refusal = session.refusal()
    if refusal:
        raise TurnRefused(refusal)
    offered = session.context
    composed = compose(text, context=offered)
    session.turns += 1
    trace = research.trace
    try:
        # The fields of ResearchWorkflow.run()'s run_start, plus what makes it a chat turn.
        trace.event({"event": "run_start", "question": text, "lang": research.lang, "model": research.llm.model,
                     "provider": research.provider.name, "mode": research.mode,
                     "chat": {"turn": session.turns, "composed": composed, "context_offered": offered is not None}})
        trace.save("context.json", json.dumps(
            {"turn": session.turns, "original": text, "composed": composed,
             "context_offered": offered.model_dump() if offered else None}, indent=2, ensure_ascii=False))
        plan, data = research.research(composed)
        result = research.report(text, plan, data)
    finally:
        session.spent_usd += trace.cost_usd      # every response that came back, once; none in flight

    ending = research.outcome.ending
    validated = result.validation is not None and result.validation.ok
    if ending == "finished" and validated:
        session.context, update = turn_context(plan, data), "replaced"
    elif ending == "finished" and not data.companies:
        session.context, update = None, "cleared"
    else:                       # a clarification, an early ending, or a report with warnings
        update = "unchanged"

    usage = context_usage(offered, data)
    review = bool(usage.used and usage.new and not mentions_comparison(text))
    trace.event({"event": "chat_turn", "used": [c.name for c in usage.used], "new": [c.name for c in usage.new],
                 "precedence_review": review, "context_update": update})
    return TurnOutcome(result=result, composed=composed, ending=ending, usage=usage, precedence_review=review,
                       context_update=update)
