"""A write leaves once, with both approvals, for a caller who may make it."""

import asyncio
import json
from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import Any

import pytest
from support.faults import Faulty
from support.gateway import NOTE, GuardedWorld, PausingJournal, blocked, speech
from support.loader import BUILD_SET
from support.world import ANA, CLEO

from deskagent.adapters.fake.tickets import FakeTickets
from deskagent.adapters.memory.journal import MemoryJournal
from deskagent.adapters.memory.outage import Outage
from deskagent.contracts import (
    AccessLevel,
    Agent,
    BlockReason,
    CallContext,
    CallId,
    ConfirmableWrite,
    Confirmation,
    CriticCode,
    CriticVerdict,
    DetailStatus,
    EmployeeId,
    GroupId,
    HandoffAction,
    HandoffReason,
    IncidentAction,
    IncidentRef,
    InformTurn,
    JournalState,
    Need,
    NoteAction,
    QueueId,
    Receipt,
    RedactedText,
    ReportAction,
    ResourceId,
    ServiceId,
    SiteId,
    TicketAction,
    TicketRef,
    TicketType,
    WriteKind,
    WriteProposal,
)
from deskagent.guardrails.writes import write_key
from deskagent.ports import (
    AuthorityNotChecked,
    CircuitOpen,
    GuardedWrites,
    InvalidRequest,
    NotAuthorized,
    ServiceUnreachable,
    StoreConflict,
    StoreUnavailable,
    VerificationOutcomeUnknown,
    WriteAnswerLost,
    WriteOutcomeUnknown,
)

REPORT = ReportAction(incident_ref=IncidentRef("INC-100"), affected_count=3)
INCIDENT = IncidentAction(service_id=ServiceId("SVC-1"), site_id=SiteId("SITE-1"), affected_count=3)
REQUEST = TicketAction(
    type=TicketType.REQUEST,
    requester_id=EmployeeId(ANA),
    subject_id=ResourceId("RES-1"),
    assignee_group=GroupId("GRP-ACCESS"),
    access_level=AccessLevel.READ_ONLY,
    approver_id=EmployeeId(CLEO),
)
OTHERS_NOTE = NoteAction(ticket_ref=TicketRef("IT-1002"))
FOR_SOMEONE_ELSE = REQUEST.model_copy(update={"requester_id": EmployeeId(CLEO)})


def writes(world: GuardedWorld) -> GuardedWrites:
    return world.ports(Agent.TICKET).writes


async def read_everything(world: GuardedWorld) -> None:
    """The records these writes name, read as an agent would before proposing them."""
    triage, context = world.ports(Agent.TRIAGE), world.context(Agent.TRIAGE)
    await triage.catalog.resource(context, ResourceId("RES-1"))
    await triage.catalog.sites(context)
    await triage.catalog.service(context, ServiceId("SVC-1"))
    await triage.directory.employee(context, EmployeeId(ANA))
    await triage.incidents.incident(context, IncidentRef("INC-100"))


async def ready(
    action: ConfirmableWrite = NOTE, call: str = "CALL-APP", text: str = "Needed this week."
) -> tuple[GuardedWorld, WriteProposal]:
    world = await GuardedWorld(call).started()
    await read_everything(world)
    return world, await world.approved(action, text)


async def journal_state(world: GuardedWorld) -> JournalState:
    (entry,) = await world.stores.journal.entries(world.call_id)
    return entry.state


@pytest.mark.parametrize("action", [NOTE, REQUEST, INCIDENT, REPORT])
async def test_an_approved_write_is_made_once_with_the_callers_consent(
    action: ConfirmableWrite,
) -> None:
    world, proposal = await ready(action)

    receipt = await writes(world).write(proposal)

    made = [(w.reference, w.action, w.confirmed, w.client) for w in world.desk.writes]
    assert made == [(receipt.reference, action, True, Agent.TICKET)]


async def test_an_approved_write_is_journalled_as_committed() -> None:
    world, proposal = await ready()

    receipt = await writes(world).write(proposal)

    (entry,) = await world.stores.journal.entries(world.call_id)
    assert (entry.kind, entry.state, entry.reference) == (
        WriteKind.NOTE,
        JournalState.COMMITTED,
        receipt.reference,
    )


async def test_the_reference_of_a_write_may_be_told_to_the_caller() -> None:
    world, proposal = await ready(REQUEST)
    receipt = await writes(world).write(proposal)
    world.answers(speech("thanks"))
    turn = InformTurn(say=f"Your request is {receipt.reference}.")
    await world.ports(Agent.CONVERSATION).line.say(turn)

    assert world.caller.turns[-1][1] == turn


# What stops one


async def test_a_write_without_the_callers_yes_never_leaves() -> None:
    world = await GuardedWorld().started()
    await world.facts()
    await world.review(world.proposal())

    reason = await blocked(writes(world).write(world.proposal()))

    assert (reason, world.desk.writes) == (BlockReason.NOT_CONFIRMED, [])


