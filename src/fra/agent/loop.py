"""The agent loop (Phase 2, step 4): the model chooses the steps, code performs them.

In workflow mode the model writes a plan once and code executes it. Here the model asks for
one thing at a time and sees each result before deciding what to ask next:

    messages = [system prompt, question]
    repeat (at most MAX_LOOP_CALLS times):
        model  -> tool calls            e.g. resolve_company("Apple")
        code   -> runs them through the ToolRegistry, appends one result per call
    until the model calls finish_research or ask_clarification, or a limit stops it

What the loop produces is not a conversation but a `ResearchState`, filled by the tools.
`AgentResearch` then turns it into the same `(ResearchPlan, ResearchData)` pair as Phase 1
(`fra.agent.state.adapt`), and the writer, validator and renderer run unchanged.

Rules that hold on every path:
- The model's text is never used. Plain text ends the loop and is thrown away; it is not
  shown to the user, to the writer or to the model again.
- A request the model got wrong comes back to it as an error result. An outage (the model
  API or the data source) is raised and ends the run.
- Three judgements about the question (`Judgement`) cannot be read from tool calls. The
  model gives them when it finishes. If the loop ended any other way, one separate call
  asks for them; if that fails too, the run fails. Nothing is assumed, least of all that
  the question was not a request for investment advice.
- The history sent to the model is append-only. Tool calls are replayed exactly as they
  arrived, including `provider_extra`, which Gemini requires.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from fra.agent.schemas import MAX_COMPANIES, MAX_YEARS, ResearchData, ResearchPlan, WrittenReport
from fra.agent.state import ResearchState, adapt
from fra.agent.tools import (
    ToolRegistry,
    ToolRequestError,
    ToolResult,
    ToolSession,
    error_result,
    parse_arguments,
)
from fra.agent.validate import validate
from fra.agent.workflow import ResearchWorkflow
from fra.errors import LLMOutputError
from fra.llm.structured import complete_structured
from fra.llm.types import LLMClient, LLMResponse, Message, ToolCall, ToolSpec
from fra.report.render import LoopSummary
from fra.trace import RunTrace

PROMPTS = Path(__file__).parent / "prompts"

MAX_LOOP_CALLS = 8         # model calls inside the loop (the writer and the classification are not loop calls)
MAX_FRUITLESS_TURNS = 2    # consecutive turns in which no tool call succeeded
MAX_TRACED_ARGUMENTS = 500

Ending = Literal["finished", "clarification", "text", "stalled", "max_calls"]

# Why the loop stopped without the model declaring an end. Shown to the reader and to the writer.
EARLY_ENDINGS: dict[str, str] = {
    "text": "the model stopped calling tools without declaring the research finished",
    "stalled": f"{MAX_FRUITLESS_TURNS} turns in a row produced no usable tool call",
    "max_calls": f"the limit of {MAX_LOOP_CALLS} model calls was reached",
}


# ----------------------------------------------------------------------------------------
# The two control tools: offered to the model like the data tools, handled by the loop
# ----------------------------------------------------------------------------------------

class Judgement(BaseModel):
    """What the Phase 1 planner said about the question itself. Same fields as `ResearchPlan`."""

    interpretation: str = Field(min_length=1, max_length=300,
                                description="One neutral sentence restating what the user wants to know. No figures.")
    is_advice_request: bool = Field(description="True if the user asks whether to buy/sell/hold, for a price "
                                                "target or for a recommendation.")
    out_of_scope_parts: list[Annotated[str, Field(max_length=120)]] = Field(
        default_factory=list, max_length=5,
        description="Parts of the question that annual financial-statement data cannot answer.",
    )


class FinishResearchArgs(Judgement):
    model_config = ConfigDict(extra="forbid")


class AskClarificationArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=300,
                          description="One short question to the user, in the user's language. No figures.")
    is_advice_request: bool = Field(description="True if the user asks whether to buy/sell/hold, for a price "
                                                "target or for a recommendation.")


CONTROL_TOOLS: dict[str, tuple[str, type[BaseModel]]] = {
    "finish_research": (
        "End the research and hand the gathered data to the report step. Call it alone, as the only call of "
        "its turn, when the data needed has been gathered or nothing more can be gathered.",
        FinishResearchArgs),
    "ask_clarification": (
        "End the run with one question to the user, when you cannot tell which company is meant or what is "
        "being asked. Call it alone, as the only call of its turn. No figures are reported.",
        AskClarificationArgs),
}


def control_specs() -> list[ToolSpec]:
    return [ToolSpec(name=name, description=description, parameters=model.model_json_schema())
            for name, (description, model) in CONTROL_TOOLS.items()]


def system_prompt() -> str:
    return (PROMPTS / "agent.md").read_text(encoding="utf-8").format(max_companies=MAX_COMPANIES,
                                                                     max_years=MAX_YEARS)


# ----------------------------------------------------------------------------------------
# The loop
# ----------------------------------------------------------------------------------------

@dataclass
class LoopOutcome:
    ending: Ending
    state: ResearchState
    model_calls: int
    judgement: Judgement | None = None      # None when the loop ended without the model giving one
    clarification: str | None = None        # the question to the user, when ending == "clarification"


def run_loop(question: str, *, llm: LLMClient, registry: ToolRegistry, trace: RunTrace, lang: str = "en",
             check_budget=lambda: None, on_response=lambda response, step: None) -> LoopOutcome:
    """Let the model call tools until it ends the research or a limit stops it.

    `check_budget` is called before every model call and may raise. `on_response` receives
    every model response, so the caller counts tokens and cost in one place.
    """
    state = registry.session.state
    tools = registry.specs() + control_specs()
    messages = [Message(role="system", content=system_prompt()), Message(role="user", content=question)]
    fruitless = 0

    def end(ending: Ending, turn: int, **fields) -> LoopOutcome:
        outcome = LoopOutcome(ending=ending, state=state, model_calls=turn, **fields)
        trace.event({"event": "loop_end", "ending": ending, "model_calls": turn,
                     "clarification": outcome.clarification})
        return outcome

    for turn in range(1, MAX_LOOP_CALLS + 1):
        check_budget()
        response: LLMResponse = llm.complete(messages, tools=tools, temperature=0.0)
        on_response(response, f"loop_{turn}")
        calls = response.tool_calls
        if not calls:
            # The text is dropped here: not appended, not returned. Replaying a text turn would
            # also need provider data we do not keep (PROGRESS, 2026-10-07).
            return end("text", turn)

        # Tool calls only, exactly as they arrived. Any text beside them is not replayed.
        messages.append(Message(role="assistant", content="", tool_calls=calls))

        if len(calls) == 1 and calls[0].name in CONTROL_TOOLS:
            call = calls[0]
            try:
                args = _control_arguments(call, state, question, lang)
            except ToolRequestError as exc:
                results = [error_result(call, exc.kind, exc.detail)]
            else:
                _trace_call(trace, turn, call, "ok", None)
                if isinstance(args, AskClarificationArgs):
                    judgement = Judgement(interpretation=question[:300] or "?",
                                          is_advice_request=args.is_advice_request)
                    return end("clarification", turn, judgement=judgement, clarification=args.question)
                return end("finished", turn, judgement=Judgement(**args.model_dump()))
        else:
            shown = set(state.companies)       # the ids the model has been shown before this turn
            results = [_run_data_call(call, registry, shown) for call in calls]

        for call, result in zip(calls, results, strict=True):
            messages.append(result.to_message())
            kind = json.loads(result.content).get("kind") if result.status == "error" else None
            _trace_call(trace, turn, call, result.status, kind)

        fruitless = 0 if any(r.status == "ok" for r in results) else fruitless + 1
        if fruitless >= MAX_FRUITLESS_TURNS:
            return end("stalled", turn)

    return end("max_calls", MAX_LOOP_CALLS)


def _run_data_call(call: ToolCall, registry: ToolRegistry, shown: set[str]) -> ToolResult:
    if call.name in CONTROL_TOOLS:
        exc = ToolRequestError("not_alone", f"{call.name} must be the only call of its turn. The other calls of "
                                            "this turn were handled; read their results, then send it by itself.")
        return error_result(call, exc.kind, exc.detail)
    # Calls of one turn run one after another, so a company resolved earlier in the SAME turn
    # would pass the registry's check. The model has not seen that result yet: an id used here
    # can only have come from its memory, which is what the check exists to exclude.
    company_id = _peek_company_id(call.arguments)
    if company_id is not None and company_id not in shown:
        exc = ToolRequestError("unknown_company", f"company_id {company_id!r} was not shown to you by "
                               "resolve_company in an earlier turn. Resolve the company, read the result, then "
                               "ask for its data in a later turn.")
        return error_result(call, exc.kind, exc.detail)
    return registry.execute(call)


def _peek_company_id(arguments: str) -> str | None:
    try:
        raw = json.loads(arguments)
    except json.JSONDecodeError:
        return None                         # the registry reports the malformed JSON
    value = raw.get("company_id") if isinstance(raw, dict) else None
    return value if isinstance(value, str) else None


def _control_arguments(call: ToolCall, state: ResearchState, question: str, lang: str) -> BaseModel:
    args = parse_arguments(CONTROL_TOOLS[call.name][1], call.arguments)
    if isinstance(args, AskClarificationArgs):
        # The question is model prose shown to the user, so it passes the same number and date
        # check as the report: against the data of this run, which is usually none.
        _, data = adapt(state, interpretation=question, is_advice_request=args.is_advice_request,
                        out_of_scope_parts=[])
        check = validate(WrittenReport(title="", summary=args.question, findings=[]), data, lang)
        if not check.ok:
            raise ToolRequestError("invalid_arguments", "question: must not contain figures or dates. "
                                   + "; ".join(check.issues()))
    return args


def _trace_call(trace: RunTrace, turn: int, call: ToolCall, status: str, kind: str | None) -> None:
    trace.event({"event": "tool_call", "turn": turn, "call_id": call.id, "name": call.name,
                 "arguments": call.arguments[:MAX_TRACED_ARGUMENTS], "status": status, "kind": kind})


# ----------------------------------------------------------------------------------------
# Agent mode: the loop in place of plan + execute; everything after is inherited
# ----------------------------------------------------------------------------------------

class AgentResearch(ResearchWorkflow):
    """`ResearchWorkflow` with `research()` replaced. `report()` (write, validate, render) is Phase 1's."""

    mode = "agent"
    outcome: LoopOutcome | None = None      # how the loop ended, for the caller and the renderer

    def research(self, question: str) -> tuple[ResearchPlan, ResearchData]:
        registry = ToolRegistry(ToolSession(provider=self.provider))
        outcome = run_loop(question, llm=self.llm, registry=registry, trace=self.trace, lang=self.lang,
                           check_budget=self._check_budget, on_response=self._on_llm_response)
        self.outcome = outcome

        judgement = outcome.judgement or self.classify(question, outcome.ending)
        plan, data = adapt(outcome.state, interpretation=judgement.interpretation,
                           is_advice_request=judgement.is_advice_request,
                           out_of_scope_parts=judgement.out_of_scope_parts)
        data = data.model_copy(update={"limitations": coverage_notes(outcome, data) + data.limitations})

        self.trace.save("plan.json", plan.model_dump_json(indent=2))
        self.trace.save("data.json", data.model_dump_json(indent=2))
        self.trace.event({"event": "adapted", "companies": [c.company.name for c in data.companies],
                          "sources": len(data.sources), "limitations": data.limitations})
        return plan, data

    def writes_report(self, data: ResearchData) -> bool:
        # A clarification ends the run with a question, even if some data was already gathered:
        # half a report with a question attached would read as an answer (owner decision D1).
        # The gathered data stays in data.json and the trace.
        return self.outcome is not None and self.outcome.ending != "clarification" and super().writes_report(data)

    def loop_summary(self) -> LoopSummary | None:
        if self.outcome is None:
            return None
        return LoopSummary(ending=self.outcome.ending, model_calls=self.outcome.model_calls,
                           clarification=self.outcome.clarification)

    def classify(self, question: str, ending: str) -> Judgement:
        """Ask for the judgement the loop did not deliver. Sees the question only: no tools, no history."""
        self._check_budget()
        messages = [Message(role="system", content=(PROMPTS / "classify.md").read_text(encoding="utf-8")),
                    Message(role="user", content=question)]
        try:
            return complete_structured(self.llm, messages, Judgement, schema_name="question_judgement",
                                       temperature=0.0, on_response=self._on_llm_response, step="classify")
        except LLMOutputError as exc:
            # No judgement, no report. Carrying on would mean assuming the question was not a
            # request for investment advice, and two of the guardrail's three layers read that flag.
            self.trace.event({"event": "classification_failed", "ending": ending, "error": str(exc)[:300]})
            raise LLMOutputError(
                f"The research step ended without a judgement about the question ({EARLY_ENDINGS[ending]}) and "
                "the question could not be classified afterwards, so no report was produced. "
                f"Cause: {exc}") from exc


def coverage_notes(outcome: LoopOutcome, data: ResearchData) -> list[str]:
    """What the reader must be told so that partial research does not look complete.

    Both notes are facts code can see, not judgements: the loop stopped before the model
    declared an end, and a company was identified without any data being retrieved for it.
    A company the model never tried to resolve leaves no fact to report; see PHASE-2 §10.8.
    """
    notes = []
    if outcome.ending in EARLY_ENDINGS:
        notes.append(f"The research step ended early ({EARLY_ENDINGS[outcome.ending]}). "
                     "Parts of the question may not be covered.")
    reported = {c.company.source_company_id for c in data.companies} | set(outcome.state.without_data)
    notes += [f"{company.name}: identified, but no data was retrieved for it in this run."
              for company_id, company in outcome.state.companies.items() if company_id not in reported]
    return notes
