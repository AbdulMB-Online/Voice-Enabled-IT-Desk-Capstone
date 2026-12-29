"""A handoff nobody confirmed is listed for a person, with why the caller needed one (VOI-11)."""

from dataclasses import replace
from pathlib import Path

import pytest
from support.call_agents import compromise, handoff, the_facts
from support.calls import CallTest
from support.faults import Faulty
from support.queue import CALLS, QueueTest

from deskagent.contracts import CallId, CaseType, HandoffReason, JournalState, QueueId, WriteKind
from deskagent.ports import (
    Delivery,
    InvalidRequest,
    ServiceUnreachable,
    StoreUnavailable,
    UnconfirmedHandoff,
    WriteAnswerLost,
)

FOLLOW_UP = QueueId("Q-APP-FOLLOWUP")
CALL = CallId("CALL-APP")
REFUSED = handoff(HandoffReason.NOT_AUTHORIZED)


def listed(
    reason: HandoffReason = HandoffReason.NOT_AUTHORIZED,
    delivery: Delivery = Delivery.MAY_HAVE_ARRIVED,
    queue: QueueId = FOLLOW_UP,
    case_type: CaseType = CaseType.STATUS_FOLLOWUP,
    call_id: CallId = CALL,
) -> UnconfirmedHandoff:
    return UnconfirmedHandoff(
        call_id=call_id, queue=queue, reason=reason, case_type=case_type, delivery=delivery
    )


def losing(*faults: Exception, **script: object) -> CallTest:
    test = CallTest(**{"decisions": [REFUSED], **script})
    test.service = replace(
        test.service, handoffs=Faulty(test.service.handoffs, hand_off=list(faults))
    )
    return test


async def test_unconfirmed_a_confirmed_handoff_is_not_listed() -> None:
    test = losing()

    await test.work()

    assert await test.unconfirmed.all() == ()


@pytest.mark.parametrize(
    ("faults", "delivery"),
    [
        ([WriteAnswerLost()], Delivery.MAY_HAVE_ARRIVED),
        ([ServiceUnreachable(), ServiceUnreachable()], Delivery.NOT_RECEIVED),
        ([InvalidRequest()], Delivery.NOT_RECEIVED),
    ],
    ids=["answer lost", "never left", "refused by the service"],
)
async def test_unconfirmed_handoff_is_listed_with_its_reason_and_delivery(
    faults: list[Exception], delivery: Delivery
) -> None:
    test = losing(*faults)

    await test.work()

    assert await test.unconfirmed.all() == (listed(delivery=delivery),)


async def test_unconfirmed_escalation_is_listed_for_security() -> None:
    test = losing(WriteAnswerLost(), decisions=[compromise()])

    await test.work()

    expected = listed(
        HandoffReason.SUSPECTED_COMPROMISE, queue=QueueId("Q-SECOPS"), case_type=CaseType.SECURITY
    )
    assert await test.unconfirmed.all() == (expected,)


async def test_unconfirmed_handoff_sent_when_an_agent_failed_is_listed() -> None:
    test = losing(WriteAnswerLost(), decisions=[ServiceUnreachable()])

    await test.work()

    expected = listed(HandoffReason.DEPENDENCY_DOWN, case_type=CaseType.SERVICE_REQUEST)
    assert await test.unconfirmed.all() == (expected,)


async def test_unconfirmed_is_cleared_when_a_later_need_gets_through() -> None:
    test = losing(ServiceUnreachable(), ServiceUnreachable(), facts=the_facts({}, {}))

    await test.work()

    assert await test.unconfirmed.all() == ()


async def test_unconfirmed_caller_who_hung_up_is_listed_as_not_received() -> None:
    test = CallTest()
    test.caller.hangs_up_after = 0

    await test.work()

    (found,) = await test.unconfirmed.all()
    assert (found.reason, found.delivery) == (HandoffReason.NO_RESPONSE, Delivery.NOT_RECEIVED)


async def test_unconfirmed_list_that_cannot_be_kept_does_not_change_the_call() -> None:
    test = losing(WriteAnswerLost())
    test.unconfirmed = Faulty(test.unconfirmed, add=[StoreUnavailable()])

    assert (await test.work()).next_owner == ""


def journal_fails_after(test: CallTest, handoffs: int) -> None:
    """It takes this many handoffs, and then neither notes a new one nor how it ended."""
    kept: list[Exception | None] = [None] * handoffs
    journal = Faulty(
        test.world.stores.journal,
        begin=[*kept, StoreUnavailable()],
        settle=[*kept, StoreUnavailable()],
    )
    test.world.stores = replace(test.world.stores, journal=journal)


@pytest.mark.parametrize(
    ("needs", "never_left"), [(1, 1), (2, 2)], ids=["the same need", "a later need"]
)
async def test_unconfirmed_one_that_never_left_says_nothing_about_the_next_try(
    needs: int, never_left: int
) -> None:
    """The journal still holds the try that never left, because it failed for the one after."""
    unreachable = [ServiceUnreachable() for _ in range(never_left)]
    test = losing(*unreachable, WriteAnswerLost(), facts=the_facts(*[{}] * needs))
    journal_fails_after(test, never_left)

    await test.work()

    assert await test.unconfirmed.all() == (listed(),)


