"""DESK-ACCESS-2026 section 4: the covering migration incident, a note, or a ticket for GRP-IAM."""

from datetime import datetime

import pytest
from support.book import real_book
from support.triage import ANA, CONFIG, RES, resource, ticket

from deskagent.contracts import (
    CaseType,
    ComponentId,
    HandOff,
    Incident,
    IncidentRef,
    NoteAction,
    Outcome,
    Proceed,
    ReportAction,
    TicketAction,
    TicketType,
)
from deskagent.domain.triage.incident_match import Verdict
from deskagent.domain.triage.lost_access import (
    LostCase,
    covering,
    decide_lost_access,
    open_on,
)
from deskagent.domain.waves import waves_named

AT = datetime(2026, 8, 3, 9, 0)
PLATFORM = ComponentId("CMP-1")


@pytest.mark.parametrize(
    ("text", "waves"),
    [
        ("Workspace migration wave 7: access lost after the move", {7}),
        ("Workspace migration wave 2 and 12: members missing access", {2, 12}),
        ("After migration waves 2, 5 and 12, some members lost access", {2, 5, 12}),
        ("Migration wave 3 - members missing access", {3}),
        ("After wave 5, some members lost access they held before the move.", {5}),
        ("After migration wave 7, some members lost access. No owner asked for it.", {7}),
        ("Some members lost access during the migration", set()),
        ("Migration wave 2 and 12: access lost. After migration wave 2 and 12, some did.", {2, 12}),
        # What went wrong is often said with a "not". That leaves no wave out.
        ("Migration wave 6: permissions not copied across", {6}),
        ("Wave 6: access was never restored. Members in wave 6 cannot get in.", {6}),
        ("After wave 6, members are without access", {6}),
        # One wave may be followed by what happened to it.
        ("Members of workspaces in migration wave 6 lost access after the move", {6}),
        ("Wave 6: memberships not carried over. Members in wave 6 can't get in.", {6}),
        ("Members in wave 6 no longer have access to their workspaces", {6}),
    ],
)
def test_waves_named_reads_the_numbers(text: str, waves: set[int]) -> None:
    assert waves_named(text) == waves


@pytest.mark.parametrize(
    "text",
    [
        "access lost after migration wave seven",
        "access lost in the second migration wave",
        "migration waves 2 to 5",
        "migration waves 2-5",
        "migration wave 2 and later",
        "migration wave 7, 12 members affected",
        "migration waves 2 as well as 5",
        "migration waves 2 plus 5",
        "migration waves 2; 5",
        "migration waves 2 (and 5)",
        "migration waves 2 and five",
        "migration waves 2 along with five",
        "migration waves 2 and also five",
        "migration waves 2, then five",
        "migration wave 2 and the fifth",
        "migration waves 2. Also 5.",
        "migration wave 7. Affects 6 sites.",
        "migration waves 2 or 3",
        "migration wave 2 or later",
        "migration wave 2 or above",
        "migration wave 2 and before",
        "migration wave 2+",
        "migration wave 2 and 12 members lost access",
        "migration waves 2, 5 and 12 people are affected",
        "Wave 8 is not affected",
        "migration wave 3 and beyond",
        "up to wave 5",
        "up to and including wave 5",
        "through wave 5",
        "before wave 5",
        "until workspace migration wave 5",
        "all workspaces below wave 5",
        "every workspace from wave 5",
        "Migration wave 7: access lost. Wave 5 is fine.",
        "Wave 8 isn't affected",
        "all workspaces except wave 8",
        "wave 8 is unaffected",
        "Migration wave 2: access lost. Wave 8 was excluded.",
        "wave 8: not affected",
        "wave 8 - no impact",
        "wave 8: not in scope",
        "Migration wave 2: access lost. Not wave 8.",
        "Migration wave 2: access lost, apart from wave 8.",
        "Members in wave 6 with 14 others lost access",
        "Members in wave 6 are fine",
        # A "not" clears a wave unless it says what went wrong.
        "Migration wave 4: access lost. Migration wave 6: users did not lose access.",
        "Wave 4 lost access. Wave 6 access was not removed.",
        "Wave 4 lost access. Wave 6 has no problems.",
        "Wave 4 lost access. Wave 6 has no access problems.",
        "Wave 4 lost access. Wave 6 came through without access problems.",
        "Wave 4 lost access. Wave 6 was never touched.",
    ],
)
def test_waves_named_cannot_read(text: str) -> None:
    assert waves_named(text) is None


def incident(ref: str = "INC-1", title: str = "migration wave 2", **changed: object) -> Incident:
    given = {
        "incident_ref": ref,
        "title": title,
        "summary": "Some members lost access.",
        "component_id": PLATFORM,
        "sites": (),
        "opened_at": datetime(2026, 7, 7, 7, 0),
        "resolved_at": None,
        "status": "open",
        "owner_group": "GRP-PLATFORM",
    }
    return Incident.model_validate(given | changed)


