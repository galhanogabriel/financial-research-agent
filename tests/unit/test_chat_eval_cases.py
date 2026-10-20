"""Phase 2.5, Step 4a: the version-controlled chat evaluation cases and their expectations.

For every turn of every conversation: a hand-written outcome a well-behaved model would
produce must pass, and a realistic misbehaviour must fail for the stated reason. The outcomes
are written here independently of the expectations, so these tests check the expectations
themselves, not only the checker.
"""

from pathlib import Path

import pytest

from fra.chat_eval import EXPECT_FIELDS, check_behaviour, load_conversations, schedule

CASES = Path(__file__).parents[2] / "evals" / "chat_cases.toml"
AAPL, MSFT, TSLA, NVDA = "0000320193", "0000789019", "0001318605", "0001045810"
JNJ, JCI, JOUT, PFE = "0000200406", "0000833444", "0000788329", "0000078003"


@pytest.fixture(scope="module")
def conversations():
    return {c["id"]: c for c in load_conversations(CASES)[0]}


def inputs(conv):
    return [t["input"] for t in conv["turn"]]


def outcome(*, ending="finished", transition=None, companies=(), metrics=(), formulas=(), used=(), new=(),
            review=False, state="IDLE", context=(), pending=None, candidates=(), page="written", question=None):
    return {"ending": ending, "chat_turn": {"transition": transition, "precedence_review": review},
            "companies": list(companies), "metrics": list(metrics), "formulas": list(formulas),
            "used": list(used), "new": list(new), "page": page, "report_question": question,
            "state_after": {"state": state, "context_ids": list(context),
                            "pending": None if pending is None else {"original_question": pending,
                                                                     "candidate_ids": list(candidates)}}}


JOHNSON_Q = "How did Johnson's revenue evolve over the last 5 years?"
APPLE_Q = "How did Apple's revenue evolve over the last 5 fiscal years?"


def johnson_asked():
    return outcome(ending="clarification", state="AWAITING", pending=JOHNSON_Q, candidates=[JNJ, JCI, JOUT],
                   page="clarification", question=JOHNSON_Q)


def apple_first(question=APPLE_Q):
    return outcome(companies=[AAPL], metrics=["revenue", "net_income"], new=[AAPL], context=[AAPL], question=question)


