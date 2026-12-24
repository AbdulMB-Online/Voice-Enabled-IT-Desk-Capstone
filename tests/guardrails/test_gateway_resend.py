"""The gateway waits before a counted second send, and checks everything again afterwards.

It never sends again by itself: each test makes the second call an agent would make.
"""

import asyncio
from dataclasses import replace

import pytest
from support.gateway import GuardedWorld, blocked
from support.timing import ScriptedChance
from support.world import ANA

from deskagent.adapters.fake.handoffs import FakeHandoffs
from deskagent.adapters.fake.tickets import FakeTickets
from deskagent.contracts import (
    Agent,
    BlockReason,
    CallContext,
    EmployeeId,
    HandoffAction,
    HandoffReason,
    IdentityMethod,
    NoteAction,
    PushResult,
    QueueId,
    Receipt,
    RedactedText,
    TicketRef,
    TicketRouting,
    VerificationReply,
    WriteKind,
    WriteProposal,
)
from deskagent.ports import (
    CircuitOpen,
    GuardedWrites,
    IdentityUnavailable,
    NotAuthorized,
    PortError,
    ServiceUnreachable,
    WriteAnswerLost,
    WriteOutcomeUnknown,
)

QUEUE = QueueId("Q-APP-FOLLOWUP")
WAIT = 0.25  # the base in the test world, which chance stretches to its full length
APPROVED = VerificationReply(
    result=PushResult.APPROVED, method=IdentityMethod.PUSH, employee_id=EmployeeId(ANA)
)


class Scripted:
    """Each send takes the next answer: an error to raise, or None for the usual receipt."""

    def __init__(self, *answers: Exception | None) -> None:
        self.answers = list(answers)
        self.sent = 0

    def next(self, context: CallContext, kind: WriteKind, reference: str) -> Receipt:
        self.sent += 1
        answer = self.answers.pop(0) if self.answers else None
        if answer is not None:
            raise answer
        return Receipt(
            call_id=context.call_id, kind=kind, reference=reference, action_fingerprint="f" * 64
        )


class ScriptedTickets(FakeTickets):
    script: Scripted

    async def add_note(
        self, context: CallContext, action: NoteAction, text: RedactedText
    ) -> Receipt:
        return self.script.next(context, WriteKind.NOTE, action.ticket_ref)


class ScriptedHandoffs(FakeHandoffs):
    script: Scripted

    async def hand_off(
        self, context: CallContext, action: HandoffAction, summary: RedactedText
    ) -> Receipt:
        return self.script.next(context, WriteKind.HANDOFF, "HO-1")


class ScriptedIdentity:
    def __init__(self, *answers: VerificationReply | Exception) -> None:
        self.answers = list(answers)
        self.pushes = 0

    async def verify(self, context: CallContext, employee_id: EmployeeId) -> VerificationReply:
        self.pushes += 1
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


async def writing(
    *answers: Exception | None, share: float = 1.0
) -> tuple[GuardedWorld, Scripted, WriteProposal]:
    """A note with both approvals, and what the service answers each time it is sent."""
    world, script = GuardedWorld(), Scripted(*answers)
    world.chance = ScriptedChance(share)
    tickets = ScriptedTickets(world.desk)
    tickets.script = script
    world.service = replace(world.service, ticket_writes=tickets)
    world.connect()
    await world.started()
    return world, script, await world.approved()


def handing_off(*answers: Exception | None) -> tuple[GuardedWorld, Scripted]:
    world, script = GuardedWorld(), Scripted(*answers)
    handoffs = ScriptedHandoffs(world.desk)
    handoffs.script = script
    world.service = replace(world.service, handoffs=handoffs)
    world.connect()
    return world, script


def pushing(*answers: VerificationReply | Exception) -> tuple[GuardedWorld, ScriptedIdentity]:
    world, identity = GuardedWorld("CALL-PUSH"), ScriptedIdentity(*answers)
    world.service = replace(world.service, identity=identity)
    world.connect()
    return world, identity


def writes(world: GuardedWorld) -> GuardedWrites:
    return world.ports(Agent.TICKET).writes


