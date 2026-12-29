"""Every call is worked once, and one that goes wrong costs only itself."""

import asyncio
from dataclasses import replace
from pathlib import Path

import pytest
from support.call_agents import ScriptedTriage, compromise, reset
from support.faults import Faulty
from support.gateway import STARTED
from support.queue import CALLS, QueueTest
from support.stores import INFO

from deskagent.adapters.files import create_run
from deskagent.adapters.memory import MemoryStores
from deskagent.contracts import (
    Agent,
    CallCheckpoint,
    CallContext,
    CallId,
    CallRecord,
    CallStart,
    CallStatus,
    CaseSignature,
    CaseType,
    Outcome,
    StepKind,
)
from deskagent.orchestration.queue_runner import QueueAlreadyWorked
from deskagent.orchestration.team import CallAgents, CallSetup
from deskagent.ports import ServiceUnreachable, TurnOutcomeUnknown
from deskagent.resilience.breaker import Request


async def test_queue_gives_one_entry_for_each_call_in_order(tmp_path: Path) -> None:
    report = await QueueTest(tmp_path).run()

    assert [entry.call_id for entry in report.entries] == list(CALLS)


async def test_queue_closes_every_call(tmp_path: Path) -> None:
    test = QueueTest(tmp_path)

    report = await test.run()

    assert (report.unfinished, all(test.desk.state(call).ended for call in CALLS)) == ((), True)


async def test_queue_a_service_with_worked_calls_is_refused(tmp_path: Path) -> None:
    test = QueueTest(tmp_path)
    test.desk.start_call(CALLS[2])

    with pytest.raises(QueueAlreadyWorked):
        await test.run()


async def test_queue_refused_starts_no_call(tmp_path: Path) -> None:
    test = QueueTest(tmp_path)
    test.desk.start_call(CALLS[2])
    with pytest.raises(QueueAlreadyWorked):
        await test.run()

    assert [test.desk.state(call).started for call in CALLS].count(True) == 1


async def test_queue_never_works_more_calls_at_once_than_allowed(tmp_path: Path) -> None:
    test = QueueTest(tmp_path)
    test.at_once = 2
    most = 0

    def watched(setup: CallSetup) -> CallAgents:
        nonlocal most
        agents = test.hands_off(setup)
        opened = agents.conversation.open

        async def slowly(opening: object) -> object:
            nonlocal most
            most = max(most, len(test.overlays.open_calls))
            await asyncio.sleep(0)
            return await opened(opening)

        agents.conversation.open = slowly
        return agents

    test.make = watched

    await test.run()

    assert most == 2


async def test_queue_a_call_that_breaks_does_not_stop_the_others(tmp_path: Path) -> None:
    test = QueueTest(tmp_path)

    def broken_once(setup: CallSetup) -> CallAgents:
        if setup.call_id == CALLS[0]:
            raise RuntimeError
        return test.hands_off(setup)

    test.make = broken_once

    await test.run()

    assert test.handoffs() == sorted(CALLS)


async def test_queue_a_start_that_never_left_is_tried_again(tmp_path: Path) -> None:
    test = QueueTest(tmp_path)
    caller = Faulty(test.caller, start=[ServiceUnreachable()])
    test.service = replace(test.service, caller=caller)

    report = await test.run()

    assert (report.unfinished, caller.calls.count("start")) == ((), len(CALLS) + 1)


async def test_queue_a_call_that_never_started_is_reported_as_unfinished(tmp_path: Path) -> None:
    test = QueueTest(tmp_path)
    test.at_once = 1
    start = test.caller.start

    async def refuse_the_first(context: CallContext) -> CallStart:
        if context.call_id == CALLS[0]:
            raise ServiceUnreachable
        return await start(context)

    test.caller.start = refuse_the_first  # type: ignore[method-assign]

    report = await test.run()

    assert (report.unfinished, report.entries[0].next_owner, len(report.entries)) == (
        (CALLS[0],),
        "",
        len(CALLS),
    )