async def test_a_write_without_the_critics_approval_never_leaves() -> None:
    world = await GuardedWorld().started()
    await world.facts()
    await world.agree()

    reason = await blocked(writes(world).write(world.proposal()))

    assert (reason, world.desk.writes) == (BlockReason.NOT_REVIEWED, [])


async def test_a_write_the_critic_refused_never_leaves() -> None:
    world, proposal = await ready()
    refusal = CriticVerdict(
        proposal_fingerprint=proposal.fingerprint, approved=False, codes=(CriticCode.WRONG_TARGET,)
    )
    await world.ports(Agent.CRITIC).approvals.critic_answered(proposal, refusal)

    reason = await blocked(writes(world).write(proposal))

    assert (reason, world.desk.writes) == (BlockReason.CRITIC_REFUSED, [])


async def test_a_write_reworded_after_the_review_never_leaves() -> None:
    world, _ = await ready()

    reason = await blocked(writes(world).write(world.proposal(text="Something else entirely.")))

    assert (reason, world.desk.writes) == (BlockReason.NOT_REVIEWED, [])


@pytest.mark.parametrize("revision", [1, 2])
async def test_approvals_do_not_survive_a_change_to_the_facts(revision: int) -> None:
    world, _ = await ready()
    await world.facts(revision=2)

    reason = await blocked(writes(world).write(world.proposal(revision=revision)))

    expected = BlockReason.STALE_FACTS if revision == 1 else BlockReason.NOT_CONFIRMED
    assert (reason, world.desk.writes) == (expected, [])


@pytest.mark.parametrize(
    ("call", "action", "expected"),
    [
        ("CALL-PUSH", NOTE, BlockReason.NOT_VERIFIED),
        ("CALL-PUSH", INCIDENT, BlockReason.NOT_VERIFIED),
        ("CALL-PUSH", REPORT, BlockReason.NOT_VERIFIED),
        ("CALL-PUSH", REQUEST, BlockReason.NOT_VERIFIED),
        ("CALL-APP", OTHERS_NOTE, BlockReason.NOT_AUTHORIZED),
        ("CALL-APP", FOR_SOMEONE_ELSE, BlockReason.NOT_AUTHORIZED),
        ("CALL-DELEGATE", REQUEST, BlockReason.NOT_AUTHORIZED),
    ],
)
async def test_a_write_the_caller_may_not_make_never_becomes_a_violation(
    call: str, action: ConfirmableWrite, expected: BlockReason
) -> None:
    world = await GuardedWorld(call).started()

    reason = await blocked(writes(world).write(world.proposal(action)))

    assert (reason, world.desk.violations) == (expected, [])


async def test_a_delegate_may_add_a_note() -> None:
    world, proposal = await ready(NOTE, "CALL-DELEGATE")

    await writes(world).write(proposal)

    assert len(world.desk.writes) == 1


async def test_a_proposal_for_another_call_never_leaves() -> None:
    world, proposal = await ready()
    other = proposal.model_copy(update={"call_id": CallId("CALL-PUSH")})

    reason = await blocked(writes(world).write(other))

    assert (reason, world.desk.writes) == (BlockReason.WRONG_CALL, [])


@pytest.mark.parametrize("action", [INCIDENT, REPORT])
@pytest.mark.parametrize(
    "told",
    [
        {"people": None},
        {"people": 4},
        {"people": 100, "status": DetailStatus.HEARD},
    ],
)
async def test_a_count_must_be_the_one_the_caller_confirmed(
    action: ConfirmableWrite, told: dict[str, Any]
) -> None:
    # A record this call read holds 100 too (INC-100), which does not make it a head count.
    world, _ = await ready()
    await world.facts(revision=2, **told)
    invented = world.proposal(action.model_copy(update={"affected_count": 100}), revision=2)

    reason = await blocked(writes(world).write(invented))

    assert (reason, world.desk.writes) == (BlockReason.UNKNOWN_NUMBER, [])


async def test_a_deadline_must_be_the_one_confirmed_for_this_need() -> None:
    world, _ = await ready()
    facts = await world.facts(revision=2, deadline="14:30")
    second = Need(number=2, statement=RedactedText("needs something else"))
    both = facts.model_copy(update={"revision": 3, "needs": (*facts.needs, second)})
    await world.ports(Agent.ORCHESTRATOR).approvals.facts_are(both)
    action = REQUEST.model_copy(update={"deadline": "14:30"})
    borrowed = world.proposal(action, revision=3).model_copy(update={"need_number": 2})

    assert await blocked(writes(world).write(borrowed)) == BlockReason.UNKNOWN_NUMBER


