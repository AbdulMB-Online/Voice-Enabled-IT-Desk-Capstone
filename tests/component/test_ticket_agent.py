"""The Ticket agent behind the real gateway, on the fake service (VOI-21)."""

from dataclasses import replace

import pytest
from support.book import real_book
from support.faults import Faulty
from support.gateway import NOTE, STARTED, GuardedWorld, blocked, speech

from deskagent.agents.ticket import (
    HandedOff,
    Rebuild,
    StaleDecision,
    Ticket,
    TicketPorts,
    Written,
)
from deskagent.contracts import (
    AccessLevel,
    Agent,
    BlockReason,
    CallContext,
    CallFacts,
    CaseType,
    ConfirmableWrite,
    EmployeeId,
    HandOff,
    HandoffAction,
    HandoffReason,
    IncidentAction,
    IncidentRef,
    InformTurn,
    NoteAction,
    Outcome,
    Proceed,
    QueueId,
    RedactedText,
    ReportAction,
    ResourceId,
    RuleRef,
    ServiceId,
    TicketAction,
    WriteKind,
    WriteProposal,
)
from deskagent.domain.ticket.text import record_text
from deskagent.ports import (
    Blocked,
    CircuitOpen,
    InvalidRequest,
    ServiceUnreachable,
    StoreUnavailable,
    WriteAnswerLost,
    WriteOutcomeUnknown,
)

RULE = RuleRef(rule_id="r", policy_id="DESK-RECORDS-2026", section="1", section_hash="h")
NOTE_TEXT = "Voice desk note on IT-1001. The caller asked for this to be added."
REQUEST = TicketAction.model_validate(
    {
        "type": "request",
        "requester_id": "EMP-1001",
        "subject_id": "RES-1",
        "assignee_group": "GRP-ACCESS",
        "access_level": "contributor",
        "approver_id": "EMP-1003",
    }
)


def agent(world: GuardedWorld) -> Ticket:
    ports = world.ports(Agent.TICKET)
    return Ticket(TicketPorts(ports.tickets, ports.incidents, ports.writes))


def proceed(write: ConfirmableWrite | None = NOTE, revision: int = 1) -> Proceed:
    return Proceed(
        need_number=1,
        facts_revision=revision,
        outcome=Outcome.UPDATE_EXISTING if write else Outcome.STATUS_ONLY,
        case_type=CaseType.STATUS_FOLLOWUP,
        write=write,
        rules=(RULE,),
    )


async def send(world: GuardedWorld, facts: CallFacts, proposal: WriteProposal) -> object:
    ticket = agent(world)
    context = world.context(Agent.TICKET)
    return await ticket.send(context, facts, proposal, real_book(STARTED))


async def ready(
    world: GuardedWorld, action: ConfirmableWrite = NOTE, text: str = NOTE_TEXT
) -> tuple[CallFacts, WriteProposal]:
    """A proposal with the caller's yes and the Critic's approval, as the orchestrator leaves it."""
    facts = await world.facts()
    proposal = world.proposal(action, text)
    await world.agree(action)
    await world.review(proposal)
    return facts, proposal


async def signed_in(call: str = "CALL-APP", **faults: list[Exception | None]) -> tuple:
    world = GuardedWorld(call)
    port = Faulty(world.service.ticket_writes, **faults)
    world.service = replace(world.service, ticket_writes=port)
    world.connect()
    await world.started()
    return world, port


def made(world: GuardedWorld, kind: WriteKind = WriteKind.NOTE) -> int:
    return len(world.desk.written(world.call_id, kind))


def handed(result: object) -> HandoffReason | None:
    return result.reason if isinstance(result, HandedOff) else None


def reference(result: object) -> str | None:
    return result.reference if isinstance(result, Written) else None


# propose


async def test_propose_note_builds_the_whole_proposal() -> None:
    world, _ = await signed_in()
    facts = await world.facts()

    expected = world.proposal(NOTE, f"{NOTE_TEXT} Confirmed with the caller: people affected: 3.")
    assert agent(world).propose(proceed(), facts) == expected


