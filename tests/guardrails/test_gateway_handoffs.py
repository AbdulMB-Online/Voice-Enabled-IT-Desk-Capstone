"""A handoff can always be made, and is never made twice."""

import asyncio
from dataclasses import replace

import pytest
from support.gateway import GuardedWorld, PausingJournal, blocked, speech

from deskagent.adapters.fake.handoffs import FakeHandoffs
from deskagent.contracts import (
    Agent,
    BlockReason,
    CallContext,
    HandoffAction,
    HandoffReason,
    JournalState,
    QueueId,
    Receipt,
    RedactedText,
    WriteKind,
)
from deskagent.guardrails.handoff_texts import HANDOFF_TEXTS
from deskagent.guardrails.numbers import number_groups
from deskagent.guardrails.writes import write_key
from deskagent.ports import InvalidRequest, ServiceUnreachable, WriteAnswerLost

QUEUE = QueueId("Q-APP-FOLLOWUP")
FIXED = HANDOFF_TEXTS[HandoffReason.CANNOT_DECIDE]


async def hand_off(
    world: GuardedWorld,
    summary: str | None = None,
    agent: Agent = Agent.ORCHESTRATOR,
    template: str | None = None,
) -> Receipt:
    return await world.ports(agent).writes.hand_off(
        QUEUE,
        HandoffReason.CANNOT_DECIDE,
        summary=None if summary is None else RedactedText(summary),
        template=template,
    )


def texts(world: GuardedWorld) -> list[str]:
    return [write.text for write in world.desk.writes]


@pytest.mark.parametrize("agent", [Agent.TICKET, Agent.ORCHESTRATOR])
async def test_an_unverified_caller_can_be_handed_off(agent: Agent) -> None:
    world = await GuardedWorld("CALL-PUSH").started()

    await hand_off(world, agent=agent)

    assert [(write.text, write.client) for write in world.desk.writes] == [(FIXED, agent)]


async def test_a_summary_that_passes_is_used() -> None:
    world = await GuardedWorld().started()

    await hand_off(world, "The caller could not say which workspace.")

    assert texts(world) == ["The caller could not say which workspace."]


async def test_a_summary_may_use_the_numbers_of_its_template() -> None:
    world = await GuardedWorld().started()

    await hand_off(world, "Approval takes 2 working days.", template="two_days")

    assert texts(world) == ["Approval takes 2 working days."]


async def test_a_template_nobody_approved_does_not_use_up_the_handoff() -> None:
    world = await GuardedWorld().started()
    with pytest.raises(ValueError, match="no approved template"):
        await hand_off(world, "Please call back.", template="made_up")

    await hand_off(world)

    assert texts(world) == [FIXED]


async def test_a_summary_that_is_blocked_gives_way_to_the_fixed_text() -> None:
    world = GuardedWorld()
    world.caller.opens_with(world.call_id, speech("my password is bluebird"))
    await world.started()

    await hand_off(world, "The password bluebird stopped working.")

    assert texts(world) == [FIXED]


async def test_a_blocked_summary_is_traced() -> None:
    world = await GuardedWorld().started()

    await hand_off(world, "It affects 25 people.")

    assert await world.blocks() == [(Agent.ORCHESTRATOR, "hand_off", "unknown_number")]


async def test_a_handoff_is_journalled() -> None:
    world = await GuardedWorld().started()

    await hand_off(world)

    (entry,) = await world.stores.journal.entries(world.call_id)
    assert (entry.target, entry.state) == (QUEUE, JournalState.COMMITTED)


async def test_a_handoff_is_made_with_the_fixed_text_while_the_journal_is_down() -> None:
    world = await GuardedWorld().started()
    world.memory.go_down()

    await hand_off(world, "The caller could not say which workspace.")

    assert texts(world) == [FIXED]


@pytest.mark.parametrize("journal_down", [False, True])
async def test_a_second_handoff_to_the_same_queue_never_leaves(journal_down: bool) -> None:
    world = await GuardedWorld().started()
    if journal_down:
        world.memory.go_down()
    await hand_off(world)

    reason = await blocked(hand_off(world))

    assert (reason, len(world.desk.writes)) == (BlockReason.ALREADY_SENT, 1)


