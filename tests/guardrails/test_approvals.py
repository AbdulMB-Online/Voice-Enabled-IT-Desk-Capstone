"""A write needs the caller's yes to this exact action and the Critic's to this exact text."""

from collections.abc import Callable

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import SecretStr

from deskagent.contracts import (
    ActionTarget,
    BlockReason,
    CallerEvent,
    CallId,
    ConfirmAction,
    ConfirmActionTurn,
    Confirmation,
    CriticCode,
    CriticVerdict,
    HandoffAction,
    HangupEvent,
    Hypothesis,
    IncidentAction,
    KeypadEvent,
    NoInputEvent,
    NoteAction,
    QueueId,
    RedactedText,
    ServiceId,
    SiteId,
    Slot,
    SpeechEvent,
    TicketRef,
    WriteProposal,
)
from deskagent.guardrails.approvals import ApprovalLedger
from deskagent.ports import Blocked

CALL = CallId("CALL-1")
NOTE = NoteAction(ticket_ref=TicketRef("IT-1"))
INCIDENT = IncidentAction(service_id=ServiceId("SVC-1"), site_id=SiteId("SITE-1"), affected_count=3)


def speech(barge_in: bool = False) -> SpeechEvent:
    return SpeechEvent(
        barge_in=barge_in, nbest=(Hypothesis(text=SecretStr("yes"), confidence=0.9),)
    )


def question(action: NoteAction | IncidentAction = NOTE) -> ConfirmActionTurn:
    return ConfirmActionTurn(
        say="Shall I do that?",
        value=ActionTarget(action=action.confirm_action, target=action.target),
    )


def proposal(
    action: NoteAction | IncidentAction | HandoffAction = NOTE,
    text: str = "The caller needs this today.",
    revision: int = 1,
    call: CallId = CALL,
) -> WriteProposal:
    return WriteProposal(
        call_id=call, need_number=1, facts_revision=revision, action=action, text=RedactedText(text)
    )


def answer(
    action: NoteAction | IncidentAction = NOTE,
    agreed: bool = True,
    turn: int = 4,
    revision: int = 1,
) -> Confirmation:
    return Confirmation(
        action_fingerprint=action.fingerprint, facts_revision=revision, agreed=agreed, turn=turn
    )


def verdict(of: WriteProposal, approved: bool = True) -> CriticVerdict:
    codes = () if approved else (CriticCode.WRONG_TARGET,)
    return CriticVerdict(proposal_fingerprint=of.fingerprint, approved=approved, codes=codes)


def new_ledger() -> ApprovalLedger:
    ledger = ApprovalLedger(CALL)
    ledger.facts_are_at(1)
    return ledger


def confirm(
    ledger: ApprovalLedger, action: NoteAction | IncidentAction = NOTE, turn: int = 4
) -> None:
    ledger.question_asked(turn, action, question(action))
    ledger.question_answered(turn, (speech(),))
    ledger.record_confirmation(answer(action, turn=turn))


def approved_ledger() -> ApprovalLedger:
    ledger = new_ledger()
    confirm(ledger)
    ledger.record_verdict(proposal(), verdict(proposal()))
    return ledger


def refusal(action: Callable[[], None]) -> BlockReason:
    with pytest.raises(Blocked) as caught:
        action()
    return caught.value.reason


def test_write_with_both_approvals_goes_ahead() -> None:
    approved_ledger().reserve(proposal())


def test_write_without_a_yes_is_blocked() -> None:
    ledger = new_ledger()
    ledger.record_verdict(proposal(), verdict(proposal()))

    assert refusal(lambda: ledger.reserve(proposal())) is BlockReason.NOT_CONFIRMED


def test_write_without_the_critic_is_blocked() -> None:
    ledger = new_ledger()
    confirm(ledger)

    assert refusal(lambda: ledger.reserve(proposal())) is BlockReason.NOT_REVIEWED


def test_handoff_needs_no_approval() -> None:
    ApprovalLedger(CALL).reserve(proposal(HandoffAction(queue=QueueId("Q-1"))))


@pytest.mark.parametrize("action", [NOTE, HandoffAction(queue=QueueId("Q-1"))])
def test_write_for_another_call_is_blocked(action: NoteAction | HandoffAction) -> None:
    other = proposal(action, call=CallId("CALL-2"))

    assert refusal(lambda: approved_ledger().reserve(other)) is BlockReason.WRONG_CALL


def test_yes_to_one_action_does_not_cover_another() -> None:
    ledger = new_ledger()
    confirm(ledger)
    other = proposal(NoteAction(ticket_ref=TicketRef("IT-2")))
    ledger.record_verdict(other, verdict(other))

    assert refusal(lambda: ledger.reserve(other)) is BlockReason.NOT_CONFIRMED


def test_yes_to_one_count_does_not_cover_another() -> None:
    ledger = new_ledger()
    confirm(ledger, INCIDENT)
    other = proposal(INCIDENT.model_copy(update={"affected_count": 30}))
    ledger.record_verdict(other, verdict(other))

    assert refusal(lambda: ledger.reserve(other)) is BlockReason.NOT_CONFIRMED