@pytest.mark.parametrize(
    ("status", "ending"),
    [("confirmed", "be added. Needed by 16:30. Confirmed"), ("heard", "to be added.")],
)
async def test_propose_note_states_only_a_confirmed_deadline(status: str, ending: str) -> None:
    world, _ = await signed_in()
    facts = await world.facts(deadline="16:30", status=status)

    assert ending in agent(world).propose(proceed(), facts).text


async def test_propose_without_a_write_gives_nothing() -> None:
    world, _ = await signed_in()
    facts = await world.facts()

    assert agent(world).propose(proceed(None), facts) is None


async def test_propose_from_old_facts_is_refused() -> None:
    world, _ = await signed_in()
    facts = await world.facts(revision=2)

    with pytest.raises(StaleDecision):
        agent(world).propose(proceed(revision=1), facts)


# send


async def test_send_gives_the_ticket_as_the_reference_of_a_note() -> None:
    world, _ = await signed_in()

    assert reference(await send(world, *await ready(world))) == "IT-1001"


async def test_send_without_the_callers_yes_is_blocked() -> None:
    world, _ = await signed_in()
    facts = await world.facts()

    assert await blocked(send(world, facts, world.proposal(NOTE, NOTE_TEXT))) is (
        BlockReason.NOT_CONFIRMED
    )


async def test_send_after_a_lost_answer_finds_the_note() -> None:
    world, _ = await signed_in("CALL-LOSTACK")

    assert reference(await send(world, *await ready(world))) == "IT-1001"


async def test_send_after_a_lost_answer_never_records_twice() -> None:
    world, _ = await signed_in("CALL-LOSTACK")

    await send(world, *await ready(world))

    assert made(world) == 1


async def test_send_resends_a_note_proved_absent() -> None:
    world, _ = await signed_in(add_note=[WriteOutcomeUnknown()])

    await send(world, *await ready(world))

    assert made(world) == 1


async def test_send_never_sends_a_third_time() -> None:
    world, port = await signed_in(add_note=[WriteOutcomeUnknown()] * 3)

    await send(world, *await ready(world))

    assert port.calls == ["add_note", "add_note"]


async def test_send_hands_off_when_both_answers_are_lost() -> None:
    world, _ = await signed_in(add_note=[WriteOutcomeUnknown()] * 2)

    assert handed(await send(world, *await ready(world))) is HandoffReason.DEPENDENCY_DOWN


async def test_send_hands_off_when_the_lookup_fails() -> None:
    world, _ = await signed_in(add_note=[WriteOutcomeUnknown()])
    reads = Faulty(world.service.tickets, ticket=[None, ServiceUnreachable()])
    facts, proposal = await ready(world)
    ticket = Ticket(
        TicketPorts(reads, world.ports(Agent.TICKET).incidents, world.ports(Agent.TICKET).writes)
    )

    result = await ticket.send(world.context(Agent.TICKET), facts, proposal, real_book(STARTED))

    assert handed(result) is HandoffReason.DEPENDENCY_DOWN


async def test_send_tries_once_more_when_the_request_never_left() -> None:
    world, _ = await signed_in(add_note=[ServiceUnreachable()])

    assert reference(await send(world, *await ready(world))) == "IT-1001"


async def test_send_hands_off_when_the_service_stays_unreachable() -> None:
    world, _ = await signed_in(add_note=[ServiceUnreachable()] * 2)

    assert handed(await send(world, *await ready(world))) is HandoffReason.DEPENDENCY_DOWN


async def test_send_hands_off_a_write_the_breaker_held_back() -> None:
    world, _ = await signed_in(add_note=[CircuitOpen()])

    assert handed(await send(world, *await ready(world))) is HandoffReason.DEPENDENCY_DOWN


async def test_send_never_tries_again_after_the_breaker_held_the_write_back() -> None:
    world, port = await signed_in(add_note=[CircuitOpen()])

    await send(world, *await ready(world))

    assert port.calls == ["add_note"]