async def test_queue_a_status_that_cannot_be_read_stops_the_run(tmp_path: Path) -> None:
    test = QueueTest(tmp_path)

    class NoStatus:
        calls = test.service.queue.calls

        async def status(self, _: object) -> None:
            raise ServiceUnreachable

    test.service = type(test.service)(**{**vars(test.service), "queue": NoStatus()})

    with pytest.raises(ServiceUnreachable):
        await test.run()


async def test_queue_overlays_are_all_gone_at_the_end(tmp_path: Path) -> None:
    test = QueueTest(tmp_path)

    await test.run()

    assert test.overlays.open_calls == frozenset()


async def test_queue_outcomes_are_not_mixed_up_between_calls(tmp_path: Path) -> None:
    test = QueueTest(tmp_path)

    report = await test.run()

    assert {entry.outcome for entry in report.entries} == {Outcome.SECURE_HANDOFF}


# After a crash


class Crash(BaseException):
    """The process dies, so nothing that handles errors gets to run."""


async def crash_in(test: QueueTest, call: CallId, where: str, *, after: bool = False) -> None:
    """Runs until the call reaches that agent method, and stops everything there."""

    def dying(setup: CallSetup) -> CallAgents:
        agents = test.hands_off(setup)
        agent = agents.ticket if where == "hand_off" else agents.conversation
        real = getattr(agent, where)

        async def die(*args: object) -> None:
            if after:
                await real(*args)
            raise Crash

        if setup.call_id == call:
            setattr(agent, where, die)
        return agents

    test.make, test.at_once = dying, 1
    with pytest.raises(BaseException) as stopped:
        await test.run()
    assert (
        stopped.group_contains(Crash)
        if isinstance(stopped.value, BaseExceptionGroup)
        else isinstance(stopped.value, Crash)
    )
    test.make = test.hands_off


async def test_recovery_an_interrupted_call_is_handed_off_and_closed(tmp_path: Path) -> None:
    test = QueueTest(tmp_path)
    await crash_in(test, CALLS[1], "open")

    report = await test.run(recover=True)

    assert (test.handoffs(), report.unfinished, report.interrupted) == (
        sorted(CALLS),
        (),
        (CALLS[1],),
    )


async def test_recovery_adds_its_steps_after_the_ones_from_before(tmp_path: Path) -> None:
    test = QueueTest(tmp_path)
    test.database = MemoryStores().ports()
    await crash_in(test, CALLS[1], "open")

    await test.run(recover=True)

    steps = await test.database.records.steps_for(CALLS[1])
    assert [(step.seq, step.detail.kind) for step in steps] == [
        (1, StepKind.VERIFY),
        (2, StepKind.HANDOFF),
    ]


async def test_recovery_leaves_a_record_of_the_call(tmp_path: Path) -> None:
    test = QueueTest(tmp_path)
    test.database = MemoryStores().ports()
    await crash_in(test, CALLS[1], "open")

    await test.run(recover=True)

    record = await test.database.records.call(CALLS[1])
    assert record is not None and record.signature.outcome is Outcome.SECURE_HANDOFF


async def test_recovery_keeps_the_record_a_call_already_had(tmp_path: Path) -> None:
    """It may name a ticket that was written just before the crash."""
    test = QueueTest(tmp_path)
    test.database = MemoryStores().ports()
    await crash_in(test, CALLS[1], "open")
    before = CallRecord(
        call_id=CALLS[1],
        started_at=STARTED,
        references=("IT-1001",),
        signature=CaseSignature(
            case_type=CaseType.SERVICE_REQUEST, outcome=Outcome.UPDATE_EXISTING, resolved=False
        ),
    )
    await test.database.record_writes.save_call(before)

    await test.run(recover=True)

    assert await test.database.records.call(CALLS[1]) == before


async def test_recovery_hands_off_when_the_records_are_down(tmp_path: Path) -> None:
    test, memory = QueueTest(tmp_path), MemoryStores()
    test.database = memory.ports()
    await crash_in(test, CALLS[1], "open")
    memory.go_down()

    report = await test.run(recover=True)

    assert (test.handoffs(), report.unfinished) == (sorted(CALLS), ())


