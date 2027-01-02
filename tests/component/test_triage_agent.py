"""Triage's reads and its refusals, on a small world (VOI-20)."""

from datetime import datetime
from typing import Any

import pytest
from support.book import real_book
from support.loader import load_world
from support.triage import CONFIG
from support.unread import KeptUnread
from support.world import ANA, BEN, CLEO, small_dataset

from deskagent.adapters.fake import FakeDesk, ScriptedLLM, fake_ports
from deskagent.agents.triage import Triage, TriagePorts, UnknownNeed
from deskagent.contracts import (
    Agent,
    CallContext,
    CallFacts,
    CallId,
    CaseType,
    Decision,
    DetailWanted,
    EmployeeId,
    HandOff,
    HandoffReason,
    NeedMore,
    Outcome,
    Proceed,
    RedactedText,
    Slot,
    Unresolved,
)
from deskagent.contracts.enums import BlockReason, DetailStatus
from deskagent.ports import Blocked, InvalidRequest, NotFound, ServiceUnreachable, TicketReader

STARTED = datetime(2026, 9, 3, 13, 4)


def facts(statement: str = "hello", *, heard: tuple[str, ...] = (), **details: object) -> CallFacts:
    """`heard` names the details the caller has not yet agreed to."""
    wrapped = {
        name: {
            "value": value,
            "status": DetailStatus.HEARD if name in heard else DetailStatus.CONFIRMED,
            "turn": 1,
        }
        for name, value in details.items()
    }
    need = {"number": 1, "statement": statement}
    return CallFacts.model_validate(
        {
            "call_id": "CALL-APP",
            "revision": 2,
            "channel": "app",
            "started_at": STARTED,
            "needs": [{**need, **wrapped}],
        }
    )


def agent(
    call_id: str = "CALL-APP",
    caller: str = ANA,
    tickets: TicketReader | None = None,
    *,
    second_ticket: bool = False,
    extra_tickets: dict[str, str] | None = None,
    only_closed: bool = False,
) -> tuple[Triage, CallContext, FakeDesk]:
    data: dict[str, Any] = small_dataset()
    if second_ticket:  # the same workspace, so a request with no number is ambiguous
        data["tickets"]["IT-1003"] = {**data["tickets"]["IT-1001"], "ticket_ref": "IT-1003"}
    for ref, state in (extra_tickets or {}).items():
        data["tickets"][ref] = {**data["tickets"]["IT-1001"], "ticket_ref": ref, "state": state}
    if only_closed:
        data["tickets"]["IT-1001"]["state"] = "closed"
    desk = FakeDesk(load_world(data))
    desk.set_caller(CallId(call_id), EmployeeId(caller))
    desk.start_call(CallId(call_id))
    ports = fake_ports(desk)
    reader = tickets or ports.tickets
    triage_ports = TriagePorts(
        ports.directory,
        ports.catalog,
        reader,
        ports.personal,
        ports.incidents,
        ports.knowledge,
        ScriptedLLM(),
        KeptUnread(),
    )
    triage = Triage(triage_ports, CONFIG)
    return triage, CallContext(call_id=CallId(call_id), client=Agent.TRIAGE), desk


async def decide(
    triage: Triage,
    context: CallContext,
    given: CallFacts,
    caller: str | None = ANA,
    unresolved: Unresolved | None = None,
) -> Decision:
    who = EmployeeId(caller) if caller else None
    return await triage.decide(context, given, 1, real_book(STARTED), who, unresolved=unresolved)


class Stub:
    """A ticket reader whose first read fails the way a guard or the service might."""

    def __init__(self, error: Exception, requester: str = CLEO) -> None:
        self._error = error
        self._requester = requester

    async def routing(self, context: CallContext, ref: str) -> Any:
        raise self._error

    async def ticket(self, context: CallContext, ref: str) -> Any:
        raise self._error

    async def tickets_for(self, context: CallContext, requester_id: str) -> Any:
        raise self._error


async def test_decide_without_a_verified_caller_hands_off_as_not_authorized() -> None:
    triage, context, _ = agent()

    decision = await decide(triage, context, facts(ticket_ref="IT-1001"), caller=None)

    assert isinstance(decision, HandOff) and decision.reason is HandoffReason.NOT_AUTHORIZED


