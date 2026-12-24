"""Calls not yet started wait for the service, all on one budget for one outage."""

import asyncio
from collections.abc import Awaitable, Callable

import pytest
from support.resilience import CTX, OPEN_SECONDS, answers, fails, make_breaker
from support.timing import ManualTimer, ScriptedChance

from deskagent.ports import (
    CircuitOpen,
    ServiceUnreachable,
    TurnOutcomeUnknown,
    UnexpectedReply,
)
from deskagent.resilience.breaker import Breaker, Request
from deskagent.resilience.outage import OutageWait
from deskagent.settings import BackoffSettings

BUDGET = 300.0
BACKOFF = BackoffSettings(base_seconds=0.25, cap_seconds=2)


class Service:
    """A breaker that five failed reads have opened, and a status read to probe it with."""

    def __init__(self, budget: float = BUDGET) -> None:
        self.timer = ManualTimer()
        self.breaker: Breaker = make_breaker(self.timer)
        self.wait = OutageWait(self.breaker, self.timer, budget, BACKOFF, ScriptedChance())
        self.answering = False
        self.unreadable = False
        self.probes = 0

    async def go_down(self) -> None:
        self.answering = False
        for _ in range(5):
            await self._read(fails(ServiceUnreachable))

    async def probe(self) -> object:
        return await self._read(self._status)

    async def _status(self) -> object:
        self.probes += 1
        if self.unreadable:
            raise UnexpectedReply
        if not self.answering:
            raise ServiceUnreachable
        return "status"

    async def _read(self, work: Callable[[], Awaitable[object]]) -> object:
        try:
            return await self.breaker.send(CTX, Request.READ, work)
        except ServiceUnreachable:
            return None


async def down(budget: float = BUDGET) -> Service:
    service = Service(budget)
    await service.go_down()
    return service


async def test_outage_wait_is_over_at_once_when_the_breaker_is_closed() -> None:
    service = Service()

    assert await service.wait.over(service.probe) is True


async def test_outage_wait_sends_no_probe_when_the_breaker_is_closed() -> None:
    service = Service()
    await service.wait.over(service.probe)

    assert (service.probes, service.timer.waits) == (0, [])


async def test_outage_wait_ends_when_the_probe_is_answered() -> None:
    service = await down()
    service.answering = True

    assert await service.wait.over(service.probe) is True


async def test_outage_wait_probes_only_once_the_open_period_has_passed() -> None:
    service = await down()
    service.answering = True
    await service.wait.over(service.probe)

    assert (service.timer.waits, service.probes) == ([OPEN_SECONDS], 1)


async def test_outage_wait_probes_at_once_when_the_open_period_has_already_passed() -> None:
    service = await down()
    service.timer.advance(OPEN_SECONDS)
    service.answering = True
    await service.wait.over(service.probe)

    assert (service.timer.waits, service.probes) == ([], 1)


async def test_outage_wait_probes_again_after_each_period_until_answered() -> None:
    service = await down()

    async def come_back_on_the_third_wait(_: float) -> None:
        service.answering = len(service.timer.waits) >= 3

    service.timer.on_wait = come_back_on_the_third_wait
    await service.wait.over(service.probe)

    assert (service.timer.waits, service.probes) == ([OPEN_SECONDS] * 3, 3)


async def test_outage_wait_gives_up_when_the_budget_is_spent() -> None:
    service = await down()

    assert await service.wait.over(service.probe) is False


async def test_outage_wait_never_waits_past_its_budget() -> None:
    service = await down()
    await service.wait.over(service.probe)

    assert service.timer.elapsed() == BUDGET


async def test_outage_wait_carries_on_after_a_probe_it_cannot_read() -> None:
    service = await down()
    service.unreadable = True
    await service.wait.over(service.probe)

    assert (service.probes, service.timer.elapsed()) == (10, BUDGET)


async def test_outage_wait_does_not_wait_for_a_probe_that_comes_after_the_budget() -> None:
    service = await down(budget=OPEN_SECONDS - 1)
    result = await service.wait.over(service.probe)

    assert (result, service.timer.waits, service.probes) == (False, [], 0)


async def test_outage_wait_is_one_budget_for_every_caller_waiting_together() -> None:
    service = await down()
    results = await asyncio.gather(*[service.wait.over(service.probe) for _ in range(4)])

    assert (results, service.timer.elapsed()) == ([False] * 4, BUDGET)


async def test_outage_wait_is_refused_at_once_after_the_budget_is_spent() -> None:
    service = await down()
    await service.wait.over(service.probe)
    waits = len(service.timer.waits)
    result = await service.wait.over(service.probe)

    assert (result, len(service.timer.waits)) == (False, waits)


