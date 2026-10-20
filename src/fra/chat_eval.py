"""Live conversational evaluation of `fra chat` (Phase 2.5, Step 4; ADR-0009 Decision 7).

Conversations from `evals/chat_cases.toml` are driven through the production chat code
(`ChatSession`, `run_turn`), one fresh session each, with the evaluation's own cost limits
around every model call. Every turn is judged on four separate axes:

    plumbing     what the code must do: the loop received the composed text, nothing from an
                 earlier turn was replayed, the page shows the right question, the transition and
                 the context update follow the rules, the trace is complete, cost is counted once
    grounding    the final report passed the existing validator (unchanged standards)
    behaviour    what the model chose: companies, metrics, ending, transition, state. Checked
                 against the version-controlled expectations, independently of validation
    environment  outages of the model API or the SEC, configuration errors, missing source data

A report that passes validation is never taken as proof that the right company or metric was
chosen, and an outage is never counted as a model's misunderstanding.

Two cost ledgers, kept apart:
- the **session** ledger (`ChatSession.spent_usd`), part of the system under test, with its own
  limits ($0.10, 20 turns);
- the **evaluation** ledger (`CostGuard`, reused from `fra.campaign`): $0.15 for the whole
  evaluation including the health check, $0.01 per turn. Both are checked before every model
  call, so each can end above its limit by the cost of one call, never more.
Both count the provider-reported usage of each response that came back, priced at list prices
(`fra/llm/pricing.py`). That is an estimate, not a bill; a call interrupted in flight returns
no usage and is counted by neither.
"""

from __future__ import annotations

import hashlib
import json
import time
import tomllib
from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any

from fra.agent.chat import (
    MAX_CLARIFICATION_ATTEMPTS,
    ChatSession,
    PendingClarification,
    TurnContext,
    TurnRefused,
    ambiguous_candidates,
    classify_answer,
    compose,
    mentions_comparison,
    run_turn,
)
from fra.agent.schemas import ResearchData, ResearchPlan
from fra.campaign import OUTAGES, CampaignLimits, CostGuard, EvalLimitExceeded, _error, _stop_reason, _write
from fra.errors import AuthError, ConfigError, FraError, HttpError, InvalidRequest
from fra.llm.types import Message

EXPECT_FIELDS = {"ending", "transition", "companies", "companies_absent", "metrics_include", "formulas_include",
                 "context_used", "context_new", "precedence_review", "state", "pending_original_turn",
                 "candidates_include", "context_after", "report", "report_question_turn"}
DEFAULT_LIMITS = CampaignLimits(campaign_budget_usd=0.15, run_cost_stop_usd=0.01)
FOCUSED_THRESHOLD_USD = 0.13       # the focused cases run only if the core part spent at most this
HEALTH_PROMPT = "Reply with the single word: ok"
SEC_HOSTS = ("sec.gov",)

# Turn categories. Only "pass" passes; the environment categories exclude the conversation.
ENVIRONMENT = {"provider_outage", "data_source_outage", "configuration", "eval_stopped", "session_limit"}


# ----------------------------------------------------------------------------------------
# Cases
# ----------------------------------------------------------------------------------------

def load_conversations(path: Path) -> tuple[list[dict[str, Any]], str]:
    """The conversations and the sha256 of the file, so a result names exactly what it checked."""
    raw = path.read_bytes()
    doc = tomllib.loads(raw.decode("utf-8"))
    conversations = doc.get("conversation", [])
    seen: set[str] = set()
    for conv in conversations:
        cid = conv.get("id")
        if not cid or cid in seen:
            raise ValueError(f"conversation id missing or repeated: {cid!r}")
        seen.add(cid)
        if conv.get("kind") not in ("core", "focused"):
            raise ValueError(f"{cid}: kind must be core or focused")
        if int(conv.get("repeat", 0)) < 1 or not conv.get("turn"):
            raise ValueError(f"{cid}: needs repeat >= 1 and at least one turn")
        for i, turn in enumerate(conv["turn"], 1):
            if not turn.get("input", "").strip() or not turn.get("expect"):
                raise ValueError(f"{cid} turn {i}: needs an input and at least one expectation")
            for expect in turn["expect"]:
                unknown = set(expect) - EXPECT_FIELDS
                if unknown:
                    raise ValueError(f"{cid} turn {i}: unknown expectation fields {sorted(unknown)}")
    return conversations, hashlib.sha256(raw).hexdigest()


# Planning estimates per turn, from measured Phase 2 agent runs at list prices (campaign of 2026-10-16,
# plus about 180 context tokens per loop call). For the dry run only; the guard enforces the limits.
ESTIMATE_USD = {"clarification": 0.0012, "one_company": 0.0027, "two_companies": 0.0034}