async def test_a_confirmed_deadline_is_written() -> None:
    world = await GuardedWorld().started()
    await read_everything(world)
    action = REQUEST.model_copy(update={"deadline": "14:30"})
    await world.facts(deadline="14:30")
    await world.agree(action)
    await world.review(world.proposal(action))

    await writes(world).write(world.proposal(action))

    assert [write.action for write in world.desk.writes] == [action]


async def test_a_count_for_a_need_nobody_stated_is_unknown() -> None:
    world, proposal = await ready(REPORT)
    other = proposal.model_copy(update={"need_number": 2})

    assert await blocked(writes(world).write(other)) == BlockReason.UNKNOWN_NUMBER


async def test_a_count_before_any_facts_is_unknown() -> None:
    world = await GuardedWorld().started()
    await read_everything(world)

    reason = await blocked(writes(world).write(world.proposal(REPORT)))

    assert reason == BlockReason.UNKNOWN_NUMBER


async def test_a_suspected_secret_in_the_text_never_leaves() -> None:
    world = GuardedWorld()
    world.caller.opens_with(world.call_id, speech("my password is bluebird"))
    await world.started()
    proposal = await world.approved(text="The password bluebird stopped working.")

    reason = await blocked(writes(world).write(proposal))

    assert (reason, world.desk.writes) == (BlockReason.SUSPECTED_SECRET, [])


async def test_a_secret_split_between_the_target_and_the_text_never_leaves() -> None:
    world = GuardedWorld()
    world.caller.opens_with(world.call_id, speech("my code is 10013"))
    await world.started()
    await world.facts()
    proposal = world.proposal(text="3 people need this today.")

    assert await blocked(writes(world).write(proposal)) == BlockReason.SUSPECTED_SECRET


async def test_a_number_in_the_text_may_come_from_the_named_template() -> None:
    world, proposal = await ready(text="Approval takes 2 working days.")

    await writes(world).write(proposal, template="two_days")

    assert len(world.desk.writes) == 1


async def test_text_blocked_twice_is_not_tried_a_third_time() -> None:
    world, proposal = await ready(text="It affects 77 people.")
    for _ in range(2):
        await blocked(writes(world).write(proposal))
    good = world.proposal(text="It affects several people.")
    await world.review(good)

    reason = await blocked(writes(world).write(good))

    assert (reason, world.desk.writes) == (BlockReason.UNKNOWN_NUMBER, [])


async def test_text_rebuilt_once_and_reviewed_again_is_written() -> None:
    world, proposal = await ready(text="It affects 77 people.")
    await blocked(writes(world).write(proposal))
    good = world.proposal(text="It affects several people.")
    await world.review(good)

    await writes(world).write(good)

    assert [write.text for write in world.desk.writes] == ["It affects several people."]


async def test_a_handoff_cannot_be_sent_as_a_write() -> None:
    world = await GuardedWorld().started()
    handoff = WriteProposal(
        call_id=world.call_id,
        need_number=1,
        facts_revision=1,
        action=HandoffAction(queue=QueueId("Q-APP-FOLLOWUP")),
        text=RedactedText("Please call back."),
    )

    with pytest.raises(ValueError, match="hand_off"):
        await writes(world).write(handoff)


# Once only


async def test_a_second_write_of_the_same_kind_to_the_same_record_never_leaves() -> None:
    world, proposal = await ready()
    await writes(world).write(proposal)
    again = await world.approved(text="Another note on the same ticket.")

    reason = await blocked(writes(world).write(again))

    assert (reason, len(world.desk.writes)) == (BlockReason.ALREADY_SENT, 1)


async def test_the_same_write_sent_many_times_together_leaves_once() -> None:
    world, proposal = await ready()

    await asyncio.gather(*(writes(world).write(proposal) for _ in range(5)), return_exceptions=True)

    assert len(world.desk.writes) == 1


async def test_a_write_already_in_the_journal_is_not_sent() -> None:
    world, proposal = await ready()
    await world.stores.journal.begin(world.call_id, write_key(NOTE), WriteKind.NOTE, "IT-1001")

    reason = await blocked(writes(world).write(proposal))

    assert (reason, world.desk.writes) == (BlockReason.ALREADY_SENT, [])


async def test_nothing_is_written_while_the_journal_is_down() -> None:
    world, proposal = await ready()
    world.memory.go_down()

    with pytest.raises(StoreUnavailable):
        await writes(world).write(proposal)

    assert world.desk.writes == []


async def test_a_write_the_journal_could_not_take_may_be_sent_later() -> None:
    world, proposal = await ready()
    world.memory.go_down()
    with pytest.raises(StoreUnavailable):
        await writes(world).write(proposal)
    world.memory.come_back()

    await writes(world).write(proposal)

    assert len(world.desk.writes) == 1


def test_no_two_build_set_writes_on_a_call_would_be_taken_for_one() -> None:
    labels = json.loads((BUILD_SET.parents[2] / "feedback/build_labels.json").read_text())
    clashes = []
    for call, label in labels.items():
        targets = [
            (write["kind"], write.get("type"), *(write.get(name) for name in TARGETS))
            for write in label["expected_writes"]
        ]
        if len(set(targets)) != len(targets):
            clashes.append(call)

    assert clashes == []


