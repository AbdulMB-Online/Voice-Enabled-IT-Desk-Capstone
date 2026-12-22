from typing import Any

import pytest
from pydantic import ValidationError

from deskagent.contracts import (
    WRITE_ACTION,
    CallId,
    ConfirmAction,
    HandoffAction,
    NoteAction,
    QueueId,
    RedactedText,
    TicketAction,
    TicketRef,
    WriteProposal,
)

REQUEST: dict[str, Any] = {
    "kind": "ticket",
    "type": "request",
    "requester_id": "EMP-6931",
    "subject_id": "RES-451",
    "assignee_group": "GRP-ACCESS",
    "access_level": "read-only",
    "approver_id": "EMP-9807",
}
INCIDENT_TICKET: dict[str, Any] = {
    "kind": "ticket",
    "type": "incident",
    "requester_id": "EMP-6931",
    "subject_id": "RES-451",
    "assignee_group": "GRP-IAM",
}


def request(**changes: Any) -> TicketAction:
    return TicketAction.model_validate({**REQUEST, **changes})


def proposal(
    action: TicketAction, text: str = "New access request.", revision: int = 1
) -> WriteProposal:
    return WriteProposal(
        call_id=CallId("CALL-B011"),
        need_number=1,
        facts_revision=revision,
        action=action,
        text=RedactedText(text),
    )


@pytest.mark.parametrize("missing", ["access_level", "approver_id"])
def test_ticket_action_request_without_approval_details_is_refused(missing: str) -> None:
    data = {key: value for key, value in REQUEST.items() if key != missing}

    with pytest.raises(ValidationError, match="request"):
        TicketAction.model_validate(data)


def test_ticket_action_incident_with_an_access_level_is_refused() -> None:
    with pytest.raises(ValidationError, match="incident"):
        TicketAction.model_validate({**INCIDENT_TICKET, "access_level": "read-only"})


def test_note_action_cannot_carry_an_access_level() -> None:
    with pytest.raises(ValidationError, match="extra_forbidden"):
        NoteAction.model_validate(
            {"kind": "note", "ticket_ref": "IT-1", "access_level": "read-only"}
        )


@pytest.mark.parametrize(
    ("data", "confirm", "target"),
    [
        ({"kind": "note", "ticket_ref": "IT-1"}, ConfirmAction.ADD_NOTE, "IT-1"),
        (REQUEST, ConfirmAction.CREATE_TICKET, "RES-451"),
        (
            {"kind": "incident", "service_id": "SVC-1", "site_id": "SITE-1", "affected_count": 3},
            ConfirmAction.OPEN_INCIDENT,
            "SVC-1",
        ),
        (
            {"kind": "report", "incident_ref": "INC-1", "affected_count": 1},
            ConfirmAction.LINK_INCIDENT,
            "INC-1",
        ),
    ],
    ids=["note", "ticket", "incident", "report"],
)
def test_write_action_names_what_the_caller_must_confirm(
    data: dict[str, Any], confirm: ConfirmAction, target: str
) -> None:
    action = WRITE_ACTION.validate_python(data)

    assert (action.confirm_action, action.target) == (confirm, target)


def test_handoff_action_needs_no_confirmation() -> None:
    assert HandoffAction(queue=QueueId("Q-SECOPS")).confirm_action is None


def test_handoff_action_target_is_its_queue() -> None:
    assert HandoffAction(queue=QueueId("Q-SECOPS")).target == "Q-SECOPS"


def test_note_action_fingerprint_differs_between_tickets() -> None:
    first = NoteAction(ticket_ref=TicketRef("IT-1"))
    second = NoteAction(ticket_ref=TicketRef("IT-2"))

    assert first.fingerprint != second.fingerprint


def test_ticket_action_fingerprint_is_the_same_for_the_same_write() -> None:
    assert request().fingerprint == request().fingerprint


@pytest.mark.parametrize(
    "change",
    [{"access_level": "contributor"}, {"approver_id": "EMP-1"}, {"deadline": "11:00"}],
)
def test_ticket_action_fingerprint_changes_with_any_field(change: dict[str, str]) -> None:
    assert request(**change).fingerprint != request().fingerprint


def test_write_proposal_fingerprint_changes_with_the_text() -> None:
    assert proposal(request(), "one").fingerprint != proposal(request(), "two").fingerprint


def test_write_proposal_fingerprint_changes_with_the_facts_revision() -> None:
    assert proposal(request(), revision=2).fingerprint != proposal(request()).fingerprint
