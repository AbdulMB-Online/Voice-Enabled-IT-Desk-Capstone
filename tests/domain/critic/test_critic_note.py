"""DESK-RECORDS-2026 section 1 and DESK-ACCESS-2026 sections 2 and 5: a note on a ticket."""

from typing import Any

import pytest
from support.call_agents import detail
from support.critic import ACCESS_NEED, CONFIG, NOTE, OWN_NEED, STATUS_NEED, need_in, review, ticket

from deskagent.contracts import CriticCode, NoteAction
from deskagent.domain.critic.note import NoteRecords, check_note

SAID: dict[str, Any] = {"statement": "any news on my request"}
OTHER = ticket(ticket_ref="IT-1009")


def codes(
    need: dict[str, Any],
    *,
    text: str = "Voice desk note on IT-1001.",
    state: str = "pending_owner",
    subject: str = "RES-1",
    number: str = "E10001",
    others: tuple[Any, ...] = (),
) -> tuple[CriticCode, ...]:
    asked = review(NOTE, need, text=text)
    write = asked.proposal.action
    assert isinstance(write, NoteAction)
    held = ticket(state=state, subject_id=subject)
    records = NoteRecords(ticket=held, requester_number=number, listed=(held, *others))
    return check_note(write, need_in(asked), asked.proposal.text, records, CONFIG)


@pytest.mark.parametrize(
    "need",
    [STATUS_NEED, ACCESS_NEED, SAID],
    ids=["by-number", "by-workspace", "the-only-open-ticket"],
)
def test_note_on_the_ticket_the_caller_means_passes(need: dict[str, Any]) -> None:
    assert codes(need) == ()


def test_note_by_number_does_not_mind_other_open_tickets() -> None:
    assert codes(STATUS_NEED, others=(OTHER,)) == ()


@pytest.mark.parametrize(
    "need",
    [
        {**STATUS_NEED, "ticket_ref": detail("IT-1002")},
        {**STATUS_NEED, "ticket_ref": detail("IT-1001", "heard")},
        {**ACCESS_NEED, "resource": detail("RES-2")},
        OWN_NEED,
        {**ACCESS_NEED, "principal": detail("E10002")},
    ],
    ids=["another-number", "heard-only", "another-workspace", "a-service", "another-person"],
)
def test_note_on_another_ticket_is_refused(need: dict[str, Any]) -> None:
    assert codes(need) == (CriticCode.WRONG_TARGET,)


def test_note_for_the_person_the_caller_named_passes() -> None:
    assert codes({**ACCESS_NEED, "principal": detail("E10002")}, number="E10002") == ()


@pytest.mark.parametrize(
    "need",
    [SAID, {**SAID, "resource": detail("RES-1")}, ACCESS_NEED],
    ids=["nothing-named", "status-of-a-workspace", "access-to-a-workspace"],
)
def test_note_is_refused_when_the_ticket_could_be_another(need: dict[str, Any]) -> None:
    assert codes(need, others=(OTHER,)) == (CriticCode.MISSING_EVIDENCE,)


BOTH_NAMED = {**SAID, "resource": detail("RES-1"), "service": detail("SVC-1")}


def test_note_on_a_named_workspace_does_not_mind_a_ticket_for_its_service() -> None:
    """The workspace says which ticket is meant, as it does for Triage."""
    about_the_service = ticket(ticket_ref="IT-1009", subject_id="SVC-1")

    assert codes(BOTH_NAMED, others=(about_the_service,)) == ()


def test_note_on_the_service_ticket_is_refused_when_a_workspace_was_named() -> None:
    assert codes(BOTH_NAMED, subject="SVC-1") == (CriticCode.WRONG_TARGET,)


def test_note_on_the_ticket_of_a_named_service_passes() -> None:
    assert codes({**SAID, "service": detail("SVC-1")}, subject="SVC-1") == ()


@pytest.mark.parametrize(
    "named",
    [
        {"resource": detail("RES-2", "heard")},
        {"resource": detail("RES-1", "heard")},
        {"service": detail("SVC-1", "heard")},
        {"resource": detail("RES-2", "heard"), "service": detail("RES-1")},
    ],
    ids=["another-workspace", "this-workspace", "a-service", "with-a-service-agreed"],
)
def test_note_is_refused_when_what_it_is_about_was_only_heard(named: dict[str, Any]) -> None:
    """Even for the only open ticket: the caller may mean one that is not there."""
    assert codes({**SAID, **named}) == (CriticCode.MISSING_EVIDENCE,)


def test_note_by_number_does_not_need_the_workspace_agreed() -> None:
    assert codes({**STATUS_NEED, "resource": detail("RES-1", "heard")}) == ()


def test_note_on_an_agreed_workspace_does_not_need_the_service_agreed() -> None:
    need = {**SAID, "resource": detail("RES-1"), "service": detail("SVC-1", "heard")}

    assert codes(need) == ()


@pytest.mark.parametrize(
    "changes",
    [{"subject_id": "RES-2"}, {"state": "closed"}],
    ids=["another-workspace", "finished"],
)
def test_note_does_not_mind_a_ticket_the_caller_cannot_mean(changes: dict[str, Any]) -> None:
    other = ticket(ticket_ref="IT-1009", **changes)

    assert codes({**SAID, "resource": detail("RES-1")}, others=(other,)) == ()


@pytest.mark.parametrize("state", ["closed", "fulfilled", "never_seen_before"])
def test_note_on_a_ticket_that_is_not_open_is_refused(state: str) -> None:
    assert codes(STATUS_NEED, state=state) == (CriticCode.POLICY_MISMATCH,)


@pytest.mark.parametrize(
    ("status", "text", "expected"),
    [
        ("confirmed", "Note on IT-1001. Needed by 16:30.", ()),
        ("confirmed", "Note on IT-1001.", (CriticCode.WRONG_FIELDS,)),
        ("heard", "Note on IT-1001. Needed by 16:30.", (CriticCode.WRONG_FIELDS,)),
    ],
    ids=["kept", "dropped", "not-agreed"],
)
def test_note_must_hold_the_deadline_the_caller_agreed_to(
    status: str, text: str, expected: tuple[CriticCode, ...]
) -> None:
    need = {**STATUS_NEED, "deadline": detail("16:30", status)}

    assert codes(need, text=text) == expected