def test_changed_text_needs_a_new_review() -> None:
    ledger = approved_ledger()

    changed = proposal(text="The caller needs this tomorrow.")

    assert refusal(lambda: ledger.reserve(changed)) is BlockReason.NOT_REVIEWED


def test_changed_facts_make_the_old_proposal_stale() -> None:
    ledger = approved_ledger()

    ledger.facts_are_at(2)

    assert refusal(lambda: ledger.reserve(proposal())) is BlockReason.STALE_FACTS


def test_changed_facts_cancel_the_yes() -> None:
    ledger = approved_ledger()
    ledger.facts_are_at(2)
    fresh = proposal(revision=2)
    ledger.record_verdict(fresh, verdict(fresh))

    assert refusal(lambda: ledger.reserve(fresh)) is BlockReason.NOT_CONFIRMED


def test_going_back_to_an_old_revision_does_not_bring_approvals_back() -> None:
    ledger = approved_ledger()

    ledger.facts_are_at(2)
    ledger.facts_are_at(1)

    assert refusal(lambda: ledger.reserve(proposal())) is BlockReason.NOT_CONFIRMED


def test_same_facts_reported_again_change_nothing() -> None:
    ledger = approved_ledger()

    ledger.facts_are_at(1)

    ledger.reserve(proposal())


def test_question_about_something_else_is_blocked() -> None:
    other = question(NoteAction(ticket_ref=TicketRef("IT-2")))

    assert (
        refusal(lambda: new_ledger().question_asked(4, NOTE, other)) is BlockReason.WRONG_QUESTION
    )


def test_question_for_another_kind_of_action_is_blocked() -> None:
    other = ConfirmActionTurn(
        say="Shall I?", value=ActionTarget(action=ConfirmAction.CREATE_TICKET, target="IT-1")
    )

    assert (
        refusal(lambda: new_ledger().question_asked(4, NOTE, other)) is BlockReason.WRONG_QUESTION
    )


def test_yes_nobody_asked_for_is_blocked() -> None:
    assert refusal(lambda: new_ledger().record_confirmation(answer())) is BlockReason.NOT_CONFIRMED


def test_yes_before_the_caller_replied_is_blocked() -> None:
    ledger = new_ledger()
    ledger.question_asked(4, NOTE, question())

    assert refusal(lambda: ledger.record_confirmation(answer())) is BlockReason.NOT_CONFIRMED


@pytest.mark.parametrize(
    "reply",
    [
        (),
        (NoInputEvent(),),
        (HangupEvent(),),
        (speech(), HangupEvent()),
        (speech(barge_in=True),),
        (KeypadEvent(slot=Slot.TICKET_REF, digits=SecretStr("1")),),
    ],
    ids=["nothing", "silence", "hang-up", "speech then hang-up", "interruption", "keypad"],
)
def test_reply_that_cannot_be_a_yes_is_blocked(reply: tuple[CallerEvent, ...]) -> None:
    ledger = new_ledger()
    ledger.question_asked(4, NOTE, question())
    ledger.question_answered(4, reply)

    assert refusal(lambda: ledger.record_confirmation(answer())) is BlockReason.NOT_CONFIRMED


@pytest.mark.parametrize(
    "wrong",
    [answer(turn=3), answer(revision=2), answer(INCIDENT)],
    ids=["another question", "other facts", "another action"],
)
def test_yes_that_does_not_match_the_question_is_blocked(wrong: Confirmation) -> None:
    ledger = new_ledger()
    ledger.question_asked(4, NOTE, question())
    ledger.question_answered(4, (speech(),))

    assert refusal(lambda: ledger.record_confirmation(wrong)) is BlockReason.NOT_CONFIRMED


def test_reply_to_an_earlier_question_does_not_answer_this_one() -> None:
    ledger = new_ledger()
    ledger.question_asked(4, NOTE, question())
    ledger.question_answered(3, (speech(),))

    assert refusal(lambda: ledger.record_confirmation(answer())) is BlockReason.NOT_CONFIRMED


def test_later_no_cancels_an_earlier_yes() -> None:
    ledger = approved_ledger()

    ledger.record_confirmation(answer(agreed=False, turn=6))

    assert refusal(lambda: ledger.reserve(proposal())) is BlockReason.NOT_CONFIRMED


def test_yes_allows_one_write() -> None:
    ledger = approved_ledger()
    ledger.reserve(proposal())

    assert refusal(lambda: ledger.reserve(proposal())) is BlockReason.NOT_CONFIRMED


def test_yes_already_used_cannot_be_recorded_again() -> None:
    ledger = approved_ledger()
    ledger.reserve(proposal())

    assert refusal(lambda: ledger.record_confirmation(answer())) is BlockReason.NOT_CONFIRMED


def test_second_write_with_the_same_yes_and_new_text_is_blocked() -> None:
    ledger = approved_ledger()
    ledger.reserve(proposal())
    second = proposal(text="Another note.")
    ledger.record_verdict(second, verdict(second))

    assert refusal(lambda: ledger.reserve(second)) is BlockReason.NOT_CONFIRMED