async def test_decide_for_a_need_the_facts_do_not_hold_is_an_error() -> None:
    triage, context, _ = agent()

    with pytest.raises(UnknownNeed):
        await triage.decide(context, facts(ticket_ref="IT-1001"), 7, real_book(STARTED), ANA)


async def test_decide_status_for_a_ticket_that_does_not_exist_hands_off_as_not_authorized() -> None:
    triage, context, _ = agent()

    decision = await decide(triage, context, facts(ticket_ref="IT-9999"))

    assert isinstance(decision, HandOff) and decision.reason is HandoffReason.NOT_AUTHORIZED


async def test_decide_status_cannot_tell_a_missing_ticket_from_someone_elses() -> None:
    triage, context, _ = agent()

    missing = await decide(triage, context, facts(ticket_ref="IT-9999"))
    someone_elses = await decide(triage, context, facts(ticket_ref="IT-1002"))

    assert isinstance(missing, HandOff) and isinstance(someone_elses, HandOff)
    assert (missing.reason, missing.queue, missing.outcome, missing.rules) == (
        someone_elses.reason,
        someone_elses.queue,
        someone_elses.outcome,
        someone_elses.rules,
    )


async def test_decide_status_for_a_registered_delegate_cites_the_delegate_rule() -> None:
    triage, context, _ = agent("CALL-DELEGATE", BEN)

    decision = await decide(triage, context, facts(ticket_ref="IT-1001"), caller=BEN)

    assert isinstance(decision, Proceed)
    assert [rule.rule_id for rule in decision.rules] == ["records.1", "auth.5"]


async def test_decide_status_for_someone_elses_ticket_hands_off_as_not_authorized() -> None:
    triage, context, _ = agent()

    decision = await decide(triage, context, facts(ticket_ref="IT-1002"))

    assert isinstance(decision, HandOff) and decision.reason is HandoffReason.NOT_AUTHORIZED


async def test_decide_status_for_someone_elses_ticket_reads_nothing_it_may_not() -> None:
    triage, context, desk = agent()

    await decide(triage, context, facts(ticket_ref="IT-1002"))

    assert desk.violations == []


async def test_decide_status_for_a_requester_the_directory_lacks_is_refused() -> None:
    class Orphan(Stub):
        async def routing(self, context: CallContext, ref: str) -> Any:
            return type("Routing", (), {"requester_id": "EMP-404"})()

    triage, context, _ = agent(tickets=Orphan(NotFound()))

    decision = await decide(triage, context, facts(ticket_ref="IT-1001"))

    assert isinstance(decision, HandOff) and decision.reason is HandoffReason.NOT_AUTHORIZED


async def test_decide_when_a_guard_blocks_a_read_hands_off_as_not_authorized() -> None:
    triage, context, _ = agent(tickets=Stub(Blocked(BlockReason.NOT_AUTHORIZED)))

    decision = await decide(triage, context, facts(ticket_ref="IT-1001"))

    assert isinstance(decision, HandOff) and decision.reason is HandoffReason.NOT_AUTHORIZED


async def test_decide_status_when_a_guard_blocks_the_ticket_read_still_cites_the_ticket_rule() -> (
    None
):
    triage, context, _ = agent(tickets=Stub(Blocked(BlockReason.NOT_AUTHORIZED)))

    decision = await decide(triage, context, facts(ticket_ref="IT-1002"))

    assert isinstance(decision, HandOff) and [r.rule_id for r in decision.rules] == ["auth.6"]


async def test_decide_access_when_a_guard_blocks_a_read_hands_off_with_no_citation() -> None:
    triage, context, _ = agent(tickets=Stub(Blocked(BlockReason.NOT_AUTHORIZED)))

    decision = await decide(triage, context, facts(resource="RES-1", access_level="read-only"))

    assert isinstance(decision, HandOff) and decision.rules == ()


async def test_decide_while_no_history_can_be_kept_hands_off_as_dependency_down() -> None:
    """The caller may be allowed. It is the desk that cannot look right now."""
    triage, context, _ = agent(tickets=Stub(Blocked(BlockReason.CANNOT_KEEP_RECORDS)))

    decision = await decide(triage, context, facts(ticket_ref="IT-1001"))

    assert isinstance(decision, HandOff) and decision.reason is HandoffReason.DEPENDENCY_DOWN