async def test_send_hands_off_a_refused_write() -> None:
    world, _ = await signed_in(add_note=[InvalidRequest()])

    assert handed(await send(world, *await ready(world))) is HandoffReason.CANNOT_DECIDE


async def test_send_never_resends_a_refused_write() -> None:
    world, port = await signed_in(add_note=[InvalidRequest()])

    await send(world, *await ready(world))

    assert port.calls == ["add_note"]


async def test_send_offers_plain_text_when_the_text_is_blocked() -> None:
    world, _ = await signed_in()
    facts, proposal = await ready(world, text="Note about 99887 things.")

    result = await send(world, facts, proposal)

    assert result == Rebuild(
        proposal=world.proposal(NOTE, "Added by the voice desk at the caller's request.")
    )


async def test_send_keeps_the_deadline_in_the_plain_text() -> None:
    world, _ = await signed_in()
    facts = await world.facts(deadline="16:30")
    proposal = world.proposal(NOTE, "Note about 99887 things.")
    await world.agree(NOTE)
    await world.review(proposal)

    result = await send(world, facts, proposal)

    assert isinstance(result, Rebuild) and result.proposal.text.endswith("Needed by 16:30.")


async def test_send_hands_off_when_the_plain_text_is_blocked_too() -> None:
    world, _ = await signed_in()
    facts, proposal = await ready(world, text="Added by the voice desk at the caller's request.")
    world.call._guard.outgoing.suspect(words=["desk"])

    assert handed(await send(world, facts, proposal)) is HandoffReason.CANNOT_DECIDE


# every other kind of write is looked up the same way


async def read_parties(world: GuardedWorld) -> None:
    """The reads Triage makes first, which is where the IDs in a request come from."""
    ports = world.ports(Agent.TRIAGE)
    context = world.context(Agent.TRIAGE)
    for employee in ("EMP-1001", "EMP-1003"):
        await ports.directory.employee(context, EmployeeId(employee))
    await ports.catalog.resource(context, ResourceId("RES-1"))
    await ports.catalog.routing_targets(context)
    await ports.catalog.service(context, ServiceId("SVC-1"))
    await ports.catalog.sites(context)
    await ports.incidents.incidents(context)


async def lost(action: ConfirmableWrite) -> tuple[GuardedWorld, object]:
    world, _ = await signed_in("CALL-LOSTACK")
    await read_parties(world)
    facts = await world.facts()
    proposal = agent(world).propose(proceed(action), facts)
    await world.agree(action)
    await world.review(proposal)
    return world, await send(world, facts, proposal)


async def test_send_finds_a_new_ticket_after_a_lost_answer() -> None:
    world, result = await lost(REQUEST)

    assert reference(result) == world.desk.written(world.call_id, WriteKind.TICKET)[0].reference


async def test_send_finds_a_new_incident_after_a_lost_answer() -> None:
    action = IncidentAction.model_validate(
        {"service_id": "SVC-1", "site_id": "SITE-1", "affected_count": 3}
    )

    world, result = await lost(action)

    assert reference(result) == world.desk.written(world.call_id, WriteKind.INCIDENT)[0].reference


async def test_send_gives_the_incident_as_the_reference_of_a_report() -> None:
    action = ReportAction(incident_ref=IncidentRef("INC-100"), affected_count=3)

    _, result = await lost(action)

    assert reference(result) == "INC-100"


# handoffs


def decision() -> HandOff:
    return HandOff(
        need_number=1,
        facts_revision=1,
        outcome=Outcome.SECURE_HANDOFF,
        case_type=CaseType.STATUS_FOLLOWUP,
        queue=QueueId("Q-APP-FOLLOWUP"),
        reason=HandoffReason.NOT_AUTHORIZED,
    )


async def test_hand_off_sends_triages_queue() -> None:
    world, _ = await signed_in()

    await agent(world).hand_off(decision())

    assert [w.target for w in world.desk.written(world.call_id, WriteKind.HANDOFF)] == [
        "Q-APP-FOLLOWUP"
    ]


