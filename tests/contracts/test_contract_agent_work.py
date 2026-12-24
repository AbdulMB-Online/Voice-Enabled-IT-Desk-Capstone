"""What the orchestrator hands Triage, Ticket and the Critic."""

import pytest
from pydantic import ValidationError

from deskagent.contracts import (
    CallFacts,
    CriticCode,
    HandedOff,
    IdentityResult,
    NoteAction,
    Receipt,
    TicketRef,
    TriageRequest,
    Verification,
    WriteKind,
    Written,
)

FACTS = CallFacts.model_validate(
    {
        "call_id": "CALL-1",
        "revision": 1,
        "channel": "phone",
        "started_at": "2026-09-03T13:04:00",
        "needs": [{"number": 1, "statement": "needs help"}],
    }
)
RECEIPT = Receipt(
    call_id="CALL-1",
    kind=WriteKind.NOTE,
    reference="NOTE-1",
    action_fingerprint=NoteAction(ticket_ref=TicketRef("IT-1")).fingerprint,
)


def test_triage_request_must_be_about_a_need_the_facts_hold() -> None:
    with pytest.raises(ValidationError):
        TriageRequest(facts=FACTS, need_number=2)


def test_triage_request_names_no_caller_before_identity_has_run() -> None:
    assert TriageRequest(facts=FACTS, need_number=1).caller is None


def test_triage_request_names_no_caller_after_a_denied_push() -> None:
    denied = IdentityResult(verification=Verification.DENIED, attempts=1)

    assert TriageRequest(facts=FACTS, need_number=1, identity=denied).caller is None


def test_triage_request_names_the_verified_caller() -> None:
    verified = IdentityResult(
        verification=Verification.VERIFIED_PUSH, employee_id="EMP-1", attempts=1
    )

    assert TriageRequest(facts=FACTS, need_number=1, identity=verified).caller == "EMP-1"


def test_triage_request_differs_once_the_critic_has_refused() -> None:
    first = TriageRequest(facts=FACTS, need_number=1)

    assert first != first.model_copy(update={"refused_for": (CriticCode.WRONG_TARGET,)})


def test_written_carries_the_reference_the_call_reports() -> None:
    assert Written(receipt=RECEIPT, reference="IT-1").reference == "IT-1"


def test_handed_off_without_a_receipt_is_not_confirmed() -> None:
    assert not HandedOff(queue="Q-1", reason="cannot_decide", receipt=None).confirmed


def test_handed_off_with_a_receipt_is_confirmed() -> None:
    assert HandedOff(queue="Q-1", reason="cannot_decide", receipt=RECEIPT).confirmed