async def test_decide_when_the_service_cannot_be_reached_hands_off_as_dependency_down() -> None:
    triage, context, _ = agent(tickets=Stub(ServiceUnreachable()))

    decision = await decide(triage, context, facts(ticket_ref="IT-1001"))

    assert isinstance(decision, HandOff) and decision.reason is HandoffReason.DEPENDENCY_DOWN


async def test_decide_status_for_a_person_who_does_not_exist_is_refused_like_one_who_does() -> None:
    triage, context, _ = agent("CALL-DELEGATE", BEN)

    unknown = await decide(triage, context, facts("check on it", principal="E99999"), BEN)
    no_delegate = await decide(triage, context, facts("check on it", principal="E10003"), BEN)

    assert isinstance(unknown, HandOff) and unknown == no_delegate


async def test_decide_status_for_a_delegate_finds_the_person_by_number() -> None:
    triage, context, _ = agent("CALL-DELEGATE", BEN)

    decision = await decide(
        triage, context, facts("please check on it", principal="E10001", resource="RES-1"), BEN
    )

    assert isinstance(decision, Proceed) and decision.outcome is Outcome.UPDATE_EXISTING


async def test_decide_status_with_several_tickets_for_a_workspace_asks_for_the_number() -> None:
    triage, context, _ = agent(second_ticket=True)

    decision = await decide(triage, context, facts("check my request", resource="RES-1"))

    assert decision == NeedMore(
        need_number=1, facts_revision=2, wanted=DetailWanted(slot=Slot.TICKET_REF)
    )


async def test_decide_a_need_with_nothing_in_it_asks_which_workspace() -> None:
    triage, context, _ = agent()

    decision = await decide(triage, context, facts())

    assert decision == NeedMore(
        need_number=1, facts_revision=2, wanted=DetailWanted(slot=Slot.RESOURCE)
    )


async def test_decide_a_level_with_no_workspace_asks_which_workspace() -> None:
    triage, context, _ = agent()

    decision = await decide(triage, context, facts(access_level="read-only"))

    assert decision == NeedMore(
        need_number=1, facts_revision=2, wanted=DetailWanted(slot=Slot.RESOURCE)
    )


async def test_decide_access_for_an_unknown_workspace_hands_off_as_not_found() -> None:
    triage, context, _ = agent()

    decision = await decide(triage, context, facts(resource="RES-404", access_level="read-only"))

    assert isinstance(decision, HandOff) and decision.reason is HandoffReason.RECORD_NOT_FOUND


async def test_decide_status_by_person_for_someone_who_is_no_delegate_is_refused() -> None:
    triage, context, _ = agent("CALL-DELEGATE", BEN)

    decision = await decide(triage, context, facts("check on it", principal="E10003"), BEN)

    assert isinstance(decision, HandOff) and decision.reason is HandoffReason.NOT_AUTHORIZED


async def test_decide_status_by_person_for_someone_who_is_no_delegate_reads_nothing_private() -> (
    None
):
    triage, context, desk = agent("CALL-DELEGATE", BEN)

    await decide(triage, context, facts("check on it", principal="E10003"), BEN)

    assert desk.violations == []


async def test_decide_status_for_a_workspace_with_no_tickets_hands_off_as_not_found() -> None:
    triage, context, _ = agent()

    decision = await decide(triage, context, facts("check my request", resource="RES-9"))

    assert isinstance(decision, HandOff) and decision.reason is HandoffReason.RECORD_NOT_FOUND


async def test_decide_when_the_service_rejects_a_reference_hands_off_instead_of_failing() -> None:
    triage, context, _ = agent(tickets=Stub(InvalidRequest()))

    decision = await decide(triage, context, facts(ticket_ref="ticket twelve"))

    assert isinstance(decision, HandOff) and decision.reason is HandoffReason.CANNOT_DECIDE


OPENED = "it is about the access ticket i opened last week"


async def test_decide_status_for_a_ticket_the_caller_already_has_needs_no_status_word() -> None:
    triage, context, _ = agent()

    decision = await decide(triage, context, facts(OPENED, resource="RES-1"))

    assert isinstance(decision, Proceed) and (decision.reference, decision.case_type) == (
        "IT-1001",
        CaseType.STATUS_FOLLOWUP,
    )