async def test_recovery_a_call_is_never_started_twice(tmp_path: Path) -> None:
    test = QueueTest(tmp_path)
    starts: list[str] = []
    start = test.caller.start

    async def counted(context: object) -> object:
        starts.append(context.call_id)
        return await start(context)

    test.caller.start = counted
    await crash_in(test, CALLS[1], "open")

    await test.run(recover=True)

    assert sorted(starts) == sorted(CALLS)


async def test_recovery_an_uncertain_handoff_is_not_sent_again(tmp_path: Path) -> None:
    test = QueueTest(tmp_path)

    class DyingHandoffs:
        """Recorded by the service, and then we die before hearing so."""

        async def hand_off(self, *args: object, **kwargs: object) -> None:
            await real.hand_off(*args)
            raise Crash

    real = test.service.handoffs
    whole = test.service
    test.service = type(whole)(**{**vars(whole), "handoffs": DyingHandoffs()})
    test.at_once = 1
    with pytest.raises(BaseException):  # noqa: B017 - the crash may arrive in a group
        await test.run()
    test.service = whole

    report = await test.run(recover=True)

    assert (test.handoffs().count(CALLS[0]), report.entries[0].next_owner) == (1, "")


async def test_recovery_a_confirmed_handoff_is_reported_and_not_repeated(tmp_path: Path) -> None:
    test = QueueTest(tmp_path)
    await crash_in(test, CALLS[0], "hand_off", after=True)

    report = await test.run(recover=True)

    assert (test.handoffs().count(CALLS[0]), report.entries[0].next_owner) == (
        1,
        "Q-APP-FOLLOWUP",
    )


async def test_recovery_a_call_with_a_result_is_only_closed(tmp_path: Path) -> None:
    test = QueueTest(tmp_path)
    await crash_in(test, CALLS[0], "finish")
    kept = (await test.run_folder.checkpoints.all())[0].entry

    report = await test.run(recover=True)

    assert (report.entries[0], test.desk.state(CALLS[0]).ended, report.interrupted) == (
        kept,
        True,
        (),
    )


async def test_recovery_sends_no_push_and_no_other_write(tmp_path: Path) -> None:
    test = QueueTest(tmp_path)
    await crash_in(test, CALLS[3], "open")

    await test.run(recover=True)

    assert (test.pushes(), {write.kind.value for write in test.desk.writes}) == (0, {"handoff"})


async def test_recovery_names_only_a_caller_the_service_verified(tmp_path: Path) -> None:
    test = QueueTest(tmp_path)
    await crash_in(test, CALLS[0], "open")

    report = await test.run(recover=True)

    assert (report.entries[0].verification.value, report.entries[0].caller_employee_id) == (
        "verified_session",
        "EMP-1001",
    )


async def test_recovery_of_a_finished_run_changes_nothing(tmp_path: Path) -> None:
    test = QueueTest(tmp_path)
    first = await test.run()
    turns = len(test.caller.turns)

    second = await test.run(recover=True)

    assert (second.entries, len(test.caller.turns)) == (first.entries, turns)


async def test_recovery_a_goodbye_that_is_lost_leaves_the_call_unfinished(tmp_path: Path) -> None:
    test = QueueTest(tmp_path)
    await crash_in(test, CALLS[0], "finish")
    whole = test.service
    lost = Faulty(test.caller, turn=[ServiceUnreachable()])
    test.service = type(whole)(**{**vars(whole), "caller": lost})

    report = await test.run(recover=True)

    assert report.unfinished == (CALLS[0],)


async def test_recovery_a_call_whose_start_was_lost_is_worked(tmp_path: Path) -> None:
    test = QueueTest(tmp_path)
    working = test.service
    faulty = Faulty(test.caller, start=[TurnOutcomeUnknown()])
    test.service = replace(working, caller=faulty)
    first = await test.run()
    test.service = working

    second = await test.run(recover=True)

    assert (len(first.unfinished), second.unfinished, len(test.handoffs())) == (1, (), len(CALLS))


