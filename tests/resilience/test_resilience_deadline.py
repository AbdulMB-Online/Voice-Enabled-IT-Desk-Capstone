import asyncio

import pytest
from support.timing import ManualTimer, StoppedTimer

from deskagent.resilience.deadline import DeadlinePassed, before, within


async def test_within_gives_the_answer_of_work_that_is_in_time() -> None:
    async def work() -> str:
        return "answer"

    assert await within(1, work) == "answer"


async def test_within_raises_when_the_work_takes_too_long() -> None:
    async def work() -> None:
        await asyncio.sleep(5)

    with pytest.raises(DeadlinePassed):
        await within(0.01, work)


async def test_within_stops_the_work_it_gave_up_on() -> None:
    stopped = []

    async def work() -> None:
        try:
            await asyncio.sleep(5)
        except asyncio.CancelledError:
            stopped.append(True)
            raise

    with pytest.raises(DeadlinePassed):
        await within(0.01, work)

    assert stopped == [True]


async def test_within_passes_on_an_error_from_the_work() -> None:
    async def work() -> None:
        raise LookupError

    with pytest.raises(LookupError):
        await within(1, work)


async def test_before_gives_the_answer_of_work_that_is_in_time() -> None:
    async def work() -> str:
        return "answer"

    assert await before(StoppedTimer(), 1, work()) == "answer"


async def test_before_raises_when_the_timer_ends_first() -> None:
    with pytest.raises(DeadlinePassed):
        await before(ManualTimer(), 1, asyncio.Event().wait())


async def test_before_stops_the_work_it_gave_up_on() -> None:
    work = asyncio.ensure_future(asyncio.Event().wait())

    with pytest.raises(DeadlinePassed):
        await before(ManualTimer(), 1, work)

    assert work.cancelled()


async def test_before_passes_on_an_error_from_the_work() -> None:
    async def work() -> None:
        raise LookupError

    with pytest.raises(LookupError):
        await before(StoppedTimer(), 1, work())