async def test_decide_a_ticket_the_caller_says_they_have_but_do_not_still_asks_for_the_level() -> (
    None
):
    """Their records decide, not the words."""
    triage, context, _ = agent(only_closed=True)

    decision = await decide(triage, context, facts(OPENED, resource="RES-1"))

    assert decision == NeedMore(
        need_number=1, facts_revision=2, wanted=DetailWanted(slot=Slot.ACCESS_LEVEL)
    )


@pytest.mark.parametrize(
    ("given", "case_type"),
    [
        ({"statement": "where is my request"}, CaseType.STATUS_FOLLOWUP),
        ({"statement": OPENED, "resource": "RES-1"}, CaseType.STATUS_FOLLOWUP),
        ({"statement": "my request [withheld]", "resource": "RES-1"}, CaseType.SERVICE_REQUEST),
        (
            {"statement": "my request", "resource": "RES-1", "access_level": "contributor"},
            CaseType.SERVICE_REQUEST,
        ),
        ({"statement": "i need a workspace", "resource": "RES-1"}, CaseType.SERVICE_REQUEST),
    ],
    ids=["their ticket", "their access ticket", "words withheld", "a level", "no ticket said"],
)
async def test_decide_for_an_unverified_caller_takes_the_case_type_from_their_words(
    given: dict[str, str], case_type: CaseType
) -> None:
    triage, context, _ = agent()
    statement = given.pop("statement")

    decision = await decide(triage, context, facts(statement, **given), caller=None)

    assert isinstance(decision, HandOff) and decision.case_type is case_type


async def test_decide_status_by_workspace_prefers_the_one_open_ticket_over_a_closed_one() -> None:
    triage, context, _ = agent(extra_tickets={"IT-1004": "closed"})

    decision = await decide(triage, context, facts("check my request", resource="RES-1"))

    assert isinstance(decision, Proceed) and decision.reference == "IT-1001"


async def test_decide_status_by_workspace_with_only_a_closed_ticket_reports_it_with_no_note() -> (
    None
):
    triage, context, _ = agent(only_closed=True)

    decision = await decide(triage, context, facts("check my request", resource="RES-1"))

    assert isinstance(decision, Proceed) and (decision.outcome, decision.write) == (
        Outcome.STATUS_ONLY,
        None,
    )


async def test_decide_status_by_workspace_with_two_open_tickets_asks_for_the_number() -> None:
    triage, context, _ = agent(second_ticket=True, extra_tickets={"IT-1004": "closed"})

    decision = await decide(triage, context, facts("check my request", resource="RES-1"))

    assert isinstance(decision, NeedMore)


@pytest.mark.parametrize(
    ("heard", "details", "slot"),
    [
        ("ticket_ref", {"ticket_ref": "IT-1001"}, Slot.TICKET_REF),
        ("principal", {"principal": "E10001"}, Slot.PRINCIPAL),
        ("resource", {"resource": "RES-1", "access_level": "read-only"}, Slot.RESOURCE),
        ("access_level", {"resource": "RES-1", "access_level": "read-only"}, Slot.ACCESS_LEVEL),
        (
            "deadline",
            {"resource": "RES-1", "access_level": "read-only", "deadline": "14:30"},
            Slot.DEADLINE,
        ),
    ],
)
async def test_decide_asks_again_for_a_detail_the_caller_has_not_agreed_to(
    heard: str, details: dict[str, object], slot: Slot
) -> None:
    triage, context, _ = agent("CALL-DELEGATE", BEN)

    decision = await decide(triage, context, facts("check", heard=(heard,), **details), BEN)

    assert decision == NeedMore(need_number=1, facts_revision=2, wanted=DetailWanted(slot=slot))


async def test_decide_reads_nothing_while_a_detail_is_still_unconfirmed() -> None:
    triage, context, desk = agent()

    await decide(triage, context, facts(heard=("ticket_ref",), ticket_ref="IT-1002"))

    assert desk.requests == []