async def test_unconfirmed_refusal_is_known_without_the_journal() -> None:
    test = losing(InvalidRequest())
    journal_fails_after(test, 0)

    await test.work()

    assert await test.unconfirmed.all() == (listed(delivery=Delivery.NOT_RECEIVED),)


# After a crash


class Crash(BaseException):
    pass


async def crash_after_sending(test: QueueTest) -> None:
    """The service has recorded the first call's handoff, and we die before hearing so."""
    whole = test.service

    class Dying:
        async def hand_off(self, *args: object, **kwargs: object) -> None:
            await whole.handoffs.hand_off(*args)
            raise Crash

    test.service = replace(whole, handoffs=Dying())
    test.at_once = 1
    with pytest.raises((Crash, BaseExceptionGroup)):
        await test.run()
    test.service = whole


async def of_the_first_call(test: QueueTest) -> tuple[UnconfirmedHandoff, ...]:
    """The crash can catch the calls after it too."""
    return tuple(h for h in await test.run_folder.unconfirmed.all() if h.call_id == CALLS[0])


async def test_recovery_a_handoff_cut_short_is_listed_with_the_recovery_s_reason(
    tmp_path: Path,
) -> None:
    test = QueueTest(tmp_path)
    await crash_after_sending(test)

    await test.run(recover=True)

    expected = listed(
        HandoffReason.DEPENDENCY_DOWN, case_type=CaseType.SERVICE_REQUEST, call_id=CALLS[0]
    )
    assert await of_the_first_call(test) == (expected,)


async def test_recovery_keeps_the_reason_listed_before_the_crash(tmp_path: Path) -> None:
    test = QueueTest(tmp_path)
    await crash_after_sending(test)
    before = listed(call_id=CALLS[0])
    await test.run_folder.unconfirmed.add(before)

    await test.run(recover=True)

    assert await of_the_first_call(test) == (before,)


async def test_recovery_clears_a_handoff_the_journal_shows_was_confirmed(tmp_path: Path) -> None:
    test = QueueTest(tmp_path)
    await crash_after_sending(test)
    journal = test.run_folder.journal
    (entry,) = await journal.entries(CALLS[0])
    await journal.settle(CALLS[0], entry.key, JournalState.COMMITTED, "HO-1")
    await test.run_folder.unconfirmed.add(listed(call_id=CALLS[0]))

    await test.run(recover=True)

    assert await of_the_first_call(test) == ()


async def test_recovery_still_lists_an_escalation_when_the_follow_up_gets_through(
    tmp_path: Path,
) -> None:
    """The journal shows an escalation nobody confirmed, so security may not know."""
    test = QueueTest(tmp_path)
    await crash_before_any_handoff(test)
    await test.run_folder.journal.begin(CALLS[0], "key", WriteKind.HANDOFF, "Q-SECOPS")

    await test.run(recover=True)

    expected = listed(
        HandoffReason.DEPENDENCY_DOWN,
        queue=QueueId("Q-SECOPS"),
        case_type=CaseType.SECURITY,
        call_id=CALLS[0],
    )
    assert await test.run_folder.unconfirmed.all() == (expected,)


async def test_recovery_does_not_trust_the_journal_that_a_handoff_never_arrived(
    tmp_path: Path,
) -> None:
    """The journal may have failed for a later try, made just before the crash."""
    test = QueueTest(tmp_path)
    await crash_before_any_handoff(test)
    journal = test.run_folder.journal
    await journal.begin(CALLS[0], "key", WriteKind.HANDOFF, "Q-SECOPS")
    await journal.settle(CALLS[0], "key", JournalState.NOT_RECORDED)

    await test.run(recover=True)

    (found,) = await test.run_folder.unconfirmed.all()
    assert (found.queue, found.delivery) == ("Q-SECOPS", Delivery.MAY_HAVE_ARRIVED)


async def test_recovery_a_call_that_ended_with_no_handoff_is_listed(tmp_path: Path) -> None:
    test = QueueTest(tmp_path)
    await crash_before_any_handoff(test)
    test.desk.end_call(CALLS[0])

    await test.run(recover=True)

    expected = listed(
        HandoffReason.DEPENDENCY_DOWN,
        Delivery.NOT_RECEIVED,
        case_type=CaseType.SERVICE_REQUEST,
        call_id=CALLS[0],
    )
    assert await test.run_folder.unconfirmed.all() == (expected,)


async def crash_before_any_handoff(test: QueueTest) -> None:
    def dies(_: object) -> None:
        raise Crash

    make, test.make, test.at_once = test.make, dies, 1
    with pytest.raises((Crash, BaseExceptionGroup)):
        await test.run()
    test.make = make