async def test_hand_off_that_fails_has_no_receipt() -> None:
    world = GuardedWorld()
    broken = Faulty(world.service.handoffs, hand_off=[ServiceUnreachable()] * 2)
    world.service = replace(world.service, handoffs=broken)
    world.connect()
    await world.started()

    result = await agent(world).hand_off(decision())

    assert result == HandedOff(
        queue=QueueId("Q-APP-FOLLOWUP"),
        reason=HandoffReason.NOT_AUTHORIZED,
        receipt=None,
        never_left=True,
    )


# failing closed


async def send_through(
    world: GuardedWorld, **faults: list[Exception | None]
) -> tuple[object, list[str]]:
    facts, proposal = await ready(world)
    ports = world.ports(Agent.TICKET)
    writes = Faulty(ports.writes, **faults)
    ticket = Ticket(TicketPorts(ports.tickets, ports.incidents, writes))
    result = await ticket.send(world.context(Agent.TICKET), facts, proposal, real_book(STARTED))
    return result, writes.calls


@pytest.mark.parametrize(
    ("faults", "reason"),
    [
        ({"write": [StoreUnavailable()]}, HandoffReason.DEPENDENCY_DOWN),
        ({"write": [Blocked(BlockReason.NOT_AUTHORIZED)]}, HandoffReason.CANNOT_DECIDE),
        (
            {"write": [Blocked(BlockReason.CANNOT_KEEP_RECORDS)]},
            HandoffReason.DEPENDENCY_DOWN,
        ),
        (
            {"write": [WriteOutcomeUnknown()], "not_found": [StoreUnavailable()]},
            HandoffReason.DEPENDENCY_DOWN,
        ),
    ],
    ids=["journal_down", "not_authorized", "no_history", "cannot_settle"],
)
async def test_send_hands_off_and_stops_sending(
    faults: dict[str, list[Exception | None]], reason: HandoffReason
) -> None:
    world, _ = await signed_in(add_note=[WriteOutcomeUnknown()])

    result, calls = await send_through(world, **faults)

    assert (handed(result), calls.count("write")) == (reason, 1)


def test_record_text_refuses_a_handoff() -> None:
    with pytest.raises(ValueError, match="no record text"):
        record_text(HandoffAction(queue=QueueId("Q-APP-FOLLOWUP")))


# found in review


async def test_send_does_not_take_an_earlier_identical_note_for_its_own() -> None:
    world, _ = await signed_in(add_note=[WriteOutcomeUnknown()])
    facts, proposal = await ready(world)
    world.desk.commit(world.context(Agent.TICKET), NOTE, proposal.text)  # an earlier call's

    await send(world, facts, proposal)

    assert made(world) == 2


async def test_send_hands_off_a_lost_answer_it_has_nothing_to_compare_with() -> None:
    world, port = await signed_in(add_note=[WriteOutcomeUnknown()])
    facts, proposal = await ready(world)
    ports = world.ports(Agent.TICKET)
    reads = Faulty(ports.tickets, ticket=[ServiceUnreachable()])
    ticket = Ticket(TicketPorts(reads, ports.incidents, ports.writes))

    result = await ticket.send(world.context(Agent.TICKET), facts, proposal, real_book(STARTED))

    assert (handed(result), port.calls) == (HandoffReason.DEPENDENCY_DOWN, ["add_note"])


async def test_send_does_not_resend_after_the_connection_dropped() -> None:
    world, port = await signed_in(add_note=[WriteAnswerLost()])

    result = await send(world, *await ready(world))

    assert (handed(result), port.calls) == (HandoffReason.DEPENDENCY_DOWN, ["add_note"])


async def test_send_hands_off_a_write_the_journal_shows_as_pending() -> None:
    world, _ = await signed_in()
    facts, proposal = await ready(world)
    await world.stores.journal.begin(world.call_id, "note:it-1001", WriteKind.NOTE, "IT-1001")

    assert handed(await send(world, facts, proposal)) is HandoffReason.DEPENDENCY_DOWN


async def test_hand_off_that_never_left_is_tried_once_more() -> None:
    world = GuardedWorld()
    broken = Faulty(world.service.handoffs, hand_off=[ServiceUnreachable()])
    world.service = replace(world.service, handoffs=broken)
    world.connect()
    await world.started()

    await agent(world).hand_off(decision())

    assert made(world, WriteKind.HANDOFF) == 1