async def test_outage_wait_lets_every_caller_through_once_one_probe_is_answered() -> None:
    service = await down()
    service.answering = True
    results = await asyncio.gather(*[service.wait.over(service.probe) for _ in range(4)])

    assert (results, service.probes) == ([True] * 4, 1)


async def test_outage_wait_gives_a_later_outage_a_budget_of_its_own() -> None:
    service = await down()
    await service.wait.over(service.probe)  # the first outage uses its whole budget
    service.timer.advance(OPEN_SECONDS)
    service.answering = True
    await service.probe()  # a call's own read finds the service back
    await service.go_down()
    service.answering = True

    assert await service.wait.over(service.probe) is True


async def test_outage_wait_leaves_a_probe_that_is_already_out_to_decide() -> None:
    service = await down()
    service.timer.advance(OPEN_SECONDS)
    let_go, started = asyncio.Event(), asyncio.Event()

    async def a_calls_own_read() -> object:
        started.set()
        await let_go.wait()
        return "record"

    read = asyncio.create_task(service.breaker.send(CTX, Request.READ, a_calls_own_read))
    await started.wait()
    waiting = asyncio.create_task(service.wait.over(service.probe))
    await asyncio.sleep(0)
    let_go.set()
    await read

    assert (await waiting, service.probes) == (True, 0)


async def test_outage_wait_answer_to_a_plain_request_is_not_needed() -> None:
    """A waiting caller is let through by the breaker closing, whoever's read closed it."""
    service = await down()
    service.timer.advance(OPEN_SECONDS)
    await service.breaker.send(CTX, Request.READ, answers())

    assert await service.wait.over(service.probe) is True


# Starting a call: tried again only while it never left


class Start:
    """A call start through the breaker. Each send takes the next error, then it is answered."""

    def __init__(self, service: Service, *errors: type[Exception]) -> None:
        self._service = service
        self._errors = list(errors)
        self.sent = 0

    async def __call__(self) -> object:
        return await self._service.breaker.send(CTX, Request.ORDINARY, self._send)

    async def _send(self) -> object:
        self.sent += 1
        if self._errors:
            raise self._errors.pop(0)
        return "opening"


async def test_start_that_is_answered_is_sent_once_without_a_wait() -> None:
    service = Service()
    start = Start(service)
    opening = await service.wait.until_sent(start, service.probe)

    assert (opening, start.sent, service.timer.waits) == ("opening", 1, [])


async def test_start_that_never_left_is_sent_again_after_a_growing_pause() -> None:
    service = Service()
    start = Start(service, *[ServiceUnreachable] * 3)
    opening = await service.wait.until_sent(start, service.probe)

    assert (opening, service.timer.waits) == ("opening", [0.25, 0.5, 1.0])


async def test_start_waits_out_the_outage_it_ran_into() -> None:
    service = Service()
    service.answering = True
    start = Start(service, *[ServiceUnreachable] * 5)
    opening = await service.wait.until_sent(start, service.probe)

    assert (opening, start.sent, service.timer.waits[-1]) == ("opening", 6, OPEN_SECONDS)


async def test_start_the_breaker_refused_waits_only_for_the_service() -> None:
    service = await down()
    service.answering = True
    start = Start(service)
    opening = await service.wait.until_sent(start, service.probe)

    assert (opening, start.sent, service.timer.waits) == ("opening", 1, [OPEN_SECONDS])


async def test_start_gives_up_when_the_budget_of_the_outage_is_spent() -> None:
    service = await down()
    start = Start(service)
    with pytest.raises(CircuitOpen):
        await service.wait.until_sent(start, service.probe)

    assert (start.sent, service.timer.elapsed()) == (0, BUDGET)


async def test_start_that_never_leaves_gives_up_even_if_the_breaker_stays_closed() -> None:
    """Another request answered in between keeps the breaker closed, so it cannot end the wait."""
    service = Service()

    async def start() -> None:
        raise ServiceUnreachable  # not through the breaker, which therefore never opens

    with pytest.raises(ServiceUnreachable):
        await service.wait.until_sent(start, service.probe)

    assert BUDGET <= service.timer.elapsed() <= BUDGET + BACKOFF.cap_seconds


async def test_start_whose_answer_was_lost_is_never_sent_again() -> None:
    service = Service()
    start = Start(service, TurnOutcomeUnknown)
    with pytest.raises(TurnOutcomeUnknown):
        await service.wait.until_sent(start, service.probe)

    assert (start.sent, service.timer.waits) == (1, [])