@pytest.mark.parametrize(
    ("changed", "kept"),
    [
        ({}, 1),
        ({"component_id": "CMP-9"}, 0),
        ({"opened_at": datetime(2026, 8, 3, 9, 1)}, 0),
        ({"resolved_at": datetime(2026, 8, 3, 8, 59)}, 0),
        ({"resolved_at": datetime(2026, 8, 3, 9, 1)}, 1),
    ],
)
def test_open_on_keeps_incidents_open_on_a_dependency(changed: dict, kept: int) -> None:
    assert len(open_on([incident(**changed)], {PLATFORM}, AT)) == kept


def test_covering_finds_the_incident_naming_the_wave() -> None:
    found = covering([incident("INC-1", "migration wave 4"), incident("INC-2")], 2)

    assert isinstance(found, Incident) and found.incident_ref == "INC-2"


@pytest.mark.parametrize(
    ("incidents", "verdict"),
    [
        ([], Verdict.NO_MATCH),
        ([incident(title="migration wave 4")], Verdict.NO_MATCH),
        ([incident("INC-1"), incident("INC-2")], Verdict.CANNOT_TELL),
        ([incident("INC-1"), incident("INC-2", "migration wave two")], Verdict.CANNOT_TELL),
        ([incident(summary="Also the next wave.")], Verdict.CANNOT_TELL),
    ],
)
def test_covering_without_one_clear_incident(incidents: list[Incident], verdict: Verdict) -> None:
    assert covering(incidents, 2) is verdict


def case(**changed: object) -> LostCase:
    given = {
        "need_number": 1,
        "facts_revision": 1,
        "caller": ANA,
        "resource": resource(),
        "incident": None,
        "tickets": (),
        "deadline": None,
        "declined": False,
    }
    return LostCase.model_validate(given | changed)


def decide(**changed: object) -> Proceed:
    decision = decide_lost_access(case(**changed), real_book(AT), CONFIG)
    assert isinstance(decision, Proceed)
    return decision


def lost_ticket(ref: str = "IT-1", **changed: object):
    return ticket(ref, group="GRP-IAM").model_copy(update={"type": TicketType.INCIDENT, **changed})


def test_lost_access_covered_reports_one_person_to_the_incident() -> None:
    decision = decide(incident=incident())

    assert (decision.outcome, decision.case_type, decision.write, decision.next_owner) == (
        Outcome.LINK_INCIDENT,
        CaseType.INCIDENT,
        ReportAction(incident_ref=IncidentRef("INC-1"), affected_count=1),
        "GRP-PLATFORM",
    )


def test_lost_access_uncovered_opens_an_incident_ticket_for_identity() -> None:
    decision = decide()

    assert (decision.outcome, decision.case_type, decision.write) == (
        Outcome.ROUTE_SPECIALIST,
        CaseType.INCIDENT,
        TicketAction(
            type=TicketType.INCIDENT,
            requester_id=ANA,
            subject_id=RES,
            assignee_group=CONFIG.iam_group,
        ),
    )


def test_lost_access_records_the_deadline_on_the_ticket() -> None:
    write = decide(deadline="16:30").write

    assert isinstance(write, TicketAction) and write.deadline == "16:30"


def test_lost_access_with_an_open_incident_ticket_adds_a_note() -> None:
    decision = decide(tickets=(lost_ticket(),))

    assert (decision.outcome, decision.write, decision.reference) == (
        Outcome.UPDATE_EXISTING,
        NoteAction(ticket_ref="IT-1"),
        "IT-1",
    )


def test_lost_access_note_declined_is_status_only_with_no_write() -> None:
    decision = decide(tickets=(lost_ticket(),), declined=True)

    assert (decision.outcome, decision.write) == (Outcome.STATUS_ONLY, None)


@pytest.mark.parametrize(
    "changed",
    [
        {"type": TicketType.REQUEST},
        {"state": "closed"},
        {"subject_id": "RES-9"},
        {"requester_id": "EMP-9"},
    ],
)
def test_lost_access_another_ticket_does_not_stand_in(changed: dict) -> None:
    decision = decide(tickets=(lost_ticket(**changed),))

    assert decision.outcome is Outcome.ROUTE_SPECIALIST


def test_lost_access_with_two_open_incident_tickets_hands_off() -> None:
    both = (lost_ticket("IT-1"), lost_ticket("IT-2"))

    assert isinstance(decide_lost_access(case(tickets=both), real_book(AT), CONFIG), HandOff)


@pytest.mark.parametrize(
    "changed",
    [
        {},
        {"incident": incident()},
        {"tickets": (lost_ticket(),)},
        {"tickets": (lost_ticket(),), "declined": True},
    ],
)
def test_lost_access_before_the_policy_is_in_force_hands_off(changed: dict) -> None:
    early = real_book(datetime(2026, 6, 30, 9, 0))

    assert isinstance(decide_lost_access(case(**changed), early, CONFIG), HandOff)


def test_lost_access_cites_the_deadline_rule_on_a_report() -> None:
    rules = decide(incident=incident(), deadline="16:30").rules

    assert [rule.rule_id for rule in rules] == ["access.4", "access.5"]