async def test_handoffs_made_together_leave_once() -> None:
    world = await GuardedWorld().started()

    await asyncio.gather(*(hand_off(world) for _ in range(5)), return_exceptions=True)

    assert len(world.desk.writes) == 1


async def test_a_handoff_already_in_the_journal_is_not_sent() -> None:
    world = await GuardedWorld().started()
    key = write_key(HandoffAction(queue=QUEUE))
    await world.stores.journal.begin(world.call_id, key, WriteKind.HANDOFF, QUEUE)

    reason = await blocked(hand_off(world))

    assert (reason, world.desk.writes) == (BlockReason.ALREADY_SENT, [])


async def test_a_handoff_cancelled_before_it_left_may_be_made_later() -> None:
    world = GuardedWorld()
    journal = PausingJournal()
    world.stores = replace(world.stores, journal=journal)
    world.connect()
    await world.started()
    first = asyncio.ensure_future(hand_off(world))
    await journal.reached.wait()
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    journal.go_on.set()

    await hand_off(world)

    assert texts(world) == [FIXED]


class FailingHandoffs(FakeHandoffs):
    error: Exception
    sent = 0

    async def hand_off(
        self, context: CallContext, action: HandoffAction, summary: RedactedText
    ) -> Receipt:
        self.sent += 1
        raise self.error


def failing(error: Exception) -> tuple[GuardedWorld, FailingHandoffs]:
    world = GuardedWorld()
    handoffs = FailingHandoffs(world.desk)
    handoffs.error = error
    world.service = replace(world.service, handoffs=handoffs)
    world.connect()
    return world, handoffs


@pytest.mark.parametrize("journal_down", [False, True])
async def test_a_handoff_with_an_unknown_outcome_is_never_sent_again(journal_down: bool) -> None:
    world, handoffs = failing(WriteAnswerLost())
    if journal_down:
        world.memory.go_down()
    with pytest.raises(WriteAnswerLost):
        await hand_off(world)

    reason = await blocked(hand_off(world))

    assert (reason, handoffs.sent) == (BlockReason.ALREADY_SENT, 1)


async def test_a_handoff_that_never_left_may_be_sent_again() -> None:
    world, handoffs = failing(ServiceUnreachable())
    for _ in range(2):
        with pytest.raises(ServiceUnreachable):
            await hand_off(world)

    assert handoffs.sent == 2


async def test_a_queue_that_spells_a_suspected_secret_never_leaves() -> None:
    world = GuardedWorld()
    world.caller.opens_with(world.call_id, speech("my password is bluebird"))
    await world.started()

    reason = await blocked(
        world.ports(Agent.TICKET).writes.hand_off(QueueId("bluebird"), HandoffReason.CANNOT_DECIDE)
    )

    assert (reason, world.desk.writes) == (BlockReason.SUSPECTED_SECRET, [])


@pytest.mark.parametrize("reason", list(HandoffReason))
def test_every_reason_has_a_fixed_text_without_numbers(reason: HandoffReason) -> None:
    text = HANDOFF_TEXTS[reason]

    assert [group for group in number_groups(text) if not group.ordinary_word] == []


@pytest.mark.parametrize("journal_down", [False, True])
@pytest.mark.parametrize(
    ("error", "not_received"),
    [(ServiceUnreachable(), True), (InvalidRequest(), True), (WriteAnswerLost(), False)],
    ids=["never left", "refused", "answer lost"],
)
async def test_a_handoff_is_known_not_received_only_when_that_is_certain(
    error: Exception, not_received: bool, journal_down: bool
) -> None:
    world, _ = failing(error)
    if journal_down:
        world.memory.go_down()
    with pytest.raises(type(error)):
        await hand_off(world)

    assert world.ports(Agent.ORCHESTRATOR).writes.not_received(QUEUE) is not_received


async def test_a_handoff_never_tried_is_not_said_to_be_not_received() -> None:
    world = await GuardedWorld().started()

    assert world.ports(Agent.ORCHESTRATOR).writes.not_received(QUEUE) is False