async def test_a_second_hand_off_to_a_queue_gives_the_first_receipt() -> None:
    world, _ = await signed_in()
    ticket = agent(world)
    first = await ticket.hand_off(decision())

    second = await ticket.hand_off(decision())

    assert second.receipt == first.receipt


async def test_send_offers_no_rebuild_for_a_count_the_caller_never_confirmed() -> None:
    world, _ = await signed_in()
    await read_parties(world)
    action = IncidentAction.model_validate(
        {"service_id": "SVC-1", "site_id": "SITE-1", "affected_count": 9}
    )
    facts = await world.facts()
    proposal = agent(world).propose(proceed(action), facts)
    await world.agree(action)
    await world.review(proposal)

    assert handed(await send(world, facts, proposal)) is HandoffReason.CANNOT_DECIDE


async def test_hand_off_whose_answer_is_lost_is_not_sent_again() -> None:
    world = GuardedWorld()
    broken = Faulty(world.service.handoffs, hand_off=[WriteAnswerLost()])
    world.service = replace(world.service, handoffs=broken)
    world.connect()
    await world.started()

    await agent(world).hand_off(decision())

    assert broken.calls == ["hand_off"]


async def test_hand_off_whose_answer_is_lost_may_have_left() -> None:
    world = GuardedWorld()
    broken = Faulty(world.service.handoffs, hand_off=[ServiceUnreachable(), WriteAnswerLost()])
    world.service = replace(world.service, handoffs=broken)
    world.connect()
    await world.started()

    assert not (await agent(world).hand_off(decision())).never_left


@pytest.mark.parametrize(
    ("deadline", "rebuilt"), [("16:30", True), ("17:00", False)], ids=["confirmed", "other"]
)
async def test_send_offers_a_rebuild_of_a_ticket_only_with_a_confirmed_deadline(
    deadline: str, rebuilt: bool
) -> None:
    world, _ = await signed_in()
    await read_parties(world)
    action = REQUEST.model_copy(update={"deadline": deadline})
    facts = await world.facts(deadline="16:30")
    proposal = world.proposal(action, "Note about 99887 things.")
    await world.agree(action)
    await world.review(proposal)

    assert isinstance(await send(world, facts, proposal), Rebuild) is rebuilt


async def test_sending_a_written_proposal_again_gives_the_same_result() -> None:
    world, _ = await signed_in()
    ticket = agent(world)
    facts, proposal = await ready(world)
    context, book = world.context(Agent.TICKET), real_book(STARTED)
    first = await ticket.send(context, facts, proposal, book)

    second = await ticket.send(context, facts, proposal, book)

    assert (second, made(world, WriteKind.HANDOFF)) == (first, 0)


class Rewording:
    """Stores the note with its text changed, and then loses the answer."""

    def __init__(self, world: GuardedWorld) -> None:
        self._world = world

    async def add_note(self, context: CallContext, action: NoteAction, text: str) -> None:
        self._world.desk.commit(context, action, RedactedText(f"{text} (via voice)"))
        raise WriteOutcomeUnknown


async def test_send_does_not_resend_a_note_the_service_reworded() -> None:
    world = GuardedWorld()
    world.service = replace(world.service, ticket_writes=Rewording(world))
    world.connect()
    await world.started()

    result = await send(world, *await ready(world))

    assert (handed(result), made(world)) == (HandoffReason.DEPENDENCY_DOWN, 1)


async def send_when_the_check_fails() -> tuple[object, list[str], list[str]]:
    """The records are read before the write, and then who may write cannot be checked."""
    world, port = await signed_in()
    facts, proposal = await ready(world)
    asked = Faulty(world.service.tickets, routing=[None, *[ServiceUnreachable()] * 5])
    world.service.tickets.routing = asked.routing  # type: ignore[method-assign]
    return await send(world, facts, proposal), asked.calls, port.calls