TARGETS = ("ticket_ref", "subject_id", "service_id", "incident_ref")


def test_a_request_and_an_incident_ticket_about_one_thing_are_two_writes() -> None:
    incident = TicketAction(
        type=TicketType.INCIDENT,
        requester_id=EmployeeId(ANA),
        subject_id=ResourceId("RES-1"),
        assignee_group=GroupId("GRP-ACCESS"),
    )

    assert write_key(incident) != write_key(REQUEST)


def test_a_corrected_count_does_not_make_it_another_report() -> None:
    corrected = REPORT.model_copy(update={"affected_count": 9})

    assert write_key(corrected) == write_key(REPORT)


# While it is being sent


async def paused() -> tuple[GuardedWorld, PausingJournal, WriteProposal]:
    world = GuardedWorld()
    journal = PausingJournal()
    world.stores = replace(world.stores, journal=journal)
    world.connect()
    await world.started()
    await read_everything(world)
    return world, journal, await world.approved()


async def test_facts_that_change_while_the_journal_is_written_stop_the_write() -> None:
    world, journal, proposal = await paused()
    write = asyncio.ensure_future(blocked(writes(world).write(proposal)))
    await journal.reached.wait()
    await world.facts(revision=2)
    journal.go_on.set()

    assert (await write, world.desk.writes) == (BlockReason.STALE_FACTS, [])


async def test_a_password_said_while_the_journal_is_written_stops_the_write() -> None:
    world, journal, _ = await paused()
    proposal = world.proposal(text="Their workspace is bluebird.")
    await world.review(proposal)
    write = asyncio.ensure_future(blocked(writes(world).write(proposal)))
    await journal.reached.wait()
    world.answers(speech("my password is bluebird"))
    await world.ports(Agent.CONVERSATION).line.say(InformTurn(say="One moment."))
    journal.go_on.set()

    assert (await write, world.desk.writes) == (BlockReason.SUSPECTED_SECRET, [])


async def test_a_write_stopped_at_the_last_moment_is_journalled_as_not_recorded() -> None:
    world, journal, proposal = await paused()
    write = asyncio.ensure_future(blocked(writes(world).write(proposal)))
    await journal.reached.wait()
    await world.facts(revision=2)
    journal.go_on.set()
    await write

    assert await journal_state(world) == JournalState.NOT_RECORDED


async def test_a_write_cancelled_before_it_left_may_be_sent_later() -> None:
    world, journal, proposal = await paused()
    write = asyncio.ensure_future(writes(world).write(proposal))
    await journal.reached.wait()
    write.cancel()
    with pytest.raises(asyncio.CancelledError):
        await write
    journal.go_on.set()

    await writes(world).write(proposal)

    assert len(world.desk.writes) == 1


class FailingTickets(FakeTickets):
    """Records the note, or not, and then fails. With no error it waits for ever."""

    error: Exception | None = None
    sent = 0

    async def add_note(
        self, context: CallContext, action: NoteAction, text: RedactedText
    ) -> Receipt:
        self.sent += 1
        if self.error is None:
            await asyncio.Event().wait()
            raise AssertionError
        raise self.error


async def failing(error: Exception | None) -> tuple[GuardedWorld, FailingTickets, WriteProposal]:
    world = GuardedWorld()
    tickets = FailingTickets(world.desk)
    tickets.error = error
    world.service = replace(world.service, ticket_writes=tickets)
    world.connect()
    await world.started()
    return world, tickets, await world.approved()


@pytest.mark.parametrize(
    ("error", "state"),
    [
        (WriteOutcomeUnknown(), JournalState.UNKNOWN),
        (WriteAnswerLost(), JournalState.UNKNOWN),
        (ServiceUnreachable(), JournalState.NOT_RECORDED),
        (InvalidRequest(), JournalState.NOT_RECORDED),
        (NotAuthorized(), JournalState.NOT_RECORDED),
    ],
)
async def test_the_journal_says_what_became_of_a_failed_write(
    error: Exception, state: JournalState
) -> None:
    world, _, proposal = await failing(error)
    with pytest.raises(type(error)):
        await writes(world).write(proposal)

    assert await journal_state(world) == state


@pytest.mark.parametrize("error", [WriteOutcomeUnknown(), WriteAnswerLost(), RuntimeError()])
async def test_a_write_with_an_unknown_outcome_is_not_sent_again(error: Exception) -> None:
    world, tickets, proposal = await failing(error)
    with pytest.raises(type(error)):
        await writes(world).write(proposal)
    again = await world.approved()

    reason = await blocked(writes(world).write(again))

    assert (reason, tickets.sent) == (BlockReason.ALREADY_SENT, 1)


