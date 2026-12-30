"""The order a call ends in, and that nothing of it is left behind."""

import asyncio
from contextlib import suppress

import pytest
from support.call_agents import handoff, proceed, the_facts
from support.calls import CallTest
from support.faults import Faulty
from support.limits import limits
from support.world import ANA

from deskagent.contracts import (
    Agent,
    CallCheckpoint,
    CallEnding,
    CaseType,
    GoalEnd,
    GoalResult,
    HandoffReason,
    InformTurn,
    NeedEnding,
    NoInputEvent,
    Outcome,
    QueueId,
    TicketStatus,
    Verification,
)
from deskagent.guardrails.handoff_texts import HANDOFF_TEXTS
from deskagent.ports import (
    PortError,
    ServiceUnreachable,
    StoreUnavailable,
    TurnOutcomeUnknown,
    WriteAnswerLost,
)


async def test_call_result_is_kept_before_the_goodbye() -> None:
    test = CallTest()
    kept: list[object] = []

    async def finish(*_: object) -> None:
        kept.extend(await test.checkpoints.all())

    orchestrator = test.orchestrator
    make = test.team._make

    def with_finish(setup: object):
        agents = make(setup)
        agents.conversation.finish = finish
        return agents

    test.team._make = with_finish

    entry = await orchestrator.work(test.call)

    assert kept == [CallCheckpoint(call_id=test.world.call_id, entry=entry)]


async def test_call_finished_is_marked_closed() -> None:
    test = CallTest()

    entry = await test.work()

    assert await test.checkpoints.all() == (
        CallCheckpoint(call_id=test.world.call_id, entry=entry, closed=True),
    )


async def test_call_conversation_that_cannot_say_goodbye_is_closed_anyway() -> None:
    test = CallTest()
    orchestrator = test.orchestrator
    make = test.team._make

    async def broken(*_: object) -> None:
        raise RuntimeError

    def with_broken_finish(setup: object):
        agents = make(setup)
        agents.conversation.finish = broken
        return agents

    test.team._make = with_broken_finish

    await orchestrator.work(test.call)

    assert test.world.desk.state(test.world.call_id).ended


async def test_call_that_could_not_be_closed_is_left_for_recovery() -> None:
    test = CallTest(decisions=[proceed(None)])
    test.service = type(test.service)(
        **{
            **vars(test.service),
            "caller": Faulty(test.caller, turn=[TurnOutcomeUnknown(), TurnOutcomeUnknown()]),
        }
    )

    await test.work()

    assert not (await test.checkpoints.all())[0].closed


async def test_call_the_caller_hears_only_a_confirmed_handoff() -> None:
    test = CallTest(decisions=[handoff()])
    test.service = type(test.service)(
        **{
            **vars(test.service),
            "handoffs": Faulty(test.service.handoffs, hand_off=[WriteAnswerLost()]),
        }
    )

    entry = await test.work()

    told = test.conversation.ending.needs[0]
    assert (entry.next_owner, told.handed_off, told.next_owner) == ("", False, None)


async def test_call_the_caller_hears_how_every_need_ended() -> None:
    status = TicketStatus(ticket_ref="IT-1001", state="pending_owner", owner="GRP-ACCESS")
    test = CallTest(
        facts=the_facts({}, {}), decisions=[proceed(None, ticket_status=status), handoff()]
    )

    await test.work()

    assert test.conversation.ending == CallEnding(
        needs=(
            NeedEnding(
                need_number=1,
                outcome=Outcome.STATUS_ONLY,
                reference="IT-1001",
                next_owner="GRP-ACCESS",
                ticket_status=status,
            ),
            NeedEnding(
                need_number=2,
                outcome=Outcome.SECURE_HANDOFF,
                next_owner="Q-APP-FOLLOWUP",
                handed_off=True,
            ),
        )
    )


@pytest.mark.parametrize(
    ("reason", "case_type", "refused"),
    [
        (HandoffReason.NOT_AUTHORIZED, CaseType.STATUS_FOLLOWUP, True),
        (HandoffReason.NOT_AUTHORIZED, CaseType.SERVICE_REQUEST, False),
        (HandoffReason.CANNOT_DECIDE, CaseType.STATUS_FOLLOWUP, False),
    ],
    ids=["ticket", "request for someone else", "undecided"],
)
async def test_call_the_goodbye_knows_when_a_ticket_was_refused(
    reason: HandoffReason, case_type: CaseType, refused: bool
) -> None:
    test = CallTest(decisions=[handoff(reason, case_type=case_type)])

    await test.work()

    assert test.conversation.ending.needs[0].ticket_refused is refused


async def test_call_a_long_goodbye_still_leaves_a_turn_to_close() -> None:
    test = CallTest(settings=limits(turns_to_finish=2))
    make = test.team._make

    def talkative(setup: object):
        agents = make(setup)

        async def finish(*_: object) -> None:
            while True:
                await agents.conversation._ports.line.say(InformTurn(say="One more thing."))

        agents.conversation.finish = finish
        return agents

    test.team._make = talkative

    await test.work()

    assert test.world.desk.state(test.world.call_id).ended


async def test_call_an_uncertain_handoff_is_never_sent_again() -> None:
    test = CallTest(facts=the_facts({}, {}), decisions=[handoff(), RuntimeError("bug")])
    handoffs = Faulty(test.service.handoffs, hand_off=[WriteAnswerLost()])
    test.service = type(test.service)(**{**vars(test.service), "handoffs": handoffs})

    await test.work()

    assert handoffs.calls == ["hand_off"]