async def test_send_hands_off_when_it_cannot_check_who_may_write() -> None:
    result, _, _ = await send_when_the_check_fails()

    assert handed(result) is HandoffReason.DEPENDENCY_DOWN


async def test_send_never_repeats_a_check_that_failed() -> None:
    _, checks, sent = await send_when_the_check_fails()

    assert (checks, sent) == (["routing"] * 2, [])


async def test_send_offers_plain_text_for_a_lost_access_report_with_no_stated_count() -> None:
    world, _ = await signed_in()
    await read_parties(world)
    await world.ports(Agent.TRIAGE).incidents.incident(
        world.context(Agent.TRIAGE), IncidentRef("INC-100")
    )
    action = ReportAction(incident_ref=IncidentRef("INC-100"), affected_count=1)
    facts = await world.facts(people=None, workspace="RES-1")
    proposal = world.proposal(action, "Report about 99887 things.")
    await world.agree(action)
    await world.review(proposal)

    assert isinstance(await send(world, facts, proposal), Rebuild)


# The caller spoke before the second send, so the write is agreed and sent again (VOI-12)


class SpokenOver:
    """The first send of a write failed, and the caller spoke in the wait before the second."""

    def __init__(self, world: GuardedWorld) -> None:
        self.world = world
        self.ticket = agent(world)  # one per call

    async def send(self, action: ConfirmableWrite, text: str) -> object:
        facts, proposal = await ready(self.world, action, text)
        context = self.world.context(Agent.TICKET)
        return await self.ticket.send(context, facts, proposal, real_book(STARTED))

    async def first(self, action: ConfirmableWrite = NOTE, text: str = NOTE_TEXT) -> None:
        async def speak(_: float) -> None:
            self.world.caller.speaks_late(self.world.call_id, speech("wait", barge_in=True))

        self.world.timer.on_wait = speak
        assert await blocked(self.send(action, text)) is BlockReason.CALLER_SPOKE
        self.world.timer.on_wait = None
        await self.world.ports(Agent.CONVERSATION).line.say(InformTurn(say="Of course."))


@pytest.mark.parametrize("failure", [ServiceUnreachable(), WriteOutcomeUnknown()])
async def test_a_write_agreed_again_is_never_sent_a_third_time(failure: Exception) -> None:
    world, port = await signed_in(add_note=[failure] * 3)
    call = SpokenOver(world)
    await call.first()

    result = await call.send(NOTE, NOTE_TEXT)

    assert (port.calls, handed(result)) == (["add_note"] * 2, HandoffReason.DEPENDENCY_DOWN)


@pytest.mark.parametrize("failure", [ServiceUnreachable(), WriteOutcomeUnknown()])
async def test_a_write_agreed_again_still_has_its_second_send(failure: Exception) -> None:
    world, port = await signed_in(add_note=[failure])
    call = SpokenOver(world)
    await call.first()

    result = await call.send(NOTE, NOTE_TEXT)

    assert (len(port.calls), made(world), reference(result)) == (2, 1, "IT-1001")


async def test_a_corrected_write_to_the_same_record_shares_its_two_sends() -> None:
    world, port = await signed_in(create_ticket=[ServiceUnreachable()] * 3)
    await read_parties(world)
    call = SpokenOver(world)
    await call.first(REQUEST, record_text(REQUEST, None))
    corrected = REQUEST.model_copy(update={"access_level": AccessLevel.READ_ONLY})

    await call.send(corrected, record_text(corrected, None))

    assert port.calls == ["create_ticket"] * 2


async def test_a_write_that_turns_up_late_is_not_recorded_twice() -> None:
    """It timed out and was not there at first. The service recorded it while the caller spoke."""
    world, port = await signed_in(add_note=[WriteOutcomeUnknown()])
    call = SpokenOver(world)
    await call.first()
    world.desk.commit(world.context(Agent.TICKET), NOTE, RedactedText(NOTE_TEXT))

    result = await call.send(NOTE, NOTE_TEXT)

    assert (len(port.calls), made(world), handed(result)) == (1, 1, HandoffReason.DEPENDENCY_DOWN)