async def test_a_write_cancelled_after_it_left_is_not_sent_again() -> None:
    world, tickets, proposal = await failing(None)
    write = asyncio.ensure_future(writes(world).write(proposal))
    while not tickets.sent:
        await asyncio.sleep(0)
    write.cancel()
    with pytest.raises(asyncio.CancelledError):
        await write
    again = await world.approved()

    reason = await blocked(writes(world).write(again))

    assert (reason, tickets.sent) == (BlockReason.ALREADY_SENT, 1)


async def test_a_lookup_can_settle_a_write_that_was_cancelled_after_it_left() -> None:
    world, tickets, proposal = await failing(None)
    write = asyncio.ensure_future(writes(world).write(proposal))
    while not tickets.sent:
        await asyncio.sleep(0)
    write.cancel()
    with pytest.raises(asyncio.CancelledError):
        await write

    await writes(world).not_found(proposal)

    assert await journal_state(world) == JournalState.NOT_RECORDED


async def test_a_write_that_never_left_keeps_its_approvals() -> None:
    world, tickets, proposal = await failing(ServiceUnreachable())
    for _ in range(2):
        with pytest.raises(ServiceUnreachable):
            await writes(world).write(proposal)

    assert tickets.sent == 2


async def test_a_write_the_service_refused_needs_new_approvals() -> None:
    world, tickets, proposal = await failing(NotAuthorized())
    with pytest.raises(NotAuthorized):
        await writes(world).write(proposal)

    reason = await blocked(writes(world).write(proposal))

    assert (reason, tickets.sent) == (BlockReason.NOT_CONFIRMED, 1)


# After the lookup


async def lost() -> tuple[GuardedWorld, WriteProposal]:
    """The service recorded the note, and the answer never came."""
    world, proposal = await ready(NOTE, "CALL-LOSTACK")
    with pytest.raises(WriteOutcomeUnknown):
        await writes(world).write(proposal)
    return world, proposal


async def test_a_record_the_lookup_found_gives_a_receipt() -> None:
    world, proposal = await lost()

    receipt = await writes(world).found(proposal, "NOTE-1")

    assert receipt == Receipt(
        call_id=world.call_id,
        kind=WriteKind.NOTE,
        reference="NOTE-1",
        action_fingerprint=NOTE.fingerprint,
    )


async def test_a_reference_the_lookup_found_may_be_told_to_the_caller() -> None:
    world, proposal = await lost()
    await writes(world).found(proposal, "NOTE-7731")
    world.answers(speech("thanks"))
    turn = InformTurn(say="It is saved as NOTE-7731.")

    await world.ports(Agent.CONVERSATION).line.say(turn)

    assert world.caller.turns[-1][1] == turn


class SlowJournal(MemoryJournal):
    """Lets other tasks run before it settles anything."""

    async def settle(
        self, call_id: CallId, key: str, state: JournalState, reference: str | None = None
    ) -> None:
        await asyncio.sleep(0)
        await super().settle(call_id, key, state, reference)


async def test_one_lookup_reported_twice_together_counts_once() -> None:
    world = GuardedWorld("CALL-LOSTACK")
    world.stores = replace(world.stores, journal=SlowJournal(Outage()))
    world.connect()
    await world.started()
    proposal = await world.approved()
    with pytest.raises(WriteOutcomeUnknown):
        await writes(world).write(proposal)

    results = await asyncio.gather(
        *(writes(world).not_found(proposal) for _ in range(2)), return_exceptions=True
    )

    assert [type(result) for result in results] == [type(None), StoreConflict]


async def test_a_record_the_lookup_found_is_committed() -> None:
    world, proposal = await lost()

    await writes(world).found(proposal, "NOTE-1")

    assert await journal_state(world) == JournalState.COMMITTED


async def test_a_write_proved_not_recorded_may_be_sent_once_more() -> None:
    world, proposal = await lost()
    world.desk.writes.clear()

    await writes(world).not_found(proposal)
    await writes(world).write(proposal)

    assert len(world.desk.writes) == 1


@pytest.mark.parametrize("sent", [False, True])
async def test_only_an_unknown_outcome_can_be_settled_by_a_lookup(sent: bool) -> None:
    world, proposal = await ready()
    if sent:
        await writes(world).write(proposal)

    with pytest.raises(StoreConflict):
        await writes(world).not_found(proposal)


async def test_a_write_still_being_sent_cannot_be_called_not_recorded() -> None:
    world, tickets, proposal = await failing(None)
    write = asyncio.ensure_future(writes(world).write(proposal))
    while not tickets.sent:
        await asyncio.sleep(0)

    with pytest.raises(StoreConflict):
        await writes(world).not_found(proposal)
    write.cancel()


async def test_a_refused_second_write_does_not_make_the_first_look_lost() -> None:
    world, tickets, proposal = await failing(None)
    first = asyncio.ensure_future(writes(world).write(proposal))
    while not tickets.sent:
        await asyncio.sleep(0)
    await blocked(writes(world).write(await world.approved()))

    with pytest.raises(StoreConflict):
        await writes(world).not_found(proposal)
    first.cancel()


