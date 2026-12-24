"""DESK-ACCESS-2026 sections 1 to 5: a new request, a note on an open one, or a handoff."""

from datetime import date

import pytest
from support.book import real_book
from support.triage import ANA, CALL_DATE, CONFIG, COVER, OWNER, RES, employee, resource, ticket

from deskagent.contracts import (
    AccessLevel,
    ClockTime,
    DetailWanted,
    Entitlement,
    HandOff,
    HandoffReason,
    NeedMore,
    NoteAction,
    Outcome,
    Proceed,
    Slot,
    TicketAction,
)
from deskagent.domain.triage.decide_access import AccessCase, decide_access

LOST = "Removed in error by a bulk cleanup; no owner decision recorded"
OWNER_REMOVED = "Removed by the workspace owner at project close"


def case(**changes: object) -> AccessCase:
    base = AccessCase(
        need_number=1,
        facts_revision=3,
        caller=ANA,
        resource=resource(),
        owner=employee(),
        entitlements=(),
        tickets=(),
        level=AccessLevel.READ_ONLY,
        deadline=None,
        call_date=CALL_DATE,
        declined=False,
    )
    return base.model_copy(update=changes)


def entitlement(removed: str | None, reason: str | None, level=AccessLevel.READ_ONLY):
    return Entitlement(
        employee_id=ANA,
        resource_id=RES,
        level=level,
        granted=date(2026, 1, 1),
        removed=date.fromisoformat(removed) if removed else None,
        removed_reason=reason,
    )


def test_decide_access_never_held_and_no_open_request_is_a_new_request() -> None:
    decision = decide_access(case(), real_book(), CONFIG)

    assert isinstance(decision, Proceed) and decision.outcome is Outcome.NEW_REQUEST


def test_decide_access_new_request_writes_the_ticket_for_the_caller_with_the_owner_approving() -> (
    None
):
    decision = decide_access(case(), real_book(), CONFIG)

    assert isinstance(decision, Proceed) and decision.write == TicketAction(
        type="request",
        requester_id=ANA,
        subject_id=RES,
        assignee_group="GRP-ACCESS",
        access_level=AccessLevel.READ_ONLY,
        approver_id=OWNER,
    )


def test_decide_access_new_request_names_the_access_queue_as_next_owner() -> None:
    decision = decide_access(case(), real_book(), CONFIG)

    assert isinstance(decision, Proceed) and decision.next_owner == "GRP-ACCESS"


def test_decide_access_new_request_reports_the_resource_as_the_service() -> None:
    decision = decide_access(case(), real_book(), CONFIG)

    assert isinstance(decision, Proceed) and decision.service_id == RES


def test_decide_access_new_request_carries_the_decisions_need_and_revision() -> None:
    decision = decide_access(case(), real_book(), CONFIG)

    assert (decision.need_number, decision.facts_revision) == (1, 3)


def test_decide_access_new_request_cites_the_new_access_and_prior_access_rules() -> None:
    decision = decide_access(case(), real_book(), CONFIG)

    assert isinstance(decision, Proceed)
    assert [rule.rule_id for rule in decision.rules] == ["access.1", "access.3"]


def test_decide_access_deadline_goes_on_the_ticket_and_cites_the_deadline_rule() -> None:
    decision = decide_access(case(deadline=ClockTime("14:30")), real_book(), CONFIG)

    assert isinstance(decision, Proceed) and isinstance(decision.write, TicketAction)
    assert (decision.write.deadline, decision.rules[-1].rule_id) == ("14:30", "access.5")


def test_decide_access_owner_on_leave_makes_the_delegate_approver_the_approver() -> None:
    leave = {"from": "2026-11-09", "to": "2026-11-17", "delegate_approver": COVER}

    decision = decide_access(case(owner=employee(leave=leave)), real_book(), CONFIG)

    assert isinstance(decision, Proceed) and isinstance(decision.write, TicketAction)
    assert decision.write.approver_id == COVER


def test_decide_access_owner_removed_the_access_is_a_new_request_citing_the_lost_access_rule() -> (
    None
):
    entitlements = (entitlement("2026-05-01", OWNER_REMOVED),)

    decision = decide_access(case(entitlements=entitlements), real_book(), CONFIG)

    assert isinstance(decision, Proceed) and decision.outcome is Outcome.NEW_REQUEST
    assert [rule.rule_id for rule in decision.rules] == ["access.1", "access.4"]


def test_decide_access_held_at_a_lower_level_is_a_new_request() -> None:
    entitlements = (entitlement(None, None, AccessLevel.READ_ONLY),)

    decision = decide_access(
        case(entitlements=entitlements, level=AccessLevel.CONTRIBUTOR), real_book(), CONFIG
    )

    assert isinstance(decision, Proceed) and decision.outcome is Outcome.NEW_REQUEST


