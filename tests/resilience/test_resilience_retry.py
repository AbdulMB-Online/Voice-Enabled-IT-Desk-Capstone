"""A read is tried again only when it never got an answer, and never past its deadline."""

import pytest
from support.resilience import CTX, Heard, read_settings
from support.timing import ManualTimer, ScriptedChance

from deskagent.contracts import ResilienceEvent
from deskagent.ports import (
    CallerNotVerified,
    CallNotActive,
    CircuitOpen,
    InvalidRequest,
    NotAuthorized,
    NotFound,
    PortError,
    ServiceUnreachable,
    UnexpectedReply,
)
from deskagent.resilience.retry import ReadRetry
from deskagent.settings import ReadSettings

NEVER_RETRIED = [
    CircuitOpen,
    NotFound,
    NotAuthorized,
    CallerNotVerified,
    CallNotActive,
    InvalidRequest,
    UnexpectedReply,
]


class Read:
    """Each attempt takes the next outcome: an error to raise, or anything else as the answer."""

    def __init__(self, timer: ManualTimer, *outcomes: object, takes: float = 0.0) -> None:
        self._timer = timer
        self._outcomes = list(outcomes)
        self._takes = takes
        self.time_left: list[float] = []

    async def __call__(self, time_left: float) -> object:
        self.time_left.append(time_left)
        self._timer.advance(self._takes)
        outcome = self._outcomes.pop(0)
        if isinstance(outcome, type) and issubclass(outcome, Exception):
            raise outcome
        return outcome

    @property
    def attempts(self) -> int:
        return len(self.time_left)


class Desk:
    def __init__(self, settings: ReadSettings | None = None, *shares: float) -> None:
        self.timer = ManualTimer()
        self.chance = ScriptedChance(*shares)
        self.heard = Heard()
        self.retry = ReadRetry(
            "service", settings or read_settings(), self.timer, self.chance, self.heard
        )

    async def outcome(self, read: Read) -> object:
        try:
            return await self.retry.run(CTX, read)
        except PortError as error:
            return type(error)


async def test_read_answered_first_time_is_sent_once() -> None:
    desk = Desk()
    read = Read(desk.timer, "record")
    await desk.outcome(read)

    assert (read.attempts, desk.timer.waits) == (1, [])


async def test_read_gives_the_answer_of_a_later_attempt() -> None:
    desk = Desk()

    assert await desk.outcome(Read(desk.timer, ServiceUnreachable, "record")) == "record"


async def test_read_is_tried_three_times_and_no_more() -> None:
    desk = Desk()
    read = Read(desk.timer, *[ServiceUnreachable] * 5)
    await desk.outcome(read)

    assert read.attempts == 3


async def test_read_that_never_gets_an_answer_ends_as_unreachable() -> None:
    desk = Desk()

    assert await desk.outcome(Read(desk.timer, *[ServiceUnreachable] * 3)) is ServiceUnreachable


async def test_read_waits_longer_before_each_further_attempt() -> None:
    desk = Desk()
    await desk.outcome(Read(desk.timer, *[ServiceUnreachable] * 3))

    assert desk.timer.waits == [pytest.approx(0.1), pytest.approx(0.2)]


async def test_read_wait_is_drawn_from_nothing_up_to_the_capped_backoff() -> None:
    desk = Desk(read_settings(base=0.1, cap=0.15), 0.5)
    await desk.outcome(Read(desk.timer, *[ServiceUnreachable] * 3))

    assert desk.chance.ranges == [(0.0, pytest.approx(0.1)), (0.0, pytest.approx(0.15))]


async def test_read_does_not_wait_after_its_last_attempt() -> None:
    desk = Desk(read_settings(attempts=1))
    await desk.outcome(Read(desk.timer, ServiceUnreachable))

    assert (desk.timer.waits, desk.chance.ranges) == ([], [])


@pytest.mark.parametrize("error", NEVER_RETRIED)
async def test_read_is_not_tried_again_after(error: type[PortError]) -> None:
    desk = Desk()
    read = Read(desk.timer, error, "record")
    result = await desk.outcome(read)

    assert (result, read.attempts, desk.timer.waits) == (error, 1, [])


async def test_read_refused_by_the_breaker_on_a_later_attempt_stops_there() -> None:
    desk = Desk()
    read = Read(desk.timer, ServiceUnreachable, CircuitOpen, "record")
    result = await desk.outcome(read)

    assert (result, read.attempts) == (CircuitOpen, 2)


async def test_read_gives_each_attempt_the_time_left_before_the_deadline() -> None:
    desk = Desk(read_settings(deadline=12))
    read = Read(desk.timer, *[ServiceUnreachable] * 3, takes=2.0)
    await desk.outcome(read)

    assert read.time_left == [12, pytest.approx(12 - 2.1), pytest.approx(12 - 4.3)]


async def test_read_does_not_start_a_wait_that_would_end_at_the_deadline() -> None:
    desk = Desk(read_settings(deadline=1))
    read = Read(desk.timer, *[ServiceUnreachable] * 3, takes=0.95)
    result = await desk.outcome(read)

    assert (result, read.attempts, desk.timer.waits) == (ServiceUnreachable, 1, [])


async def test_read_still_tries_again_when_the_wait_ends_before_the_deadline() -> None:
    desk = Desk(read_settings(deadline=1))
    read = Read(desk.timer, ServiceUnreachable, "record", takes=0.85)

    assert await desk.outcome(read) == "record"


async def test_read_is_not_tried_again_when_the_wait_ran_past_the_deadline() -> None:
    desk = Desk(read_settings(deadline=12))

    async def oversleep(_: float) -> None:
        desk.timer.advance(20)

    desk.timer.on_wait = oversleep
    read = Read(desk.timer, *[ServiceUnreachable] * 3)
    result = await desk.outcome(read)

    assert (result, read.attempts) == (ServiceUnreachable, 1)


async def test_read_reports_each_retry_with_the_attempt_it_starts() -> None:
    desk = Desk()
    await desk.outcome(Read(desk.timer, *[ServiceUnreachable] * 3))

    assert desk.heard.reports == [
        ("service", ResilienceEvent.RETRY, CTX, 2),
        ("service", ResilienceEvent.RETRY, CTX, 3),
    ]


async def test_read_answered_first_time_reports_nothing() -> None:
    desk = Desk()
    await desk.outcome(Read(desk.timer, "record"))

    assert desk.heard.reports == []