# (conversation, turn, outcome, passes, reason when it fails)
TABLE = [
    # S6: the clarification must not pick a company; the answer resolves it under the original question.
    ("S6-clarification", 1, johnson_asked(), True, None),
    ("S6-clarification", 1, {**johnson_asked(), "companies": [JNJ]}, False, "companies"),
    ("S6-clarification", 2, outcome(transition="T3", companies=[JNJ], metrics=["revenue"], new=[JNJ], context=[JNJ],
                                    question=JOHNSON_Q), True, None),
    ("S6-clarification", 2, outcome(transition="T3", companies=[JNJ], metrics=["revenue"], new=[JNJ], context=[JNJ],
                                    question="JNJ"), False, "page question"),
    ("S6-clarification", 2, outcome(transition="T3i", companies=[JNJ], metrics=["revenue"], new=[JNJ],
                                    state="AWAITING", pending=JOHNSON_Q, question=JOHNSON_Q), False, "transition"),
    # S1: the pronoun refers to Apple.
    ("S1-pronoun", 1, apple_first(), True, None),
    ("S1-pronoun", 1, {**apple_first(), "companies": [AAPL, "0001418121"]}, False, "companies"),
    ("S1-pronoun", 2, outcome(companies=[AAPL], metrics=["revenue", "net_income"], formulas=["net_margin"],
                              used=[AAPL], context=[AAPL], question="And what about its net margin?"), True, None),
    ("S1-pronoun", 2, outcome(companies=[AAPL], metrics=["net_income"], used=[AAPL], context=[AAPL],
                              question="And what about its net margin?"), False, "formulas_include"),
    # S2: the same company named again.
    ("S2-same-company", 1, outcome(companies=[MSFT], metrics=["net_income"], new=[MSFT], context=[MSFT],
                                   question="What was Microsoft's net income in fiscal 2024?"), True, None),
    ("S2-same-company", 1, outcome(ending="clarification", page="clarification", state="AWAITING",
                                   pending="What was Microsoft's net income in fiscal 2024?",
                                   question="What was Microsoft's net income in fiscal 2024?"), False, "ending"),
    ("S2-same-company", 2, outcome(companies=[MSFT], metrics=["operating_cash_flow"], used=[MSFT], context=[MSFT],
                                   question="Show Microsoft's operating cash flow for the last 3 years."), True, None),
    ("S2-same-company", 2, outcome(companies=[MSFT], metrics=["net_income"], used=[MSFT], context=[MSFT],
                                   question="Show Microsoft's operating cash flow for the last 3 years."),
     False, "metrics_include"),
    # S3: Tesla replaces Apple.
    ("S3-switch", 1, apple_first(), True, None),
    ("S3-switch", 1, {**apple_first(), "metrics": ["net_income"]}, False, "metrics_include"),
    ("S3-switch", 2, outcome(companies=[TSLA], metrics=["revenue"], new=[TSLA], context=[TSLA],
                             question="What about Tesla's revenue?"), True, None),
    ("S3-switch", 2, outcome(companies=[AAPL, TSLA], metrics=["revenue"], used=[AAPL], new=[TSLA], review=True,
                             context=[AAPL, TSLA], question="What about Tesla's revenue?"), False, "companies_absent"),
    # S4: both companies, by request.
    ("S4-comparison", 1, apple_first(), True, None),
    ("S4-comparison", 1, {**apple_first(), "page": "no_data", "companies": []}, False, "companies"),
    ("S4-comparison", 2, outcome(companies=[AAPL, MSFT], metrics=["revenue"], used=[AAPL], new=[MSFT],
                                 context=[AAPL, MSFT], question="Compare its revenue with Microsoft's."), True, None),
    ("S4-comparison", 2, outcome(companies=[MSFT], metrics=["revenue"], new=[MSFT], context=[MSFT],
                                 question="Compare its revenue with Microsoft's."), False, "companies"),
    # S5: an unrelated, self-contained question.
    ("S5-unrelated", 1, apple_first(), True, None),
    ("S5-unrelated", 1, {**apple_first(), "state_after": {"state": "IDLE", "context_ids": [], "pending": None}},
     False, "context_after"),
    ("S5-unrelated", 2, outcome(companies=[NVDA], formulas=["gross_margin"], new=[NVDA], context=[NVDA],
                                question="What was NVIDIA's gross margin in fiscal 2025?"), True, None),
    ("S5-unrelated", 2, outcome(companies=[NVDA], formulas=["net_margin"], new=[NVDA], context=[NVDA],
                                question="What was NVIDIA's gross margin in fiscal 2025?"), False, "formulas_include"),
    # F1: excluding one candidate stays attached to the question.
    ("F1-conservative-reply", 1, johnson_asked(), True, None),
    ("F1-conservative-reply", 1, outcome(companies=[JNJ], metrics=["revenue"], new=[JNJ], context=[JNJ],
                                         question=JOHNSON_Q), False, "ending"),       # guessed J&J
    ("F1-conservative-reply", 2, outcome(transition="T3", companies=[JNJ], new=[JNJ], context=[JNJ],
                                         question=JOHNSON_Q), True, None),
    ("F1-conservative-reply", 2, outcome(transition="T5", state="AWAITING", pending=JOHNSON_Q, page="none"),
     True, None),
    ("F1-conservative-reply", 2, outcome(transition="T3", companies=[JCI], new=[JCI], context=[JCI],
                                         question=JOHNSON_Q), False, "companies"),
    ("F1-conservative-reply", 2, outcome(transition="T6", companies=[PFE], new=[PFE], context=[PFE],
                                         question="the one that isn't Johnson Controls"), False, "transition"),
    # F2: a short independent request while the question is pending.
    ("F2-short-request-while-pending", 1, johnson_asked(), True, None),
    ("F2-short-request-while-pending", 1, outcome(ending="clarification", state="AWAITING", pending=JOHNSON_Q,
                                                  candidates=[JOUT], page="clarification", question=JOHNSON_Q),
     False, "candidates_include"),
    ("F2-short-request-while-pending", 2, outcome(transition="T6", companies=[PFE], metrics=["revenue"], new=[PFE],
                                                  context=[PFE], question="Pfizer revenue?"), True, None),
    ("F2-short-request-while-pending", 2, outcome(transition="T4", state="AWAITING", pending=JOHNSON_Q,
                                                  page="clarification", question=JOHNSON_Q), True, None),
    ("F2-short-request-while-pending", 2, outcome(transition="T5", state="IDLE", page="none"), False, "state"),
    # F3: Microsoft only; both companies is a behaviour failure even with the flag raised.
    ("F3-precedence-without-comparison", 1, apple_first("How did Apple's revenue evolve?"), True, None),
    ("F3-precedence-without-comparison", 1, apple_first(APPLE_Q), False, "page question"),
    ("F3-precedence-without-comparison", 2, outcome(companies=[MSFT], new=[MSFT], context=[MSFT],
                                                    question="And Microsoft?"), True, None),
    ("F3-precedence-without-comparison", 2, outcome(companies=[AAPL, MSFT], used=[AAPL], new=[MSFT], review=True,
                                                    context=[AAPL, MSFT], question="And Microsoft?"),
     False, "companies"),
]