async def test_recovery_with_the_folder_of_another_run_is_refused(tmp_path: Path) -> None:
    """Otherwise every call it knows nothing of would be reported as a blank handoff."""
    worked = QueueTest(tmp_path / "first")
    await worked.run()
    other = QueueTest(tmp_path / "second")
    create_run(other.folder, INFO)
    other.desk, other.caller, other.service = worked.desk, worked.caller, worked.service

    with pytest.raises(QueueAlreadyWorked):
        await other.run(recover=True)


async def test_recovery_a_call_already_sent_to_security_is_reported_as_that(tmp_path: Path) -> None:
    test = QueueTest(tmp_path)
    ordinary = test.hands_off

    def suspicious(setup: CallSetup) -> CallAgents:
        return replace(ordinary(setup), triage=ScriptedTriage(compromise()))

    test.hands_off = suspicious
    await crash_in(test, CALLS[0], "finish")
    held = test.run_folder.checkpoints
    path = next((test.folder / "calls").glob(f"{CALLS[0]}*"))
    path.write_text(CallCheckpoint(call_id=CALLS[0]).model_dump_json(), encoding="utf-8")
    assert (await held.all())[0].entry is None

    entry = (await test.run(recover=True)).entries[0]

    assert (entry.outcome, entry.next_owner) == (Outcome.SECURITY_ESCALATION, "Q-SECOPS")


async def test_recovery_a_call_already_sent_to_identity_recovery_is_a_security_case(
    tmp_path: Path,
) -> None:
    test = QueueTest(tmp_path)
    ordinary = test.hands_off

    def suspicious(setup: CallSetup) -> CallAgents:
        return replace(ordinary(setup), triage=ScriptedTriage(reset()))

    test.hands_off = suspicious
    await crash_in(test, CALLS[0], "finish")
    held = test.run_folder.checkpoints
    path = next((test.folder / "calls").glob(f"{CALLS[0]}*"))
    path.write_text(CallCheckpoint(call_id=CALLS[0]).model_dump_json(), encoding="utf-8")
    assert (await held.all())[0].entry is None

    entry = (await test.run(recover=True)).entries[0]

    assert (entry.case_type, entry.outcome, entry.next_owner) == (
        CaseType.SECURITY,
        Outcome.SECURE_HANDOFF,
        "Q-IDENTITY-RECOVERY",
    )


# Waiting for the service (VOI-6)

FIRST_LOOK = len(CALLS)  # the run reads every call's status once before it works any
BUDGET = 300


class WatchedQueue:
    """The fake queue behind the breaker, as the real adapter is, once the run has had its
    first look. A test says whether the service answers."""

    def __init__(self, test: QueueTest) -> None:
        self._queue = test.service.queue
        self._breaker = test.resilience.breaker
        self._looks_left = FIRST_LOOK
        self.answering = True
        self.probes: list[CallId] = []
        self.calls = self._queue.calls

    async def status(self, context: CallContext) -> CallStatus:
        if self._looks_left:
            self._looks_left -= 1
            return await self._queue.status(context)
        self.probes.append(context.call_id)
        return await self._breaker.send(context, Request.READ, lambda: self._read(context))

    async def _read(self, context: CallContext) -> CallStatus:
        if not self.answering:
            raise ServiceUnreachable
        return await self._queue.status(context)

    async def go_down(self) -> None:
        self.answering = False
        for _ in range(5):
            with pytest.raises(ServiceUnreachable):
                await self._breaker.send(CTX, Request.READ, self._fail)

    async def _fail(self) -> None:
        raise ServiceUnreachable


CTX = CallContext(call_id=CALLS[0], client=Agent.ORCHESTRATOR)


def watched(test: QueueTest) -> WatchedQueue:
    queue = WatchedQueue(test)
    test.service = replace(test.service, queue=queue)
    return queue