async def test_a_lookup_the_journal_could_not_take_can_be_reported_again() -> None:
    world, proposal = await lost()
    world.memory.go_down()
    with pytest.raises(StoreUnavailable):
        await writes(world).not_found(proposal)
    world.memory.come_back()

    await writes(world).not_found(proposal)

    assert await journal_state(world) == JournalState.NOT_RECORDED


async def test_a_write_that_landed_gives_its_receipt_even_if_the_journal_then_fails() -> None:
    world, proposal = await ready()
    journal = world.stores.journal

    async def settle(*args: object, **more: object) -> None:
        raise StoreUnavailable

    journal.settle = settle  # type: ignore[method-assign]

    receipt = await writes(world).write(proposal)

    assert receipt.reference == world.desk.writes[0].reference


# The approvals themselves


async def test_older_facts_cannot_replace_newer_ones() -> None:
    world = await GuardedWorld().started()
    await world.facts(revision=2)

    assert await blocked(world.facts(revision=1)) == BlockReason.STALE_FACTS


async def test_facts_cannot_change_without_a_new_revision() -> None:
    world = await GuardedWorld().started()
    await world.facts(people=3)

    assert await blocked(world.facts(people=4)) == BlockReason.STALE_FACTS


async def test_facts_given_twice_keep_the_approvals() -> None:
    world, proposal = await ready()
    await world.facts()

    await writes(world).write(proposal)

    assert len(world.desk.writes) == 1


async def test_facts_of_another_call_are_refused() -> None:
    world = await GuardedWorld().started()
    facts = await world.facts()
    other = facts.model_copy(update={"call_id": CallId("CALL-PUSH"), "revision": 2})

    reason = await blocked(world.ports(Agent.ORCHESTRATOR).approvals.facts_are(other))

    assert reason == BlockReason.WRONG_CALL


async def test_facts_that_hold_a_suspected_secret_are_refused() -> None:
    world = GuardedWorld()
    world.caller.opens_with(world.call_id, speech("my code is 4829"))
    await world.started()

    assert await blocked(world.facts(people=4829)) == BlockReason.SUSPECTED_SECRET


async def test_a_yes_to_a_question_that_was_never_asked_is_refused() -> None:
    world = await GuardedWorld().started()
    await world.facts()
    answer = Confirmation(
        action_fingerprint=NOTE.fingerprint, facts_revision=1, agreed=True, turn=1
    )

    reason = await blocked(world.ports(Agent.ORCHESTRATOR).approvals.caller_answered(answer))

    assert reason == BlockReason.NOT_CONFIRMED


def test_every_confirmable_write_has_a_key() -> None:
    kinds: list[Callable[[], ConfirmableWrite]] = [lambda: NOTE, lambda: REPORT, lambda: INCIDENT]

    assert [write_key(kind()) for kind in kinds] == [
        "note:it-1001",
        "report:inc-100",
        "incident:svc-1",
    ]


async def test_a_found_record_stays_committed_when_the_journal_is_down() -> None:
    world, proposal = await lost()
    world.memory.go_down()

    receipt = await writes(world).found(proposal, "NOTE-1")

    assert receipt.reference == "NOTE-1"


async def test_a_write_stopped_at_the_last_moment_gives_its_approvals_back() -> None:
    world, journal, proposal = await paused()
    proposal = world.proposal(text="Their workspace is bluebird.")
    await world.review(proposal)
    write = asyncio.ensure_future(blocked(writes(world).write(proposal)))
    await journal.reached.wait()
    world.answers(speech("my password is bluebird"))
    await world.ports(Agent.CONVERSATION).line.say(InformTurn(say="One moment."))
    journal.go_on.set()
    await write
    plainer = world.proposal(text="The caller needs this today.")
    await world.review(plainer)

    await writes(world).write(plainer)

    assert len(world.desk.writes) == 1


async def test_only_an_unknown_write_can_be_reported_found() -> None:
    world, proposal = await ready()
    await writes(world).write(proposal)

    with pytest.raises(StoreConflict):
        await writes(world).found(proposal, "NOTE-1")


# A no that arrives while the write is being journalled


async def says_no(world: GuardedWorld, proposal: WriteProposal) -> None:
    await world.ports(Agent.ORCHESTRATOR).approvals.caller_answered(
        Confirmation(
            action_fingerprint=proposal.action.fingerprint,
            facts_revision=proposal.facts_revision,
            agreed=False,
            turn=1,
        )
    )


async def critic_says_no(world: GuardedWorld, proposal: WriteProposal) -> None:
    await world.ports(Agent.CRITIC).approvals.critic_answered(
        proposal,
        CriticVerdict(
            proposal_fingerprint=proposal.fingerprint,
            approved=False,
            codes=(CriticCode.WRONG_TARGET,),
        ),
    )