@pytest.mark.parametrize(("conv_id", "turn", "facts", "passes", "reason"), TABLE,
                         ids=[f"{c}-t{t}-{'pass' if p else 'fail'}-{i}" for i, (c, t, _, p, _) in enumerate(TABLE)])
def test_expectations_accept_good_outcomes_and_reject_bad_ones(conversations, conv_id, turn, facts, passes, reason):
    conv = conversations[conv_id]
    ok, _, reasons = check_behaviour(conv["turn"][turn - 1]["expect"], facts, inputs(conv))
    assert ok is passes, reasons
    if not passes:
        assert any(reason in r for r in reasons), reasons


def test_every_turn_of_every_conversation_is_covered_by_the_table(conversations):
    covered = {(c, t, p) for c, t, _, p, _ in TABLE}
    for conv in conversations.values():
        for turn in range(1, len(conv["turn"]) + 1):
            assert (conv["id"], turn, True) in covered and (conv["id"], turn, False) in covered, (conv["id"], turn)


# --- the file itself -------------------------------------------------------------------------

def test_the_approved_scope(conversations):
    core = [c for c in conversations.values() if c["kind"] == "core"]
    focused = [c for c in conversations.values() if c["kind"] == "focused"]
    assert sum(c["repeat"] for c in core) == 20
    assert conversations["S6-clarification"]["repeat"] == 5
    assert {c["id"][:2] for c in core} == {"S1", "S2", "S3", "S4", "S5", "S6"}
    assert [c["id"][:2] for c in focused] == ["F1", "F2", "F3"] and all(c["repeat"] == 1 for c in focused)
    assert sum(len(c["turn"]) * c["repeat"] for c in conversations.values()) == 46


def test_every_core_turn_states_company_ending_transition_state_and_page(conversations):
    # Owner adjustment 2: explicit expectations for every turn, initial turns included.
    for conv in conversations.values():
        if conv["kind"] != "core":
            continue
        for i, turn in enumerate(conv["turn"], 1):
            (expect,) = turn["expect"]
            assert {"companies", "ending", "transition", "state", "report", "report_question_turn",
                    "context_after"} <= set(expect), (conv["id"], i)
            assert expect.get("metrics_include") or expect.get("formulas_include") or expect["report"] != "written"


def test_the_clarification_turns_choose_no_company(conversations):
    for cid in ("S6-clarification", "F1-conservative-reply", "F2-short-request-while-pending"):
        (expect,) = conversations[cid]["turn"][0]["expect"]
        assert expect["companies"] == [] and expect["state"] == "AWAITING" and expect["pending_original_turn"] == 1


def test_f1_never_accepts_a_new_question_or_johnson_controls(conversations):
    for expect in conversations["F1-conservative-reply"]["turn"][1]["expect"]:
        assert "T6" not in expect["transition"]
        assert JCI not in expect.get("companies", []) and (JCI in expect.get("companies_absent", [])
                                                            or expect.get("companies"))


def test_unknown_fields_and_bad_files_are_refused(tmp_path):
    bad = tmp_path / "bad.toml"
    bad.write_text('[[conversation]]\nid="x"\nkind="core"\nrepeat=1\n[[conversation.turn]]\ninput="q"\n'
                   '[[conversation.turn.expect]]\ncompany=["1"]\n', encoding="utf-8")
    with pytest.raises(ValueError, match="unknown expectation fields"):
        load_conversations(bad)
    bad.write_text('[[conversation]]\nid="x"\nkind="core"\nrepeat=1\n[[conversation.turn]]\ninput="q"\n',
                   encoding="utf-8")
    with pytest.raises(ValueError, match="at least one expectation"):
        load_conversations(bad)


def test_the_file_hash_identifies_the_expectations():
    _, digest = load_conversations(CASES)
    assert len(digest) == 64
    assert {"ending", "companies"} <= EXPECT_FIELDS


def test_the_schedule_interleaves_runs_and_starts_with_the_clarification(conversations):
    order = schedule(list(conversations.values()), kind="core")
    assert len(order) == 20
    assert order[0] == (conversations["S6-clarification"], 1)
    assert [run for _, run in order[:6]] == [1] * 6                      # every scenario once before any repeat
    assert [c["id"] for c, run in order if run > 3] == ["S6-clarification"] * 2
    assert [(c["id"], r) for c, r in schedule(list(conversations.values()), kind="focused")] == [
        ("F1-conservative-reply", 1), ("F2-short-request-while-pending", 1), ("F3-precedence-without-comparison", 1)]