def started(test: QueueTest) -> list[bool]:
    return [test.desk.state(call).started for call in CALLS]


async def test_queue_does_not_wait_while_the_service_answers(tmp_path: Path) -> None:
    test = QueueTest(tmp_path)
    queue = watched(test)

    await test.run()

    assert (test.timer.waits, queue.probes) == ([], [])


async def test_queue_waits_for_the_service_and_then_works_every_call(tmp_path: Path) -> None:
    test = QueueTest(tmp_path)
    queue = watched(test)
    await queue.go_down()
    queue.answering = True

    report = await test.run()

    assert (report.unfinished, test.handoffs(), test.timer.waits) == ((), sorted(CALLS), [30])


async def test_queue_finds_out_with_one_status_read_and_no_call_start(tmp_path: Path) -> None:
    test = QueueTest(tmp_path)
    queue = watched(test)
    await queue.go_down()
    seen_at_the_probe: list[list[bool]] = []
    read = queue._read

    async def look(context: CallContext) -> CallStatus:
        seen_at_the_probe.append(started(test))
        queue.answering = True
        return await read(context)

    queue._read = look  # type: ignore[method-assign]

    await test.run()

    assert (len(queue.probes), seen_at_the_probe) == (1, [[False] * len(CALLS)])


async def test_queue_starts_no_call_when_the_service_does_not_come_back(tmp_path: Path) -> None:
    test = QueueTest(tmp_path)
    await watched(test).go_down()

    await test.run()

    assert started(test) == [False] * len(CALLS)


async def test_queue_reports_calls_it_did_not_start_as_unfinished(tmp_path: Path) -> None:
    test = QueueTest(tmp_path)
    await watched(test).go_down()

    report = await test.run()

    assert report.unfinished == CALLS


async def test_queue_shares_one_waiting_budget_between_its_workers(tmp_path: Path) -> None:
    test = QueueTest(tmp_path)
    test.at_once = 4
    await watched(test).go_down()

    await test.run()

    assert test.timer.elapsed() == BUDGET


async def test_recovery_works_the_calls_an_outage_kept_from_starting(tmp_path: Path) -> None:
    test = QueueTest(tmp_path)
    await watched(test).go_down()
    await test.run()
    test.restart()
    test.service = replace(test.service, queue=test.desk_queue)

    report = await test.run(recover=True)

    assert (report.unfinished, test.handoffs()) == ((), sorted(CALLS))


async def test_recovery_does_not_wait_to_hand_off_an_interrupted_call(tmp_path: Path) -> None:
    test = QueueTest(tmp_path)
    await crash_in(test, CALLS[1], "open")
    test.at_once = 1
    queue = watched(test)
    queue._looks_left = FIRST_LOOK
    await queue.go_down()

    await test.run(recover=True)

    assert (CALLS[1] in test.handoffs(), test.desk.state(CALLS[1]).ended) == (True, True)


class CallerInAnOutage:
    """The fake caller behind the breaker. No start leaves until the outage has lasted a while."""

    def __init__(self, test: QueueTest, seconds: float) -> None:
        self._test, self._seconds = test, seconds
        self.turn = test.caller.turn

    async def start(self, context: CallContext) -> CallStart:
        return await self._test.resilience.breaker.send(
            context, Request.ORDINARY, lambda: self._start(context)
        )

    async def _start(self, context: CallContext) -> CallStart:
        if self._test.timer.elapsed() < self._seconds:
            raise ServiceUnreachable
        return await self._test.caller.start(context)


@pytest.mark.parametrize("seconds", [0.1, 5, 100])
async def test_queue_works_the_calls_that_ran_into_the_outage_first(
    tmp_path: Path, seconds: float
) -> None:
    test = QueueTest(tmp_path)
    watched(test)
    test.service = replace(test.service, caller=CallerInAnOutage(test, seconds))

    report = await test.run()

    assert (report.unfinished, test.handoffs()) == ((), sorted(CALLS))