async def test_decide_uses_a_keyed_detail_as_confirmed() -> None:
    triage, context, _ = agent()
    given = facts(ticket_ref="IT-1001").model_copy(deep=True)
    keyed = given.needs[0].ticket_ref.model_copy(update={"status": DetailStatus.KEYED})  # type: ignore[union-attr]
    need = given.needs[0].model_copy(update={"ticket_ref": keyed})

    decision = await decide(triage, context, given.model_copy(update={"needs": (need,)}))

    assert isinstance(decision, Proceed) and decision.reference == "IT-1001"


async def test_decide_a_delegates_new_request_hands_off_as_delegate_cannot_request() -> None:
    triage, context, _ = agent("CALL-DELEGATE", BEN)
    request = facts(principal="E10001", resource="RES-1", access_level="read-only")

    decision = await decide(triage, context, request, BEN)

    assert (
        isinstance(decision, HandOff) and decision.reason is HandoffReason.DELEGATE_CANNOT_REQUEST
    )


async def test_decide_a_delegates_new_request_cites_the_delegate_rule() -> None:
    triage, context, _ = agent("CALL-DELEGATE", BEN)
    request = facts(principal="E10001", resource="RES-1", access_level="read-only")

    decision = await decide(triage, context, request, BEN)

    assert isinstance(decision, HandOff) and [r.rule_id for r in decision.rules] == ["auth.5"]


@pytest.mark.parametrize("principal", ["E10003", "E99999"], ids=["not their delegate", "unknown"])
async def test_decide_a_request_for_someone_the_caller_does_not_act_for_is_not_authorized(
    principal: str,
) -> None:
    triage, context, _ = agent("CALL-DELEGATE", BEN)
    request = facts(principal=principal, resource="RES-1", access_level="read-only")

    decision = await decide(triage, context, request, BEN)

    assert isinstance(decision, HandOff) and decision.reason is HandoffReason.NOT_AUTHORIZED


async def test_decide_a_request_naming_the_caller_as_the_principal_is_not_refused() -> None:
    triage, context, _ = agent()
    request = facts(principal="E10001", resource="RES-1", access_level="contributor")

    decision = await decide(triage, context, request)

    assert isinstance(decision, Proceed)


async def test_decide_a_delegates_request_with_no_level_yet_is_refused_before_a_note() -> None:
    triage, context, _ = agent("CALL-DELEGATE", BEN)
    request = facts("i need access to larch field for ana", principal="E10001", resource="RES-1")

    decision = await decide(triage, context, request, BEN)

    assert (
        isinstance(decision, HandOff) and decision.reason is HandoffReason.DELEGATE_CANNOT_REQUEST
    )


async def test_decide_a_keyed_deadline_is_read_back_before_it_is_used() -> None:
    triage, context, _ = agent()
    given = facts(resource="RES-1", access_level="read-only")
    deadline = {"value": "16:30", "status": DetailStatus.KEYED, "turn": 1}
    need = given.needs[0].model_dump() | {"deadline": deadline}
    keyed = CallFacts.model_validate(given.model_dump() | {"needs": [need]})

    decision = await decide(triage, context, keyed)

    assert decision == NeedMore(
        need_number=1, facts_revision=2, wanted=DetailWanted(slot=Slot.DEADLINE)
    )


def given_twice(ticket: str) -> tuple[CallFacts, Unresolved]:
    """A number the desk may not read back, so the caller has not agreed to it."""
    words = Unresolved(slot=Slot.TICKET_REF, said=RedactedText(ticket))
    return facts(heard=("ticket_ref",), ticket_ref=ticket), words


@pytest.mark.parametrize("ticket", ["IT-1002", "IT-7777"], ids=["somebody else's", "missing"])
async def test_decide_a_ticket_given_twice_is_refused_with_the_authority_rule(ticket: str) -> None:
    triage, context, _ = agent()
    given, words = given_twice(ticket)

    decision = await decide(triage, context, given, unresolved=words)

    assert isinstance(decision, HandOff) and (
        decision.reason,
        [rule.policy_id for rule in decision.rules],
    ) == (HandoffReason.NOT_AUTHORIZED, ["DESK-AUTH-2026"])


async def test_decide_a_ticket_given_twice_but_never_agreed_to_is_not_read() -> None:
    """The caller's own. The desk could have read its number back, so something is wrong."""
    triage, context, _ = agent()
    given, words = given_twice("IT-1001")

    decision = await decide(triage, context, given, unresolved=words)

    assert isinstance(decision, HandOff) and decision.reason is HandoffReason.CANNOT_DECIDE