async def hand_off(world: GuardedWorld) -> Receipt:
    return await world.ports(Agent.ORCHESTRATOR).writes.hand_off(QUEUE, HandoffReason.CANNOT_DECIDE)


async def tried(request: object) -> None:
    """Makes a request that is expected to fail, as an agent that handles the failure would."""
    with pytest.raises(PortError):
        await request  # type: ignore[misc]


# Writes


async def test_a_first_write_does_not_wait() -> None:
    world, _, proposal = await writing()
    await writes(world).write(proposal)

    assert world.timer.waits == []


async def test_a_write_that_never_left_waits_before_it_is_sent_again() -> None:
    world, script, proposal = await writing(ServiceUnreachable())
    await tried(writes(world).write(proposal))
    await writes(world).write(proposal)

    assert (world.timer.waits, script.sent) == ([WAIT], 2)


async def test_the_wait_before_a_resend_is_jittered() -> None:
    world, _, proposal = await writing(ServiceUnreachable(), share=0.4)
    await tried(writes(world).write(proposal))
    await writes(world).write(proposal)

    assert world.timer.waits == [pytest.approx(0.1)]


async def test_a_write_proved_not_recorded_waits_before_it_is_sent_again() -> None:
    world, script, proposal = await writing(WriteOutcomeUnknown())
    await tried(writes(world).write(proposal))
    await writes(world).not_found(proposal)
    await writes(world).write(proposal)

    assert (world.timer.waits, script.sent) == ([WAIT], 2)


async def test_a_write_the_breaker_held_back_does_not_wait_when_it_is_tried_again() -> None:
    world, script, proposal = await writing(CircuitOpen())
    await tried(writes(world).write(proposal))
    await writes(world).write(proposal)

    assert (world.timer.waits, script.sent) == ([], 2)


async def test_a_write_the_service_refused_does_not_wait_when_it_is_tried_again() -> None:
    world, _, proposal = await writing(NotAuthorized())
    await tried(writes(world).write(proposal))
    await blocked(writes(world).write(proposal))

    assert world.timer.waits == []


async def test_a_write_already_recorded_is_refused_again_without_a_wait() -> None:
    world, _, proposal = await writing()
    await writes(world).write(proposal)
    reason = await blocked(writes(world).write(proposal))

    assert (reason, world.timer.waits) == (BlockReason.ALREADY_SENT, [])


async def test_only_one_resend_waits_for_each_send_that_failed() -> None:
    world, script, proposal = await writing(ServiceUnreachable(), ServiceUnreachable())
    for _ in range(2):
        await tried(writes(world).write(proposal))
    await writes(world).write(proposal)

    assert (world.timer.waits, script.sent) == ([WAIT, WAIT], 3)


async def test_facts_that_change_during_the_wait_stop_the_resend() -> None:
    world, script, proposal = await writing(ServiceUnreachable())
    await tried(writes(world).write(proposal))

    async def the_caller_corrects_a_detail(_: float) -> None:
        await world.facts(revision=2, people=4)

    world.timer.on_wait = the_caller_corrects_a_detail
    await blocked(writes(world).write(proposal))

    assert script.sent == 1


async def test_a_caller_who_loses_their_authority_during_the_wait_stops_the_resend() -> None:
    world, script, proposal = await writing(ServiceUnreachable())
    await tried(writes(world).write(proposal))

    async def refuse(context: CallContext, ref: TicketRef) -> TicketRouting:
        raise NotAuthorized

    async def the_ticket_is_no_longer_theirs(_: float) -> None:
        world.service.tickets.routing = refuse  # type: ignore[method-assign]

    world.timer.on_wait = the_ticket_is_no_longer_theirs
    await tried(writes(world).write(proposal))

    assert script.sent == 1


async def test_writes_sent_again_together_leave_once() -> None:
    world, script, proposal = await writing(ServiceUnreachable())
    await tried(writes(world).write(proposal))
    results = await asyncio.gather(
        writes(world).write(proposal), writes(world).write(proposal), return_exceptions=True
    )

    assert (script.sent, sum(isinstance(result, Receipt) for result in results)) == (2, 1)