async def test_call_ended_by_a_hang_up_claims_no_handoff() -> None:
    test = CallTest()
    test.caller.hangs_up_after = 0

    entry = await test.work()

    assert (entry.outcome, entry.next_owner, test.writes) == (Outcome.SECURE_HANDOFF, "", [])


async def test_call_a_broken_agent_team_is_still_handed_off() -> None:
    test = CallTest()

    def broken(_: object) -> None:
        raise RuntimeError

    test.team._make = broken

    entry = await test.work()

    assert (entry.next_owner, entry.verification) == (
        "Q-APP-FOLLOWUP",
        Verification.VERIFIED_SESSION,
    )


async def test_call_that_never_started_keeps_no_result() -> None:
    test = CallTest()

    async def never_leaves(context: object) -> None:
        raise ServiceUnreachable

    test.caller.start = never_leaves  # type: ignore[assignment, method-assign]

    with pytest.raises(ServiceUnreachable):
        await test.work()

    assert await test.checkpoints.all() == (CallCheckpoint(call_id=test.world.call_id),)


async def test_call_whose_start_got_no_answer_is_handed_off() -> None:
    test = CallTest()

    class LostStart(Faulty):
        async def start(self, context: object) -> None:
            await test.caller.start(context)
            raise TurnOutcomeUnknown

    test.service = type(test.service)(**{**vars(test.service), "caller": LostStart(test.caller)})

    await test.work()

    assert test.writes == [("handoff", "Q-APP-FOLLOWUP")]


async def test_call_whose_start_got_no_answer_still_names_a_signed_in_caller() -> None:
    test = CallTest()

    class LostStart(Faulty):
        async def start(self, context: object) -> None:
            await test.caller.start(context)
            raise TurnOutcomeUnknown

    test.service = type(test.service)(**{**vars(test.service), "caller": LostStart(test.caller)})

    entry = await test.work()

    assert (entry.verification, entry.caller_employee_id) == (Verification.VERIFIED_SESSION, ANA)


@pytest.mark.parametrize("status", [None, ServiceUnreachable()])
async def test_call_not_known_to_have_started_is_left_for_recovery(
    status: Exception | None,
) -> None:
    test = CallTest()
    queue = Faulty(test.service.queue, status=[status] if status else [])
    caller = Faulty(test.caller, start=[TurnOutcomeUnknown()])
    test.service = type(test.service)(**{**vars(test.service), "caller": caller, "queue": queue})

    with suppress(PortError):
        await test.work()

    held = (await test.checkpoints.all())[0]
    assert (held.entry, held.closed, test.writes) == (None, False, [])


async def test_call_that_cannot_be_checkpointed_is_not_started() -> None:
    test = CallTest()
    test.checkpoints.outage.down = True

    with pytest.raises(StoreUnavailable):
        await test.work()

    assert not test.world.desk.state(test.world.call_id).started


async def test_call_a_record_store_that_is_down_does_not_change_the_result() -> None:
    test = CallTest()

    class Down:
        async def append_step(self, *_: object) -> None:
            raise StoreUnavailable

        save_call = append_step

    orchestrator = test.orchestrator
    orchestrator._records = Down()

    assert (await orchestrator.work(test.call)).outcome is Outcome.UPDATE_EXISTING


async def test_call_is_saved_for_later_calls_to_compare() -> None:
    test = CallTest()

    await test.work()

    saved = await test.world.stores.records.call(test.world.call_id)
    assert saved is not None and saved.references == ("IT-1001",)


@pytest.mark.parametrize(
    "script",
    [
        {},
        {"decisions": [handoff()]},
        {"decisions": [RuntimeError("bug")]},
        {"steps": [GoalResult(end=GoalEnd.HUNG_UP, facts=the_facts())]},
    ],
    ids=["finished", "handed off", "failed", "hung up"],
)
async def test_call_overlay_is_gone_however_it_ends(script: dict[str, object]) -> None:
    test = CallTest(**script)

    await test.work()

    assert test.overlays.open_calls == frozenset()


async def test_call_overlay_is_gone_when_the_run_is_cancelled() -> None:
    test = CallTest()
    waiting = asyncio.Event()

    async def forever(*_: object) -> None:
        waiting.set()
        await asyncio.Event().wait()

    make = test.team._make

    def stuck(setup: object):
        agents = make(setup)
        agents.conversation.open = forever
        return agents

    test.team._make = stuck
    task = asyncio.create_task(test.work())
    await waiting.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert (test.overlays.open_calls, test.writes) == (frozenset(), [])


async def test_call_failure_says_why_it_was_handed_off() -> None:
    test = CallTest(decisions=[ServiceUnreachable()])

    await test.work()

    write = test.world.desk.writes[0]
    assert (write.action.queue, write.text, write.client) == (
        QueueId("Q-APP-FOLLOWUP"),
        HANDOFF_TEXTS[HandoffReason.DEPENDENCY_DOWN],
        Agent.ORCHESTRATOR,
    )


async def test_call_that_opens_in_silence_is_handed_off_as_unanswered() -> None:
    test = CallTest()
    test.caller.opens_with(test.world.call_id, NoInputEvent())

    await test.work()

    texts = [write.text for write in test.world.desk.writes]

    assert texts == [HANDOFF_TEXTS[HandoffReason.NO_RESPONSE]]
