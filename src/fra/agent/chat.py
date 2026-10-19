"""`fra chat` (Phase 2.5): follow-up questions through structured context (ADR-0009).

A chat turn is an ordinary agent run. What makes it a follow-up is only the text the loop
receives: code composes it from the user's input and a short context block built from the
previous turn's *data*, never from anything a model wrote. Earlier assistant and tool
messages are never replayed, so no provider data (Gemini's thought signatures) has to
survive between turns.

    previous turn's (plan, data) --turn_context--> TurnContext   (names, tickers, metric names, years)
    TurnContext + user input      --compose------> the loop's question

This module holds the pure parts. The session, its limits and the clarification state
machine are built on them in later stages.
"""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel, Field

from fra.agent.schemas import MAX_COMPANIES, ResearchData, ResearchPlan
from fra.data.provider import Company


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
