"""Every call is worked once, and one that goes wrong costs only itself."""

import asyncio
from dataclasses import replace
from pathlib import Path

import pytest
from support.call_agents import ScriptedTriage, compromise, reset
from support.faults import Faulty
from support.queue import CALLS, QueueTest
from support.stores import INFO

from deskagent.adapters.files import create_run
from deskagent.contracts import CallCheckpoint, CallId, CaseType, Outcome
from deskagent.orchestration.queue_runner import QueueAlreadyWorked
from deskagent.orchestration.team import CallAgents, CallSetup
from deskagent.ports import ServiceUnreachable, TurnOutcomeUnknown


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


async def test_queue_a_call_that_never_started_is_reported_as_unfinished(tmp_path: Path) -> None:
    test = QueueTest(tmp_path)
    test.at_once = 1
    test.service = type(test.service)(
        **{**vars(test.service), "caller": Faulty(test.caller, start=[ServiceUnreachable()])}
    )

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

        async def hand_off(self, *args: object) -> None:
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