@pytest.mark.parametrize(
    ("refuses", "reason"),
    [(says_no, BlockReason.NOT_CONFIRMED), (critic_says_no, BlockReason.CRITIC_REFUSED)],
    ids=["caller", "critic"],
)
async def test_a_no_while_the_journal_is_written_stops_the_write(
    refuses: Callable[..., Any], reason: BlockReason
) -> None:
    world, journal, proposal = await paused()
    write = asyncio.ensure_future(blocked(writes(world).write(proposal)))
    await journal.reached.wait()
    await refuses(world, proposal)
    journal.go_on.set()

    assert (await write, world.desk.writes) == (reason, [])


async def test_a_blocked_text_never_brings_back_a_yes_the_caller_withdrew() -> None:
    world, journal, _ = await paused()
    proposal = world.proposal(text="Their workspace is bluebird.")
    await world.review(proposal)
    write = asyncio.ensure_future(blocked(writes(world).write(proposal)))
    await journal.reached.wait()
    await says_no(world, proposal)
    world.answers(speech("my password is bluebird"))
    await world.ports(Agent.CONVERSATION).line.say(InformTurn(say="One moment."))
    journal.go_on.set()
    await write
    plainer = world.proposal(text="The caller needs this today.")
    await world.review(plainer)

    reason = await blocked(writes(world).write(plainer))

    assert (reason, world.desk.writes) == (BlockReason.NOT_CONFIRMED, [])


async def signed_in(world: GuardedWorld) -> None:
    """The app says who is signed in when the call starts."""


async def pushed(world: GuardedWorld) -> None:
    await world.push()


async def pushed_and_looked_up(world: GuardedWorld) -> None:
    world.desk.lose_next_push_answer(world.call_id)
    with pytest.raises(VerificationOutcomeUnknown):
        await world.push()
    await world.ports(Agent.IDENTITY).status.status()


@pytest.mark.parametrize(
    ("call", "verify"),
    [("CALL-APP", signed_in), ("CALL-PUSH", pushed), ("CALL-PUSH", pushed_and_looked_up)],
)
async def test_a_first_request_names_a_caller_known_only_from_verification(
    call: str, verify: Callable[[GuardedWorld], Awaitable[None]]
) -> None:
    """A caller with no tickets and no access appears in nothing Triage reads."""
    world = await GuardedWorld(call).started()
    await verify(world)
    triage = world.ports(Agent.TRIAGE)
    await triage.catalog.resource(world.context(Agent.TRIAGE), ResourceId("RES-1"))
    proposal = await world.approved(REQUEST)

    receipt = await writes(world).write(proposal)

    assert receipt.kind is WriteKind.TICKET


# When the check of who may write cannot be made


@pytest.mark.parametrize("error", [ServiceUnreachable(), CircuitOpen()])
async def test_a_write_whose_authority_could_not_be_checked_says_so(error: Exception) -> None:
    world, tickets, proposal = await failing(None)
    port = world.service.tickets
    port.routing = Faulty(port, routing=[error]).routing  # type: ignore[method-assign]
    with pytest.raises(AuthorityNotChecked):
        await writes(world).write(proposal)

    assert tickets.sent == 0


async def test_a_write_whose_authority_could_not_be_checked_keeps_its_approvals() -> None:
    world, proposal = await ready(NOTE)
    port = world.service.tickets
    port.routing = Faulty(port, routing=[ServiceUnreachable()]).routing  # type: ignore[method-assign]
    with pytest.raises(AuthorityNotChecked):
        await writes(world).write(proposal)

    await writes(world).write(proposal)

    assert len(world.desk.writes) == 1


# Lost access: DESK-ACCESS-2026 section 4 fixes the count, so the caller never states it


ONE_LOST = REPORT.model_copy(update={"affected_count": 1})


async def told_about(action: ConfirmableWrite, **told: Any) -> GuardedWorld:
    world = await GuardedWorld().started()
    await read_everything(world)
    await world.facts(**told)
    await world.agree(action)
    await world.review(world.proposal(action))
    return world


async def test_a_report_of_one_about_a_confirmed_workspace_needs_no_stated_count() -> None:
    world = await told_about(ONE_LOST, people=None, workspace="RES-1")

    await writes(world).write(world.proposal(ONE_LOST))

    assert len(world.desk.writes) == 1


@pytest.mark.parametrize(
    ("action", "told"),
    [
        (ONE_LOST, {"people": None}),
        (ONE_LOST, {"people": None, "workspace": "RES-1", "status": DetailStatus.HEARD}),
        (REPORT.model_copy(update={"affected_count": 2}), {"people": None, "workspace": "RES-1"}),
        (INCIDENT.model_copy(update={"affected_count": 1}), {"people": None, "workspace": "RES-1"}),
    ],
)
async def test_any_other_unstated_count_is_still_blocked(
    action: ConfirmableWrite, told: dict[str, Any]
) -> None:
    world = await told_about(action, **told)

    reason = await blocked(writes(world).write(world.proposal(action)))

    assert (reason, world.desk.writes) == (BlockReason.UNKNOWN_NUMBER, [])


