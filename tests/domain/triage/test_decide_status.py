"""DESK-RECORDS-2026 section 1 and DESK-AUTH-2026 sections 5 and 6: status, then maybe a note."""

import pytest
from support.book import real_book
from support.triage import CONFIG, employee, ticket

from deskagent.contracts import (
    CaseType,
    EmployeeId,
    HandOff,
    HandoffReason,
    NoteAction,
    Outcome,
    Proceed,
)
from deskagent.domain.authority import Authority
from deskagent.domain.triage.authority_handoff import refuse_request_for_other, refuse_ticket
from deskagent.domain.triage.decide_status import StatusCase, decide_status


def case(**changes: object) -> StatusCase:
    base = StatusCase(
        need_number=2,
        facts_revision=4,
        ticket=ticket("IT-2310", group="GRP-ACCESS"),
        by_delegate=False,
        declined=False,
    )
    return base.model_copy(update=changes)


def proceeded(**changes: object) -> Proceed:
    decision = decide_status(case(**changes), real_book(), CONFIG)
    assert isinstance(decision, Proceed)
    return decision


def test_decide_status_proposes_a_note_on_the_ticket() -> None:
    assert proceeded().write == NoteAction(ticket_ref="IT-2310")


def test_decide_status_is_an_update_of_an_existing_ticket() -> None:
    assert proceeded().outcome is Outcome.UPDATE_EXISTING


def test_decide_status_is_a_status_follow_up() -> None:
    assert proceeded().case_type is CaseType.STATUS_FOLLOWUP


def test_decide_status_reference_is_the_ticket_and_next_owner_its_group() -> None:
    decision = proceeded()

    assert (decision.reference, decision.next_owner) == ("IT-2310", "GRP-ACCESS")


def test_decide_status_reports_the_tickets_resource_as_the_service() -> None:
    assert proceeded().service_id == "RES-1"


def test_decide_status_cites_the_follow_up_rule() -> None:
    assert [rule.rule_id for rule in proceeded().rules] == ["records.1"]


def test_decide_status_for_a_delegate_also_cites_the_delegate_rule() -> None:
    assert [rule.rule_id for rule in proceeded(by_delegate=True).rules] == ["records.1", "auth.5"]


def test_decide_status_declined_note_is_status_only() -> None:
    assert proceeded(declined=True).outcome is Outcome.STATUS_ONLY


def test_decide_status_declined_note_makes_no_write() -> None:
    assert proceeded(declined=True).write is None


def test_decide_status_declined_note_still_names_the_ticket_and_its_group() -> None:
    decision = proceeded(declined=True)

    assert (decision.reference, decision.next_owner) == ("IT-2310", "GRP-ACCESS")


def test_decide_status_blocked_rule_hands_off() -> None:
    decision = decide_status(case(), real_book(reword=("DESK-RECORDS-2026", "1")), CONFIG)

    assert isinstance(decision, HandOff) and decision.reason is HandoffReason.CANNOT_DECIDE


@pytest.mark.parametrize("authority", [Authority.NOT_AUTHORIZED, Authority.UNKNOWN])
def test_refuse_ticket_without_authority_hands_off_to_the_app_queue(authority: Authority) -> None:
    decision = refuse_ticket(authority, real_book(), CaseType.STATUS_FOLLOWUP, 2, 4)

    assert decision == HandOff(
        need_number=2,
        facts_revision=4,
        outcome=Outcome.SECURE_HANDOFF,
        case_type=CaseType.STATUS_FOLLOWUP,
        queue="Q-APP-FOLLOWUP",
        reason=HandoffReason.NOT_AUTHORIZED,
        rules=decision.rules,
    )


def test_refuse_ticket_cites_the_other_persons_ticket_rule() -> None:
    decision = refuse_ticket(Authority.NOT_AUTHORIZED, real_book(), CaseType.STATUS_FOLLOWUP, 2, 4)

    assert [rule.rule_id for rule in decision.rules] == ["auth.6"]


def test_refuse_ticket_with_a_blocked_rule_still_hands_off_with_no_citation() -> None:
    book = real_book(reword=("DESK-AUTH-2026", "6"))

    decision = refuse_ticket(Authority.NOT_AUTHORIZED, book, CaseType.STATUS_FOLLOWUP, 2, 4)

    assert (decision.queue, decision.rules) == ("Q-APP-FOLLOWUP", ())


def test_refuse_ticket_for_an_allowed_caller_is_a_programming_error() -> None:
    with pytest.raises(ValueError, match="allowed"):
        refuse_ticket(Authority.ALLOWED, real_book(), CaseType.STATUS_FOLLOWUP, 2, 4)


@pytest.mark.parametrize("state", ["fulfilled", "closed", "rejected", "something_new"])
def test_decide_status_on_a_ticket_that_takes_no_more_notes_is_status_only(state: str) -> None:
    decision = proceeded(ticket=ticket("IT-2310", state=state))

    assert (decision.outcome, decision.write) == (Outcome.STATUS_ONLY, None)


def test_decide_status_on_a_finished_ticket_still_names_the_ticket_and_its_group() -> None:
    decision = proceeded(ticket=ticket("IT-2310", state="closed", group="GRP-ACCESS"))

    assert (decision.reference, decision.next_owner) == ("IT-2310", "GRP-ACCESS")


@pytest.mark.parametrize("state", ["pending_owner", "in_fulfillment", "open"])
def test_decide_status_on_an_open_ticket_proposes_a_note(state: str) -> None:
    assert proceeded(ticket=ticket("IT-2310", state=state)).outcome is Outcome.UPDATE_EXISTING


def test_refuse_request_for_someone_else_by_a_registered_delegate_is_the_delegate_reason() -> None:
    decision = refuse_request_for_other(
        EmployeeId("EMP-2"),
        employee(EmployeeId("EMP-1"), delegates=("EMP-2",)),
        real_book(),
        1,
        4,
        CaseType.SERVICE_REQUEST,
    )

    assert decision.reason is HandoffReason.DELEGATE_CANNOT_REQUEST


@pytest.mark.parametrize(
    "target", [None, employee(EmployeeId("EMP-1"))], ids=["unknown", "no delegates"]
)
def test_refuse_request_for_someone_else_by_anyone_else_is_not_authorized(target: object) -> None:
    decision = refuse_request_for_other(
        EmployeeId("EMP-2"), target, real_book(), 1, 4, CaseType.SERVICE_REQUEST
    )  # type: ignore[arg-type]

    assert decision.reason is HandoffReason.NOT_AUTHORIZED


def test_refuse_request_for_someone_else_cites_the_delegate_rule_and_goes_to_the_app_queue() -> (
    None
):
    decision = refuse_request_for_other(
        EmployeeId("EMP-2"), None, real_book(), 1, 4, CaseType.SERVICE_REQUEST
    )

    assert ([rule.rule_id for rule in decision.rules], decision.queue) == (
        ["auth.5"],
        "Q-APP-FOLLOWUP",
    )


def test_refuse_request_for_someone_else_with_a_blocked_rule_still_refuses() -> None:
    book = real_book(reword=("DESK-AUTH-2026", "5"))

    decision = refuse_request_for_other(
        EmployeeId("EMP-2"), None, book, 1, 4, CaseType.SERVICE_REQUEST
    )

    assert (decision.queue, decision.rules) == ("Q-APP-FOLLOWUP", ())