async def test_decide_a_heard_ticket_is_asked_for_when_other_words_were_unresolved() -> None:
    triage, context, _ = agent()
    laptop = Unresolved(slot=Slot.DEVICE, said=RedactedText("the old one"))

    decision = await decide(triage, context, given_twice("IT-1002")[0], unresolved=laptop)

    assert decision == NeedMore(
        need_number=1, facts_revision=2, wanted=DetailWanted(slot=Slot.TICKET_REF)
    )


@pytest.mark.parametrize("person", ["E10003", "E99999"], ids=["another person", "unknown"])
async def test_decide_a_ticket_number_settles_whose_ticket_it_is(person: str) -> None:
    """A name that was misheard, or never agreed to, does not cost the caller their own ticket."""
    triage, context, _ = agent()
    given = facts(heard=("principal",), ticket_ref="IT-1001", principal=person)

    decision = await decide(triage, context, given)

    assert isinstance(decision, Proceed) and decision.reference == "IT-1001"


async def test_decide_naming_the_owner_of_a_ticket_does_not_open_it() -> None:
    triage, context, _ = agent()
    given = facts(heard=("principal",), ticket_ref="IT-1002", principal="E10003")

    decision = await decide(triage, context, given)

    assert isinstance(decision, HandOff) and decision.reason is HandoffReason.NOT_AUTHORIZED


async def test_decide_a_ticket_with_a_workspace_only_heard_still_asks_about_the_workspace() -> None:
    triage, context, _ = agent()
    given = facts(heard=("resource",), ticket_ref="IT-1001", resource="RES-1")

    decision = await decide(triage, context, given)

    assert decision == NeedMore(
        need_number=1, facts_revision=2, wanted=DetailWanted(slot=Slot.RESOURCE)
    )


async def test_decide_a_note_asks_about_a_deadline_the_caller_has_not_agreed_to() -> None:
    """It goes into the note, so it is read back first (DESK-RECORDS-2026 section 2)."""
    triage, context, _ = agent()
    given = facts(heard=("deadline",), ticket_ref="IT-1001", deadline="15:00")

    decision = await decide(triage, context, given)

    assert decision == NeedMore(
        need_number=1, facts_revision=2, wanted=DetailWanted(slot=Slot.DEADLINE)
    )


async def test_decide_a_status_that_takes_no_note_does_not_ask_about_the_deadline() -> None:
    triage, context, _ = agent(only_closed=True)
    given = facts(heard=("deadline",), ticket_ref="IT-1001", deadline="15:00")

    decision = await decide(triage, context, given)

    assert isinstance(decision, Proceed) and decision.outcome is Outcome.STATUS_ONLY


async def test_decide_a_workspace_with_the_callers_open_request_is_a_follow_up_on_it() -> None:
    """They named no access level, and the words alone do not say that it is about a ticket."""
    triage, context, _ = agent()
    given = facts("i put in a request a while ago and lost the number", resource="RES-1")

    decision = await decide(triage, context, given)

    assert isinstance(decision, Proceed) and (decision.reference, decision.case_type) == (
        "IT-1001",
        CaseType.STATUS_FOLLOWUP,
    )


@pytest.mark.parametrize(
    "statement", ["i need access to a workspace", "[withheld]", "my request [withheld]"]
)
async def test_decide_a_level_is_still_asked_for_unless_the_words_rule_out_new_access(
    statement: str,
) -> None:
    """They have an open request, but asked for access, or part of what they said was withheld."""
    triage, context, _ = agent()

    decision = await decide(triage, context, facts(statement, resource="RES-1"))

    assert decision == NeedMore(
        need_number=1, facts_revision=2, wanted=DetailWanted(slot=Slot.ACCESS_LEVEL)
    )


async def test_decide_a_workspace_with_no_open_request_still_asks_for_the_level() -> None:
    triage, context, _ = agent(only_closed=True)
    given = facts("i put in a request a while ago and lost the number", resource="RES-1")

    decision = await decide(triage, context, given)

    assert decision == NeedMore(
        need_number=1, facts_revision=2, wanted=DetailWanted(slot=Slot.ACCESS_LEVEL)
    )