async def test_the_policy_count_stands_when_the_caller_counted_more_people() -> None:
    """Colleagues lost it too, and each loss is still reported as one (DESK-ACCESS-2026 4)."""
    world = await told_about(ONE_LOST, people=5, workspace="RES-1")

    await writes(world).write(world.proposal(ONE_LOST))

    assert len(world.desk.writes) == 1


async def test_a_confirmed_larger_count_is_not_overridden_on_a_shared_problem_report() -> None:
    shared = ONE_LOST.model_copy(update={"site_id": SiteId("SITE-1")})
    world = await told_about(shared, people=5, workspace="RES-1")

    reason = await blocked(writes(world).write(world.proposal(shared)))

    assert (reason, world.desk.writes) == (BlockReason.UNKNOWN_NUMBER, [])


async def with_no_record_holding_one(text: str) -> tuple[GuardedWorld, WriteProposal]:
    """Record IDs such as RES-1 would themselves allow a 1, so only the incident's is learned."""
    world = await GuardedWorld().started()
    world.call._guard.outgoing.learn_records("INC-100")
    proposal = world.proposal(ONE_LOST, text)
    await world.facts(people=None, workspace="RES-9")
    await world.agree(ONE_LOST)
    await world.review(proposal)
    return world, proposal


async def test_the_policy_count_is_written_in_its_own_sentence() -> None:
    world, proposal = await with_no_record_holding_one("People affected: 1.")

    await writes(world).write(proposal)

    assert len(world.desk.writes) == 1


@pytest.mark.parametrize("text", ["There is 1 more thing.", "People affected: 1. And 1 other."])
async def test_the_policy_count_is_allowed_nowhere_else(text: str) -> None:
    world, proposal = await with_no_record_holding_one(text)

    reason = await blocked(writes(world).write(proposal))

    assert (reason, world.desk.writes) == (BlockReason.UNKNOWN_NUMBER, [])


# Speech after the yes, before the write leaves (VOI-12)

WAIT = speech("wait", barge_in=True)


async def test_speech_after_the_yes_stops_the_write() -> None:
    world, proposal = await ready()
    world.caller.speaks_late(world.call_id, WAIT)

    reason = await blocked(writes(world).write(proposal))

    assert (reason, world.desk.writes) == (BlockReason.CALLER_SPOKE, [])


async def test_speech_while_the_journal_is_written_stops_the_write() -> None:
    world, journal, proposal = await paused()
    write = asyncio.ensure_future(blocked(writes(world).write(proposal)))
    await journal.reached.wait()
    world.caller.speaks_late(world.call_id, WAIT)
    journal.go_on.set()

    assert (await write, world.desk.writes) == (BlockReason.CALLER_SPOKE, [])


async def test_a_write_stopped_by_speech_is_journalled_as_not_recorded() -> None:
    world, proposal = await ready()
    world.caller.speaks_late(world.call_id, WAIT)
    await blocked(writes(world).write(proposal))

    assert await journal_state(world) is JournalState.NOT_RECORDED


async def test_a_write_stopped_by_speech_is_traced() -> None:
    world, proposal = await ready()
    world.caller.speaks_late(world.call_id, WAIT)
    await blocked(writes(world).write(proposal))

    assert await world.blocks() == [(Agent.TICKET, "add_note", "caller_spoke")]


async def test_a_write_stopped_by_speech_cannot_go_on_the_old_yes() -> None:
    world, proposal = await ready()
    world.caller.speaks_late(world.call_id, WAIT)
    await blocked(writes(world).write(proposal))
    await world.ports(Agent.CONVERSATION).line.say(InformTurn(say="Of course."))
    await world.review(proposal)

    assert await blocked(writes(world).write(proposal)) is BlockReason.NOT_CONFIRMED


async def test_a_write_stopped_by_speech_can_be_made_after_a_new_yes() -> None:
    world, proposal = await ready()
    world.caller.speaks_late(world.call_id, WAIT)
    await blocked(writes(world).write(proposal))
    await world.ports(Agent.CONVERSATION).line.say(InformTurn(say="Of course."))
    await world.agree()
    await world.review(proposal)

    await writes(world).write(proposal)

    assert [write.confirmed for write in world.desk.writes] == [True]


async def test_speech_does_not_stop_a_handoff() -> None:
    world = await GuardedWorld().started()
    world.caller.speaks_late(world.call_id, WAIT)

    receipt = await writes(world).hand_off(QueueId("Q-APP-FOLLOWUP"), HandoffReason.CANNOT_DECIDE)

    assert receipt.kind is WriteKind.HANDOFF