def test_decide_access_already_held_at_the_same_level_hands_off() -> None:
    entitlements = (entitlement(None, None),)

    decision = decide_access(case(entitlements=entitlements), real_book(), CONFIG)

    assert isinstance(decision, HandOff) and decision.reason is HandoffReason.CANNOT_DECIDE


def test_decide_access_lost_with_no_owner_decision_hands_off_until_the_incident_branch_exists() -> (
    None
):
    entitlements = (entitlement("2026-05-01", LOST),)

    decision = decide_access(case(entitlements=entitlements), real_book(), CONFIG)

    assert isinstance(decision, HandOff) and decision.reason is HandoffReason.CANNOT_DECIDE


def test_decide_access_open_request_for_the_same_resource_gets_a_note() -> None:
    decision = decide_access(case(tickets=(ticket("IT-7"),)), real_book(), CONFIG)

    assert isinstance(decision, Proceed) and decision.outcome is Outcome.UPDATE_EXISTING
    assert decision.write == NoteAction(ticket_ref="IT-7") and decision.reference == "IT-7"


def test_decide_access_note_on_an_open_request_cites_the_existing_request_rule() -> None:
    decision = decide_access(case(tickets=(ticket("IT-7"),)), real_book(), CONFIG)

    assert isinstance(decision, Proceed) and [rule.rule_id for rule in decision.rules] == [
        "access.2"
    ]


def test_decide_access_note_on_an_open_request_goes_to_that_tickets_group() -> None:
    decision = decide_access(
        case(tickets=(ticket("IT-7", group="GRP-OTHER"),)), real_book(), CONFIG
    )

    assert isinstance(decision, Proceed) and decision.next_owner == "GRP-OTHER"


def test_decide_access_different_level_on_an_open_request_is_still_one_request() -> None:
    decision = decide_access(
        case(tickets=(ticket("IT-7"),), level=AccessLevel.CONTRIBUTOR), real_book(), CONFIG
    )

    assert isinstance(decision, Proceed) and decision.outcome is Outcome.UPDATE_EXISTING


def test_decide_access_declined_note_is_status_only_with_no_write() -> None:
    decision = decide_access(case(tickets=(ticket("IT-7"),), declined=True), real_book(), CONFIG)

    assert isinstance(decision, Proceed) and decision.outcome is Outcome.STATUS_ONLY
    assert decision.write is None and decision.reference == "IT-7"


def test_decide_access_declined_note_cites_the_follow_up_rule_too() -> None:
    decision = decide_access(case(tickets=(ticket("IT-7"),), declined=True), real_book(), CONFIG)

    assert isinstance(decision, Proceed) and [rule.rule_id for rule in decision.rules] == [
        "access.2",
        "records.1",
    ]


@pytest.mark.parametrize("state", ["fulfilled", "closed", "rejected"])
def test_decide_access_finished_request_does_not_block_a_new_one(state: str) -> None:
    decision = decide_access(case(tickets=(ticket(state=state),)), real_book(), CONFIG)

    assert isinstance(decision, Proceed) and decision.outcome is Outcome.NEW_REQUEST


def test_decide_access_without_a_level_asks_for_it() -> None:
    decision = decide_access(case(level=None), real_book(), CONFIG)

    assert decision == NeedMore(
        need_number=1, facts_revision=3, wanted=DetailWanted(slot=Slot.ACCESS_LEVEL)
    )


def test_decide_access_level_the_workspace_does_not_offer_asks_again() -> None:
    only_read = resource((AccessLevel.READ_ONLY,))

    decision = decide_access(
        case(resource=only_read, level=AccessLevel.CONTRIBUTOR), real_book(), CONFIG
    )

    assert isinstance(decision, NeedMore)


def test_decide_access_blocked_rule_hands_off_and_never_decides() -> None:
    decision = decide_access(case(), real_book(reword=("DESK-ACCESS-2026", "1")), CONFIG)

    assert isinstance(decision, HandOff) and decision.reason is HandoffReason.CANNOT_DECIDE


def test_decide_access_blocked_rule_hands_off_to_the_policy_books_queue() -> None:
    decision = decide_access(case(), real_book(started_at=None), CONFIG)

    assert isinstance(decision, HandOff) and decision.queue == "Q-APP-FOLLOWUP"


def test_decide_access_blocked_rule_on_the_note_path_hands_off() -> None:
    book = real_book(reword=("DESK-ACCESS-2026", "2"))

    decision = decide_access(case(tickets=(ticket("IT-7"),)), book, CONFIG)

    assert isinstance(decision, HandOff) and decision.reason is HandoffReason.CANNOT_DECIDE


def test_decide_access_declined_on_a_new_request_still_proposes_it() -> None:
    """A no to a new request is the orchestrator's to handle: no outcome fits it (G07)."""
    decision = decide_access(case(declined=True), real_book(), CONFIG)

    assert isinstance(decision, Proceed) and decision.outcome is Outcome.NEW_REQUEST