async def test_writes_sent_again_together_both_wait() -> None:
    world, script, proposal = await writing(ServiceUnreachable())
    await tried(writes(world).write(proposal))

    async def let_the_other_in(_: float) -> None:
        await asyncio.sleep(0)

    world.timer.on_wait = let_the_other_in
    await asyncio.gather(
        writes(world).write(proposal), writes(world).write(proposal), return_exceptions=True
    )

    assert (world.timer.waits, script.sent) == ([WAIT, WAIT], 2)


async def test_a_wait_that_was_cancelled_is_still_owed_by_the_next_resend() -> None:
    world, _, proposal = await writing(ServiceUnreachable())
    await tried(writes(world).write(proposal))

    async def cancelled(_: float) -> None:
        raise asyncio.CancelledError

    world.timer.on_wait = cancelled
    with pytest.raises(asyncio.CancelledError):
        await writes(world).write(proposal)
    world.timer.on_wait = None
    await writes(world).write(proposal)

    assert world.timer.waits == [WAIT, WAIT]


# Handoffs


async def test_a_first_handoff_does_not_wait() -> None:
    world, _ = handing_off()
    await hand_off(world)

    assert world.timer.waits == []


async def test_a_handoff_that_never_left_waits_before_it_is_sent_again() -> None:
    world, script = handing_off(ServiceUnreachable())
    await tried(hand_off(world))
    await hand_off(world)

    assert (world.timer.waits, script.sent) == ([WAIT], 2)


async def test_a_handoff_with_an_unknown_outcome_is_refused_again_without_a_wait() -> None:
    world, script = handing_off(WriteAnswerLost())
    await tried(hand_off(world))
    reason = await blocked(hand_off(world))

    assert (reason, world.timer.waits, script.sent) == (BlockReason.ALREADY_SENT, [], 1)


# Pushes


async def test_a_first_push_does_not_wait() -> None:
    world, _ = pushing(APPROVED)
    await world.push()

    assert world.timer.waits == []


@pytest.mark.parametrize("error", [IdentityUnavailable(), ServiceUnreachable()])
async def test_a_push_that_failed_on_the_way_waits_before_the_next(error: Exception) -> None:
    world, identity = pushing(error, APPROVED)
    await tried(world.push())
    await world.push()

    assert (world.timer.waits, identity.pushes) == ([WAIT], 2)


async def test_a_push_the_breaker_held_back_does_not_wait_when_it_is_tried_again() -> None:
    world, identity = pushing(CircuitOpen(), APPROVED)
    await tried(world.push())
    await world.push()

    assert (world.timer.waits, identity.pushes) == ([], 2)


async def test_a_push_the_breaker_held_back_uses_no_attempt() -> None:
    world, _ = pushing(CircuitOpen(), IdentityUnavailable(), APPROVED)
    await tried(world.push())
    await tried(world.push())

    assert await world.push() == APPROVED


async def test_a_third_push_is_refused_without_a_wait() -> None:
    world, identity = pushing(IdentityUnavailable(), IdentityUnavailable())
    await tried(world.push())
    await tried(world.push())
    reason = await blocked(world.push())

    assert (reason, world.timer.waits, identity.pushes) == (
        BlockReason.VERIFICATION_LIMIT,
        [WAIT],
        2,
    )


async def test_a_push_for_someone_else_after_an_outage_is_refused_without_a_wait() -> None:
    world, identity = pushing(IdentityUnavailable(), APPROVED)
    await tried(world.push())
    reason = await blocked(world.push("EMP-2"))

    assert (reason, world.timer.waits, identity.pushes) == (
        BlockReason.VERIFICATION_LIMIT,
        [],
        1,
    )


async def test_pushes_sent_again_together_leave_once() -> None:
    world, identity = pushing(IdentityUnavailable(), APPROVED)
    await tried(world.push())
    await asyncio.gather(world.push(), world.push(), return_exceptions=True)

    assert identity.pushes == 2