def estimate_scope(conversations: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    """Turns and estimated cost per kind (core, focused), for the dry run and the approval request."""
    scope = {kind: {"conversations": 0, "turns": 0, "estimated_usd": 0.0} for kind in ("core", "focused")}
    for conv in conversations:
        part = scope[conv["kind"]]
        part["conversations"] += conv["repeat"]
        for turn in conv["turn"]:
            expect = turn["expect"][0]
            if expect.get("report") == "clarification":
                cost = ESTIMATE_USD["clarification"]
            elif len(expect.get("companies", [])) >= 2:
                cost = ESTIMATE_USD["two_companies"]
            else:
                cost = ESTIMATE_USD["one_company"]
            part["turns"] += conv["repeat"]
            part["estimated_usd"] += cost * conv["repeat"]
    return scope


def schedule(conversations: list[dict[str, Any]], *, kind: str) -> list[tuple[dict[str, Any], int]]:
    """(conversation, run number) in running order: repetitions interleaved, file order within each."""
    selected = [c for c in conversations if c["kind"] == kind]
    longest = max((c["repeat"] for c in selected), default=0)
    return [(c, run) for run in range(1, longest + 1) for c in selected if run <= c["repeat"]]


# ----------------------------------------------------------------------------------------
# Facts about one completed turn, from its run folder (plus what only the runner could see)
# ----------------------------------------------------------------------------------------

def turn_facts(run_dir: Path, runtime: dict[str, Any]) -> dict[str, Any]:
    """Everything the checks need, read from the saved artifacts, so a report can be recomputed offline."""
    events = [json.loads(x) for x in (run_dir / "trace.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    ctx = json.loads((run_dir / "context.json").read_text(encoding="utf-8"))
    data = ResearchData.model_validate_json((run_dir / "data.json").read_text(encoding="utf-8"))
    plan = ResearchPlan.model_validate_json((run_dir / "plan.json").read_text(encoding="utf-8"))
    report_path = run_dir / "report.json"
    report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.exists() else None
    chat_turn = [e for e in events if e["event"] == "chat_turn"]
    loop_end = [e for e in events if e["event"] == "loop_end"]
    offered = ctx.get("context_offered")
    offered_ids = [c["company_id"] for c in offered["companies"]] if offered else []
    ids = [c.company.source_company_id for c in data.companies]
    if report is None:
        page = "none"
    elif report.get("written"):
        page = "written"
    elif (report.get("agent") or {}).get("ending") == "clarification":
        page = "clarification"
    else:
        page = "no_data"
    no_data_ids = []
    for e in events:
        if e["event"] == "tool_call" and e.get("kind") == "no_financial_data":
            try:
                no_data_ids.append(json.loads(e["arguments"]).get("company_id"))
            except (json.JSONDecodeError, AttributeError):
                pass
    return {
        "original": ctx["original"], "composed": ctx["composed"], "offered": offered, "pending_before": ctx.get("pending"),
        "ending": loop_end[-1]["ending"] if loop_end else None,
        "chat_turn": chat_turn[-1] if chat_turn else None,
        "events": [e["event"] for e in events],
        "run_end": [e for e in events if e["event"] == "run_end"],
        "companies": ids, "names": {c.company.source_company_id: c.company.name for c in data.companies},
        "metrics": list(plan.metrics), "formulas": list(plan.formulas),
        "used": [i for i in ids if i in offered_ids], "new": [i for i in ids if i not in offered_ids],
        "candidates": [c.company_id for c in ambiguous_candidates(data)],
        "page": page, "report_md": (run_dir / "report.md").exists(),
        "report_question": report["question"] if report else None,
        "validation_ok": (report.get("validation") or {}).get("ok") if report else None,
        "no_financial_data": [i for i in no_data_ids if i],
        "trace_cost": sum(e["cost_usd"] or 0.0 for e in events if e["event"] == "llm_call"),
        "data": data, **runtime,
    }


# ----------------------------------------------------------------------------------------
# The checks: pure functions of the facts
# ----------------------------------------------------------------------------------------

def expected_transition(pending: dict | None, ending: str | None, data: ResearchData, reply: str,
                        completed: bool) -> str | None:
    """The transition the rules of ADR-0009 Decision 4 give for this outcome.

    `classify_answer` (unit-tested on its own) decides T3/T4/T5/T6/T6b; this oracle re-derives
    the orchestration around it (T3i, T8) independently of `run_turn`.
    """
    if pending is None:
        return None
    before = PendingClarification.model_validate(pending)
    transition = classify_answer(before, ending=ending or "", data=data, reply=reply)
    if transition == "T3" and not completed:
        transition = "T3i"
    if transition in ("T3i", "T4", "T5") and before.attempts + 1 >= MAX_CLARIFICATION_ATTEMPTS:
        transition = "T8"
    return transition


def check_plumbing(f: dict[str, Any]) -> list[str]:
    """What the code must have done, whatever the model chose. Any failure is a defect."""
    failures = []
    pending = f["pending_before"]
    offered = f["offered"]
    recomposed = compose(f["original"],
                         context=None if pending else (TurnContext.model_validate(offered) if offered else None),
                         pending=PendingClarification.model_validate(pending) if pending else None)
    if f["composed"] != recomposed:
        failures.append("composed text differs from compose() of the recorded state")
    if f.get("loop_input_ok") is False:
        failures.append("the first loop call did not receive exactly [system, composed question]")
    if f.get("no_replay_ok") is False:
        failures.append("a request carried an assistant or tool message from outside its own loop")
    turn = f["chat_turn"]
    if turn is None or f["events"][-1] != "chat_turn" or f["events"][0] != "run_start":
        failures.append("trace does not start with run_start and end with chat_turn")
        return failures
    completed = f["ending"] == "finished" and f["page"] == "written" and f["validation_ok"] is True
    transition = expected_transition(pending, f["ending"], f["data"], f["original"], completed)
    if turn["transition"] != transition:
        failures.append(f"transition {turn['transition']} recorded; the rules give {transition}")
    shows_reply = pending is None or transition in ("T6", "T6b")
    question = f["original"] if shows_reply else pending["original_question"]
    if f["report_question"] is not None and f["report_question"] != question:
        failures.append(f"page question {f['report_question']!r}; expected {question!r}")
    if transition == "T5":
        if f["report_md"] or len(f["run_end"]) != 1 or f["run_end"][0].get("ended") != "clarification_needed":
            failures.append("T5 must leave no page and one run_end with ended=clarification_needed")
    elif len(f["run_end"]) != 1 or "ended" in f["run_end"][0]:
        failures.append("a completed turn must have exactly one ordinary run_end")
    updates = transition is None or transition in ("T3", "T6")
    if updates and completed:
        expected_update = "replaced"
    elif updates and f["ending"] == "finished" and not f["companies"]:
        expected_update = "cleared"
    else:
        expected_update = "unchanged"
    if turn["context_update"] != expected_update:
        failures.append(f"context update {turn['context_update']} recorded; the rules give {expected_update}")
    review = bool(f["used"] and f["new"] and not mentions_comparison(f["original"]))
    if turn["precedence_review"] is not review:
        failures.append(f"precedence flag {turn['precedence_review']}; the rule gives {review}")
    carried = {c["company_id"]: c["name"] for c in (offered or {}).get("companies", [])}
    if [carried[i] for i in f["used"]] != turn["used"] or [f["names"][i] for i in f["new"]] != turn["new"]:
        failures.append("chat_turn used/new differ from the data and the offered context")
    ledgers = (f["trace_cost"], f.get("guard_cost"), f.get("session_delta"))
    if any(v is None for v in ledgers) or max(ledgers) - min(ledgers) > 1e-9:
        failures.append(f"cost ledgers disagree (trace, evaluation, session): {ledgers}")
    return failures


def check_behaviour(alternatives: list[dict[str, Any]], f: dict[str, Any],
                    inputs: list[str]) -> tuple[bool, int | None, list[str]]:
    """Whether the model's choices match one of the expected outcomes. Returns (ok, index, reasons)."""
    reasons: list[str] = []
    for index, expect in enumerate(alternatives):
        missed = _mismatches(expect, f, inputs)
        if not missed:
            return True, index, []
        reasons.append(f"[{index + 1}] " + "; ".join(missed))
    return False, None, reasons


def _mismatches(e: dict[str, Any], f: dict[str, Any], inputs: list[str]) -> list[str]:
    out = []
    state = f.get("state_after") or {}
    transition = (f["chat_turn"] or {}).get("transition") or "none"

    def same_set(name, expected, actual):
        if set(expected) != set(actual):
            out.append(f"{name}: expected {sorted(expected)}, got {sorted(actual)}")

    if "ending" in e and f["ending"] not in e["ending"]:
        out.append(f"ending: expected one of {e['ending']}, got {f['ending']}")
    if "transition" in e and transition not in e["transition"]:
        out.append(f"transition: expected one of {e['transition']}, got {transition}")
    if "companies" in e:
        same_set("companies", e["companies"], f["companies"])
    for cid in e.get("companies_absent", []):
        if cid in f["companies"]:
            out.append(f"companies_absent: {cid} is in the data")
    for name, key in (("metrics_include", "metrics"), ("formulas_include", "formulas")):
        missing = [x for x in e.get(name, []) if x not in f[key]]
        if missing:
            out.append(f"{name}: {missing} not requested (requested {f[key]})")
    if "context_used" in e:
        same_set("context_used", e["context_used"], f["used"])
    if "context_new" in e:
        same_set("context_new", e["context_new"], f["new"])
    if "precedence_review" in e and (f["chat_turn"] or {}).get("precedence_review") is not e["precedence_review"]:
        out.append(f"precedence_review: expected {e['precedence_review']}")
    if "state" in e and state.get("state") != e["state"]:
        out.append(f"state: expected {e['state']}, got {state.get('state')}")
    if "pending_original_turn" in e:
        wanted = inputs[e["pending_original_turn"] - 1]
        got = (state.get("pending") or {}).get("original_question")
        if got != wanted:
            out.append(f"pending question: expected {wanted!r}, got {got!r}")
    if "candidates_include" in e:
        got = (state.get("pending") or {}).get("candidate_ids", [])
        missing = [c for c in e["candidates_include"] if c not in got]
        if missing:
            out.append(f"candidates_include: {missing} not among {got}")
    if "context_after" in e:
        same_set("context_after", e["context_after"], state.get("context_ids", []))
    if "report" in e and f["page"] != e["report"]:
        out.append(f"report: expected {e['report']}, got {f['page']}")
    if "report_question_turn" in e:
        wanted = inputs[e["report_question_turn"] - 1]
        if f["report_question"] != wanted:
            out.append(f"page question: expected {wanted!r}, got {f['report_question']!r}")
    return out


def judge_turn(alternatives: list[dict[str, Any]], f: dict[str, Any], inputs: list[str]) -> dict[str, Any]:
    """The verdict of one completed turn, on each axis, and one category for the summary."""
    plumbing = check_plumbing(f)
    grounding_ok = f["validation_ok"] is not False
    behaviour_ok, matched, reasons = check_behaviour(alternatives, f, inputs)
    if plumbing:
        category = "plumbing_failure"
    elif not grounding_ok:
        category = "grounding_failure"
    elif not behaviour_ok:
        expected_ids = {c for e in alternatives for c in e.get("companies", [])}
        missing_data = expected_ids & set(f["no_financial_data"])
        category = "data_unavailable" if missing_data else "interpretation_failure"
    else:
        category = "pass"
    return {"category": category, "plumbing_ok": not plumbing, "plumbing_failures": plumbing,
            "grounding_ok": grounding_ok, "behaviour_ok": behaviour_ok, "matched": matched,
            "behaviour_failures": reasons}


def error_category(exc: BaseException | None) -> str:
    """Why a turn did not complete. Environment problems are never a model's misunderstanding."""
    if exc is None or isinstance(exc, KeyboardInterrupt):
        return "eval_stopped"
    if isinstance(exc, EvalLimitExceeded):
        return "eval_stopped" if exc.kind == "campaign_budget" else "runaway"
    if isinstance(exc, TurnRefused):
        return "session_limit"
    if isinstance(exc, (AuthError, ConfigError, InvalidRequest)):
        return "configuration"
    if isinstance(exc, OUTAGES):
        url = exc.url if isinstance(exc, HttpError) else None
        return "data_source_outage" if url and any(h in url for h in SEC_HOSTS) else "provider_outage"
    return "system_failure"


# ----------------------------------------------------------------------------------------
# Running
# ----------------------------------------------------------------------------------------

class _Recorder:
    """Sees every request of a turn and checks where its earlier messages came from, then passes it on.

    A request may carry assistant and tool messages only if they answer responses this turn has
    already received: tool messages and replayed tool calls must use ids from this turn's
    responses, and plain assistant messages (a writer or repair draft) cannot outnumber this
    turn's earlier text responses. Anything else would have come from an earlier turn.
    """

    def __init__(self, inner):
        self.inner = inner
        self.model = inner.model
        self.calls: list[tuple[list[str], str | None, bool]] = []
        self.provenance_ok = True
        self._tool_ids: set[str] = set()
        self._texts = 0

    def complete(self, messages, **kwargs):
        self.calls.append(([m.role for m in messages], messages[1].content if len(messages) > 1 else None,
                           bool(kwargs.get("tools"))))
        drafts = sum(m.role == "assistant" and not m.tool_calls for m in messages)
        ids = {c.id for m in messages if m.role == "assistant" for c in m.tool_calls}
        ids |= {m.tool_call_id for m in messages if m.role == "tool"}
        if [m.role for m in messages[:2]] != ["system", "user"] or drafts > self._texts or not ids <= self._tool_ids:
            self.provenance_ok = False
        response = self.inner.complete(messages, **kwargs)
        self._tool_ids |= {c.id for c in response.tool_calls}
        self._texts += 0 if response.tool_calls else 1
        return response


def _request_facts(recorder: _Recorder, composed: str) -> dict[str, Any]:
    loops = [c for c in recorder.calls if c[2]]
    first = loops[0] if loops else None
    loop_input_ok = None if first is None else (first[0] == ["system", "user"] and first[1] == composed)
    return {"loop_input_ok": loop_input_ok, "no_replay_ok": recorder.provenance_ok,
            "model_requests": len(recorder.calls)}


def _state(session: ChatSession) -> dict[str, Any]:
    pending = session.pending
    return {"state": "AWAITING" if pending else "IDLE",
            "context_ids": [c.company_id for c in session.context.companies] if session.context else [],
            "pending": None if pending is None else {
                "original_question": pending.original_question, "asked": pending.asked,
                "candidate_ids": [c.company_id for c in pending.candidates], "attempts": pending.attempts},
            "parked": session.parked.original_question if session.parked else None}


def run_chat_evaluation(conversations: list[dict[str, Any]], build: Callable[..., Any], out: Path, *,
                        limits: CampaignLimits = DEFAULT_LIMITS, meta: dict[str, Any], pause: float = 10.0,
                        sleep: Callable[[float], None] = time.sleep, health: Callable[[], Any] | None = None,
                        focused: bool = True, focused_threshold: float = FOCUSED_THRESHOLD_USD,
                        supplement: dict[str, str] | None = None, secrets: tuple[str, ...] = (),
                        per_run_limit: float = 0.10, close: Callable[[Any], None] = lambda research: None,
                        on_turn: Callable[[dict[str, Any]], None] = lambda r: None) -> dict[str, Any]:
    """Run the core conversations, then (if within the threshold) the focused ones.

    `build(conversation, turn_input, turn_limit)` returns a research object for one turn, built
    as `fra chat` builds it; `turn_limit` is the session's `turn_limit(per_run_limit)`, where
    `per_run_limit` is the configured MAX_COST_PER_RUN_USD. `health()` returns a model client
    for the one-call health check, which counts against the evaluation budget. The file is
    rewritten after every turn.
    """
    doc: dict[str, Any] = {
        **meta, "kind": "chat-evaluation", "timestamp": datetime.now().isoformat(),
        "limits": asdict(limits), "pause_s": pause, "focused_threshold_usd": focused_threshold,
        "supplement": supplement, "health_check": None, "turns": [], "conversations": [],
        "stopped_reason": None, "estimated_cost_usd": 0.0, "focused_skipped": None,
    }
    _write(out, doc)
    try:
        if health is not None and not _health_check(doc, health, limits, secrets):
            return _stopped(out, doc, "health check failed")
        state = {"outages": 0, "invalid": {}, "first": True}
        for kind in ("core", "focused"):
            if kind == "focused":
                if not focused:
                    doc["focused_skipped"] = "not requested"
                    break
                if doc["estimated_cost_usd"] > focused_threshold:
                    doc["focused_skipped"] = (f"core part spent ${doc['estimated_cost_usd']:.4f}, more than the "
                                              f"${focused_threshold} threshold")
                    break
            for conv, run in schedule(conversations, kind=kind):
                reason = _run_conversation(conv, run, build, out, doc, limits, state, pause, sleep, secrets,
                                           close, on_turn, supplemental=supplement is not None,
                                           per_run_limit=per_run_limit)
                if reason:
                    return _stopped(out, doc, reason)
    except KeyboardInterrupt:
        doc["stopped_reason"] = "interrupted by the user"
        raise
    finally:
        doc["finished"] = datetime.now().isoformat()
        _write(out, doc)
    return doc


def _health_check(doc, health, limits, secrets) -> bool:
    inner = health()
    guard = CostGuard(inner, campaign_spent=doc["estimated_cost_usd"], limits=limits)
    record: dict[str, Any] = {"ok": False, "cost_usd": 0.0, "error": None}
    try:
        response = guard.complete([Message(role="user", content=HEALTH_PROMPT)], temperature=0.0)
        record.update(ok=True, text=response.text[:40], input_tokens=response.usage.input_tokens,
                      output_tokens=response.usage.output_tokens)
    except FraError as exc:
        record["error"] = _error(exc, secrets)
    finally:
        record["cost_usd"] = guard.run_spent
        doc["estimated_cost_usd"] += guard.run_spent
        doc["health_check"] = record
        getattr(inner, "close", lambda: None)()
    return record["ok"]


def _run_conversation(conv, run, build, out, doc, limits, state, pause, sleep, secrets, close, on_turn, *,
                      supplemental: bool, per_run_limit: float) -> str | None:
    """One conversation in a fresh session. Returns a stop reason for the whole evaluation, or None."""
    session = ChatSession()
    inputs = [t["input"] for t in conv["turn"]]
    summary = {"conversation_id": conv["id"], "kind": conv["kind"], "run": run, "supplemental": supplemental,
               "turns": 0, "verdict": None, "categories": []}
    doc["conversations"].append(summary)
    for number, turn in enumerate(conv["turn"], 1):
        if doc["estimated_cost_usd"] >= limits.campaign_budget_usd:
            summary["verdict"] = "stopped"
            return f"evaluation budget of ${limits.campaign_budget_usd} reached"
        if not state["first"]:
            sleep(pause)
        state["first"] = False
        record = _run_turn(conv, run, number, inputs, session, build, doc, limits, secrets, close, per_run_limit)
        doc["turns"].append(record)
        doc["estimated_cost_usd"] += record["guard_cost"]
        summary["turns"] = number
        summary["categories"].append(record["category"])
        _write(out, doc)
        on_turn(record)
        if record["category"] == "eval_stopped" and record["error"] and record["error"]["class"] == "KeyboardInterrupt":
            summary["verdict"] = "stopped"
            raise KeyboardInterrupt
        reason = _turn_stop_reason(record, limits, state)
        if record["outcome"] != "completed" or reason:
            break
    summary["verdict"] = _conversation_verdict(summary["categories"], len(conv["turn"]))
    _write(out, doc)
    return reason


def _run_turn(conv, run, number, inputs, session, build, doc, limits, secrets, close,
              per_run_limit: float) -> dict[str, Any]:
    text = inputs[number - 1]
    record: dict[str, Any] = {"conversation_id": conv["id"], "kind": conv["kind"], "run": run, "turn": number,
                              "input": text, "outcome": None, "category": None, "error": None, "run_dir": None,
                              "guard_cost": 0.0, "session_delta": 0.0, "state_before": _state(session)}
    refusal = session.refusal()
    if refusal:
        record.update(outcome="refused", category="session_limit", error={"class": "TurnRefused", "message": refusal})
        return record
    research = build(conv, text, session.turn_limit(per_run_limit))   # as `fra chat` sets it
    inner = research.llm
    recorder = _Recorder(inner)
    guard = CostGuard(recorder, campaign_spent=doc["estimated_cost_usd"], limits=limits)
    research.llm = guard
    spent_before = session.spent_usd
    record["run_dir"] = str(research.trace.dir)
    exc: BaseException | None = None
    try:
        run_turn(session, research, text)
        record["outcome"] = "completed"
    except KeyboardInterrupt as interrupted:
        exc = interrupted
        record["outcome"] = "stopped"
    except FraError as error:
        exc = error
        record["outcome"] = "outage" if isinstance(error, OUTAGES) else "failure"
    finally:
        research.llm = inner
        close(research)
    record["guard_cost"] = guard.run_spent
    record["session_delta"] = session.spent_usd - spent_before
    record["state_after"] = _state(session)
    record.update(_request_facts(recorder, _composed(research.trace.dir)))
    record.update(_trace_summary(research.trace.dir))
    if record["outcome"] != "completed":
        record["error"] = _error(exc, secrets)
        record["category"] = error_category(exc)
        return record
    alternatives = conv["turn"][number - 1]["expect"]
    facts = turn_facts(Path(record["run_dir"]), _runtime(record))
    record["transition"] = (facts["chat_turn"] or {}).get("transition")
    record.update(judge_turn(alternatives, facts, inputs))
    return record


def _composed(run_dir: Path) -> str | None:
    path = run_dir / "context.json"
    return json.loads(path.read_text(encoding="utf-8"))["composed"] if path.exists() else None


def _trace_summary(run_dir: Path) -> dict[str, Any]:
    path = run_dir / "trace.jsonl"
    events = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()] if path.exists() else []
    calls = [e for e in events if e["event"] == "llm_call"]
    return {"llm_calls": len(calls), "input_tokens": sum(e["input_tokens"] for e in calls),
            "output_tokens": sum(e["output_tokens"] for e in calls), "retries": sum(e["event"] == "retry" for e in events),
            "llm_fallbacks": [e.get("reason", "") for e in events if e["event"] == "llm_fallback"],
            "latency_ms": events[-1]["t_ms"] if events else None}


def _runtime(record: dict[str, Any]) -> dict[str, Any]:
    """The facts only the runner could observe, kept in the record for offline recomputation."""
    return {k: record.get(k) for k in ("loop_input_ok", "no_replay_ok", "guard_cost", "session_delta", "state_after")}


def _turn_stop_reason(record: dict[str, Any], limits: CampaignLimits, state: dict[str, Any]) -> str | None:
    category = record["category"]
    if category == "plumbing_failure":
        return "a plumbing failure: a defect in the chat code; fix it offline before going on"
    if category == "grounding_failure":
        return "a final report failed validation (grounding): stop and investigate (D4-4)"
    if category == "runaway":
        return f"a turn reached the evaluation's per-turn limit of ${limits.run_cost_stop_usd}"
    if category == "session_limit":
        return "a chat session limit refused a turn: the scenario does not fit the session"
    if category == "eval_stopped":
        return f"evaluation budget of ${limits.campaign_budget_usd} reached during a turn"
    reason = _stop_reason(record, limits, state["invalid"])   # quota, auth/config, the same InvalidRequest twice
    state["outages"] = state["outages"] + 1 if category in ("provider_outage", "data_source_outage") else 0
    if state["outages"] >= limits.max_consecutive_outages:
        reason = reason or f"{state['outages']} outages in a row: the provider or the SEC looks unhealthy"
    return reason


def _conversation_verdict(categories: list[str], turns: int) -> str:
    if any(c in ENVIRONMENT for c in categories):
        return "excluded"
    if len(categories) == turns and all(c == "pass" for c in categories):
        return "pass"
    return "fail"


def _stopped(out: Path, doc: dict[str, Any], reason: str) -> dict[str, Any]:
    doc["stopped_reason"] = reason
    _write(out, doc)
    return doc


# ----------------------------------------------------------------------------------------
# Offline: recompute every verdict from the result file and the run folders
# ----------------------------------------------------------------------------------------

VERDICT_KEYS = ("category", "plumbing_ok", "plumbing_failures", "grounding_ok", "behaviour_ok", "matched",
                "behaviour_failures")


def recompute(doc: dict[str, Any], conversations: list[dict[str, Any]], runs_root: Path) -> dict[str, Any]:
    """Judge every completed turn again from its saved artifacts. No model or network call."""
    by_id = {c["id"]: c for c in conversations}
    differences, recomputed = [], 0
    for record in doc["turns"]:
        if record["outcome"] != "completed":
            continue
        conv = by_id[record["conversation_id"]]
        run_dir = runs_root / Path(record["run_dir"].replace("\\", "/")).name
        facts = turn_facts(run_dir, _runtime(record))
        inputs = [t["input"] for t in conv["turn"]]
        now = judge_turn(conv["turn"][record["turn"] - 1]["expect"], facts, inputs)
        recomputed += 1
        then = {k: record.get(k) for k in VERDICT_KEYS}
        if now != then:
            differences.append({"conversation_id": record["conversation_id"], "run": record["run"],
                                "turn": record["turn"], "recorded": then, "now": now})
    return {"recomputed": recomputed, "differences": differences}


# ----------------------------------------------------------------------------------------
# The report
# ----------------------------------------------------------------------------------------

def render_report(doc: dict[str, Any], conversations: list[dict[str, Any]],
                  recheck: dict[str, Any] | None = None) -> str:
    lines = [f"# Chat evaluation: {doc.get('model', '?')}", ""]
    lines += [f"- Commit {doc.get('git_sha', '?')} · cases sha256 {str(doc.get('cases_sha256', '?'))[:12]} · "
              f"reasoning_effort {doc.get('reasoning_effort')}",
              f"- Evaluation limits: ${doc['limits']['campaign_budget_usd']} in total (health check included), "
              f"${doc['limits']['run_cost_stop_usd']} per turn; chat session limits active in every conversation",
              f"- Estimated cost recorded: ${doc['estimated_cost_usd']:.4f} (provider-reported usage at list prices; "
              "not a bill; a call interrupted in flight returns no usage and is not counted)",
              f"- Health check: {_health_line(doc.get('health_check'))}",
              f"- Stopped: {doc.get('stopped_reason') or 'no'}" + (f" · focused cases skipped: {doc['focused_skipped']}"
                                                                     if doc.get("focused_skipped") else ""),
              ]
    if doc.get("supplement"):
        lines.append(f"- Supplemental run of {doc['supplement'].get('parent')}: {doc['supplement'].get('reason')}")
    if recheck is not None:
        lines.append(f"- Recomputed offline: {recheck['recomputed']} turns, {len(recheck['differences'])} differences")
    lines.append("")
    for kind, title in (("core", "Core scenarios"), ("focused", "Focused cases")):
        convs = [c for c in conversations if c["kind"] == kind]
        if not convs:
            continue
        lines += [f"## {title}", "",
                  "| Conversation | Runs | Passed | Failed | Excluded | Plumbing | Grounding | Interpretation "
                  "| Data unavailable | Environment | Estimated cost |",
                  "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
        for conv in convs:
            summaries = [s for s in doc["conversations"] if s["conversation_id"] == conv["id"]]
            turns = [t for t in doc["turns"] if t["conversation_id"] == conv["id"]]
            count = lambda cat: sum(t["category"] == cat for t in turns)   # noqa: E731
            lines.append(
                f"| {conv['id']} | {len(summaries)} | {sum(s['verdict'] == 'pass' for s in summaries)} "
                f"| {sum(s['verdict'] == 'fail' for s in summaries)} | {sum(s['verdict'] == 'excluded' for s in summaries)} "
                f"| {count('plumbing_failure')} | {count('grounding_failure')} | {count('interpretation_failure')} "
                f"| {count('data_unavailable')} | {sum(t['category'] in ENVIRONMENT for t in turns)} "
                f"| ${sum(t['guard_cost'] for t in turns):.4f} |")
        lines.append("")
    failing = [t for t in doc["turns"] if t["category"] not in ("pass", None)]
    lines += ["## Turns that did not pass", ""]
    if not failing:
        lines.append("None.")
    for t in failing:
        detail = "; ".join(t.get("plumbing_failures") or []) or "; ".join(t.get("behaviour_failures") or []) \
            or (t.get("error") or {}).get("message", "")
        lines.append(f"- **{t['conversation_id']} · run {t['run']} · turn {t['turn']}** ({t['category']}): {detail} "
                     f"`{Path(str(t['run_dir']).replace(chr(92), '/')).name if t['run_dir'] else '-'}`")
    fallbacks = [t for t in doc["turns"] if t.get("llm_fallbacks")]
    lines += ["", "## llm_fallback events", "", *(f"- {t['conversation_id']} run {t['run']} turn {t['turn']}: "
                                                    f"{t['llm_fallbacks']}" for t in fallbacks)]
    if not fallbacks:
        lines.append("None.")
    if recheck and recheck["differences"]:
        lines += ["", "## Differences between recorded and recomputed verdicts", ""]
        lines += [f"- {d['conversation_id']} run {d['run']} turn {d['turn']}" for d in recheck["differences"]]
    lines += ["", "## Acceptance (ADR-0009 Decision 7)", ""]
    lines += [f"- {name}: {'yes' if ok else 'NO'}" for name, ok in acceptance(doc).items()]
    return "\n".join(lines) + "\n"


def acceptance(doc: dict[str, Any]) -> dict[str, bool]:
    """The criteria of the Step 4 plan, each on its own line. Excluded conversations are not failures."""
    turns, convs = doc["turns"], doc["conversations"]
    core = [c for c in convs if c["kind"] == "core"]
    focused = [c for c in convs if c["kind"] == "focused"]
    f1 = [t for t in turns if t["conversation_id"].startswith("F1") and t["turn"] == 2]
    return {
        "every completed turn passed plumbing": all(t.get("plumbing_ok", True) for t in turns),
        "no grounding failure": all(t.get("grounding_ok", True) for t in turns),
        "no llm_fallback": not any(t.get("llm_fallbacks") for t in turns),
        "every core conversation that ran passed (outages excluded)":
            bool(core) and all(c["verdict"] in ("pass", "excluded") for c in core),
        "every focused conversation that ran passed (outages excluded)":
            all(c["verdict"] in ("pass", "excluded") for c in focused),
        "F1 was not answered as a new question (T6)": all(t.get("transition") != "T6" for t in f1),
        "within the evaluation budget (at most one call over)":
            doc["estimated_cost_usd"] < doc["limits"]["campaign_budget_usd"] + doc["limits"]["run_cost_stop_usd"],
        "not stopped": not doc.get("stopped_reason"),
    }


def _health_line(h: dict[str, Any] | None) -> str:
    if h is None:
        return "not run"
    if h["ok"]:
        return f"ok, ${h['cost_usd']:.6f}"
    return f"FAILED ({(h.get('error') or {}).get('class')}), ${h['cost_usd']:.6f}"
