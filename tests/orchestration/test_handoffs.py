import pytest
from support.call_agents import FOLLOW_UP, handed_off, receipt

from deskagent.adapters.memory import MemoryUnconfirmed
from deskagent.contracts import CallId, CaseType, HandoffReason, StepResult
from deskagent.orchestration.handoff_review import HandoffReview
from deskagent.orchestration.handoffs import Handoffs
from deskagent.ports import InvalidRequest, ServiceUnreachable, WriteAnswerLost

DOWN = HandoffReason.DEPENDENCY_DOWN
KIND = CaseType.SERVICE_REQUEST


class Log:
    def __init__(self) -> None:
        self.results: list[StepResult] = []

    async def add(self, *_: object, result: StepResult) -> None:
        self.results.append(result)


class Writes:
    def __init__(self, *faults: Exception | None) -> None:
        self.faults = list(faults)
        self.sent = 0

    async def hand_off(self, *_: object, **__: object) -> object:
        self.sent += 1
        fault = self.faults.pop(0) if self.faults else None
        if fault is not None:
            raise fault
        return receipt("HO-1", "handoff")

    def not_received(self, _: object) -> bool:
        return False


def handoffs_with(writes: Writes, log: Log) -> Handoffs:
    review = HandoffReview(MemoryUnconfirmed())
    return Handoffs(CallId("CALL-APP"), writes, log, review)


async def test_handoff_confirmed_is_not_undone_by_a_refused_second_one() -> None:
    handoffs = handoffs_with(Writes(), Log())
    first = await handoffs.direct(FOLLOW_UP, DOWN, KIND)

    assert await handoffs.made(handed_off(confirmed=False), KIND) is first


@pytest.mark.parametrize(
    ("faults", "sent", "confirmed"),
    [
        ([ServiceUnreachable()], 2, True),
        ([ServiceUnreachable(), ServiceUnreachable()], 2, False),
        ([InvalidRequest()], 1, False),
    ],
)
async def test_handoff_is_sent_again_only_when_it_never_left(
    faults: list[Exception], sent: int, confirmed: bool
) -> None:
    writes = Writes(*faults)
    made = await handoffs_with(writes, Log()).direct(FOLLOW_UP, DOWN, KIND)

    assert (writes.sent, made.confirmed) == (sent, confirmed)


async def test_handoff_that_never_left_can_be_made_later() -> None:
    writes = Writes(ServiceUnreachable(), ServiceUnreachable())
    handoffs = handoffs_with(writes, Log())
    await handoffs.direct(FOLLOW_UP, DOWN, KIND)

    assert (await handoffs.direct(FOLLOW_UP, DOWN, KIND)).confirmed


async def test_handoff_that_is_uncertain_is_not_made_later() -> None:
    writes = Writes(WriteAnswerLost())
    handoffs = handoffs_with(writes, Log())
    await handoffs.direct(FOLLOW_UP, DOWN, KIND)
    await handoffs.direct(FOLLOW_UP, DOWN, KIND)

    assert writes.sent == 1


async def test_handoff_nobody_confirmed_is_logged_as_unknown() -> None:
    log = Log()
    await handoffs_with(Writes(InvalidRequest()), log).direct(FOLLOW_UP, DOWN, KIND)

    assert log.results == [StepResult.UNKNOWN]