def test_write_proved_not_recorded_may_go_again() -> None:
    ledger = approved_ledger()
    ledger.reserve(proposal())

    ledger.release(proposal())

    ledger.reserve(proposal())


def test_write_released_after_the_facts_changed_does_not_bring_its_yes_back() -> None:
    ledger = approved_ledger()
    ledger.reserve(proposal())
    ledger.facts_are_at(2)
    fresh = proposal(revision=2)
    ledger.record_verdict(fresh, verdict(fresh))

    ledger.release(proposal())

    assert refusal(lambda: ledger.reserve(fresh)) is BlockReason.NOT_CONFIRMED


def test_critic_approval_does_not_come_back_with_an_old_revision() -> None:
    ledger = approved_ledger()
    ledger.facts_are_at(2)
    ledger.facts_are_at(1)
    confirm(ledger, turn=8)

    assert refusal(lambda: ledger.reserve(proposal())) is BlockReason.NOT_REVIEWED


def test_critic_approval_allows_one_write() -> None:
    ledger = approved_ledger()
    ledger.reserve(proposal())
    confirm(ledger, turn=8)

    assert refusal(lambda: ledger.reserve(proposal())) is BlockReason.NOT_REVIEWED


def test_releasing_a_write_that_was_never_sent_approves_nothing() -> None:
    ledger = new_ledger()

    ledger.release(proposal())

    assert refusal(lambda: ledger.reserve(proposal())) is BlockReason.NOT_CONFIRMED


def test_critic_refusal_blocks_the_write() -> None:
    ledger = new_ledger()
    confirm(ledger)
    ledger.record_verdict(proposal(), verdict(proposal(), approved=False))

    assert refusal(lambda: ledger.reserve(proposal())) is BlockReason.CRITIC_REFUSED


def test_critic_refusal_stands_for_the_same_proposal() -> None:
    ledger = new_ledger()
    confirm(ledger)
    ledger.record_verdict(proposal(), verdict(proposal(), approved=False))

    ledger.record_verdict(proposal(), verdict(proposal()))

    assert refusal(lambda: ledger.reserve(proposal())) is BlockReason.CRITIC_REFUSED


def test_verdict_on_another_proposal_is_blocked() -> None:
    other = verdict(proposal(text="Something else."))

    assert (
        refusal(lambda: new_ledger().record_verdict(proposal(), other)) is BlockReason.NOT_REVIEWED
    )


def test_verdict_on_old_facts_is_blocked() -> None:
    old = proposal(revision=2)

    assert (
        refusal(lambda: new_ledger().record_verdict(old, verdict(old))) is BlockReason.STALE_FACTS
    )


STEPS = ["ask", "answer", "agree", "refuse", "approve", "change facts", "write"]


@given(st.lists(st.sampled_from(STEPS), max_size=40))
def test_writes_never_outnumber_the_times_the_caller_agreed(steps: list[str]) -> None:
    ledger = new_ledger()
    turn, revision, agreed, written = 0, 1, 0, 0
    for step in steps:
        current = proposal(revision=revision)
        try:
            if step == "ask":
                turn += 1
                ledger.question_asked(turn, NOTE, question())
            elif step == "answer":
                ledger.question_answered(turn, (speech(),))
            elif step in ("agree", "refuse"):
                yes = step == "agree"
                ledger.record_confirmation(answer(agreed=yes, turn=turn, revision=revision))
                agreed += yes
            elif step == "approve":
                ledger.record_verdict(current, verdict(current))
            elif step == "change facts":
                revision += 1
                ledger.facts_are_at(revision)
            else:
                ledger.reserve(current)
                written += 1
        except Blocked:
            continue

    assert written <= agreed


# Speech after a yes


def test_speech_after_a_yes_withdraws_it() -> None:
    ledger = approved_ledger()

    ledger.caller_spoke()

    assert refusal(lambda: ledger.reserve(proposal())) is BlockReason.NOT_CONFIRMED


def test_speech_after_a_write_is_reserved_stops_it() -> None:
    ledger = approved_ledger()
    ledger.reserve(proposal())

    ledger.caller_spoke()

    assert refusal(lambda: ledger.still_reserved(proposal())) is BlockReason.CALLER_SPOKE


def test_releasing_a_write_stopped_by_speech_does_not_bring_the_yes_back() -> None:
    ledger = approved_ledger()
    ledger.reserve(proposal())
    ledger.caller_spoke()

    ledger.release(proposal())

    assert refusal(lambda: ledger.reserve(proposal())) is BlockReason.NOT_CONFIRMED


def test_speech_does_not_hide_that_the_caller_said_no() -> None:
    ledger = approved_ledger()
    ledger.reserve(proposal())
    ledger.record_confirmation(
        Confirmation(action_fingerprint=NOTE.fingerprint, facts_revision=1, agreed=False, turn=1)
    )

    ledger.caller_spoke()

    assert refusal(lambda: ledger.still_reserved(proposal())) is BlockReason.NOT_CONFIRMED
