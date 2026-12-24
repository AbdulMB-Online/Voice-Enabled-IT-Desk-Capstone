"""The breaker counts only transport failures, and only a read that is answered closes it."""

import asyncio
from collections.abc import Awaitable, Callable

import pytest
from support.resilience import CTX, OPEN_SECONDS, Heard, answers, fails, make_breaker
from support.timing import ManualTimer

from deskagent.contracts import Agent, RequestContext, ResilienceEvent
from deskagent.ports import (
    ActionNotPermitted,
    AttemptLimitReached,
    CallerNotVerified,
    CallNotActive,
    CircuitOpen,
    IdentityUnavailable,
    InvalidRequest,
    NotAuthorized,
    NotFound,
    PortError,
    ServiceUnreachable,
    StoreUnavailable,
    TurnOutcomeUnknown,
    UnexpectedReply,
    VerificationOutcomeUnknown,
    WriteAnswerLost,
    WriteOutcomeUnknown,
)
from deskagent.resilience.breaker import Breaker, Request

TRANSPORT_FAILURES = [
    ServiceUnreachable,
    WriteAnswerLost,
    VerificationOutcomeUnknown,
    TurnOutcomeUnknown,
]
# What the service scripts for a call: 403, 429, 503 and 504, and its other documented refusals.
SCRIPTED_REFUSALS = [
    NotAuthorized,
    CallerNotVerified,
    ActionNotPermitted,
    AttemptLimitReached,
    IdentityUnavailable,
    WriteOutcomeUnknown,
    NotFound,
    CallNotActive,
    InvalidRequest,
]
Work = Callable[[], Awaitable[object]]


async def outcome(breaker: Breaker, work: Work, request: Request = Request.READ) -> object:
    """The answer, or the kind of error."""
    try:
        return await breaker.send(CTX, request, work)
    except PortError as error:
        return type(error)


async def send_all(breaker: Breaker, pattern: str, request: Request = Request.ORDINARY) -> None:
    """F is a transport failure, A an answer, U a reply we cannot read."""
    work = {"F": fails(ServiceUnreachable), "A": answers(), "U": fails(UnexpectedReply)}
    for letter in pattern:
        await outcome(breaker, work[letter], request)


async def opened(timer: ManualTimer | None = None, heard: Heard | None = None) -> Breaker:
    breaker = make_breaker(timer, heard)
    await send_all(breaker, "FFFFF")
    return breaker


class Slow:
    """A request that stays out until the test lets it end."""

    def __init__(self, error: type[Exception] | None = None) -> None:
        self._error = error
        self._let_go = asyncio.Event()
        self.started = asyncio.Event()

    async def __call__(self) -> object:
        self.started.set()
        await self._let_go.wait()
        if self._error is not None:
            raise self._error
        return "answer"

    def finish(self) -> None:
        self._let_go.set()


async def test_closed_breaker_gives_the_answer() -> None:
    assert await outcome(make_breaker(), answers("record")) == "record"


@pytest.mark.parametrize("error", [*SCRIPTED_REFUSALS, *TRANSPORT_FAILURES, UnexpectedReply])
async def test_closed_breaker_passes_on_the_error(error: type[PortError]) -> None:
    assert await outcome(make_breaker(), fails(error)) is error


async def test_new_breaker_is_closed() -> None:
    assert make_breaker().is_open is False


@pytest.mark.parametrize("error", TRANSPORT_FAILURES)
async def test_five_transport_failures_in_a_row_open_the_breaker(error: type[PortError]) -> None:
    breaker = make_breaker()
    for _ in range(5):
        await outcome(breaker, fails(error))

    assert breaker.is_open is True


async def test_four_transport_failures_in_a_row_leave_the_breaker_closed() -> None:
    breaker = make_breaker()
    await send_all(breaker, "FFFF")

    assert breaker.is_open is False


@pytest.mark.parametrize("error", SCRIPTED_REFUSALS)
async def test_scripted_refusal_never_opens_the_breaker(error: type[PortError]) -> None:
    breaker = make_breaker()
    for _ in range(100):
        await outcome(breaker, fails(error))

    assert breaker.is_open is False


@pytest.mark.parametrize("error", SCRIPTED_REFUSALS)
async def test_scripted_refusal_is_an_answer_that_ends_a_run_of_failures(
    error: type[PortError],
) -> None:
    breaker = make_breaker()
    await send_all(breaker, "FFFF")
    await outcome(breaker, fails(error))
    await send_all(breaker, "FFFF")

    assert breaker.is_open is False


async def test_reply_we_cannot_read_never_opens_the_breaker() -> None:
    breaker = make_breaker()
    await send_all(breaker, "U" * 100)

    assert breaker.is_open is False


async def test_reply_we_cannot_read_does_not_end_a_run_of_failures() -> None:
    breaker = make_breaker()
    await send_all(breaker, "FFFFUF")

    assert breaker.is_open is True


async def test_half_of_a_full_window_failing_opens_the_breaker() -> None:
    breaker = make_breaker()
    await send_all(breaker, "AF" * 10)

    assert breaker.is_open is True


async def test_failure_rate_is_not_judged_before_the_window_is_full() -> None:
    breaker = make_breaker()
    await send_all(breaker, "FFFFA" * 3 + "FFFF")  # 19 requests, 16 failed, never 5 in a row

    assert breaker.is_open is False


async def test_failure_rate_is_judged_once_a_failure_fills_the_window() -> None:
    breaker = make_breaker()
    await send_all(breaker, "A" + "FFFFA" * 3 + "FFFF")  # the 20th request is a failure

    assert breaker.is_open is True


async def test_answer_never_opens_the_breaker_even_when_it_fills_the_window() -> None:
    breaker = make_breaker()
    await send_all(breaker, "FFFFA" * 4)  # the 20th request is an answer

    assert breaker.is_open is False


async def test_failure_rate_looks_only_at_the_last_window() -> None:
    breaker = make_breaker()
    await send_all(breaker, "AF" * 4 + "A" * 20 + "AF" * 4)

    assert breaker.is_open is False


async def test_reply_we_cannot_read_takes_no_place_in_the_window() -> None:
    breaker = make_breaker()
    await send_all(breaker, "FFFFA" * 3 + "FFFF" + "U")  # still 19 counted

    assert breaker.is_open is False


@pytest.mark.parametrize("request_", [Request.READ, Request.ORDINARY])
async def test_open_breaker_refuses_a_request(request_: Request) -> None:
    breaker = await opened()

    assert await outcome(breaker, answers(), request_) is CircuitOpen


async def test_open_breaker_sends_nothing_it_refuses() -> None:
    breaker = await opened()
    sent = []

    async def work() -> None:
        sent.append(True)

    await outcome(breaker, work)

    assert sent == []


async def test_open_breaker_still_sends_a_fallback() -> None:
    breaker = await opened()

    assert await outcome(breaker, answers("receipt"), Request.FALLBACK) == "receipt"


async def test_open_breaker_passes_on_the_error_of_a_fallback() -> None:
    breaker = await opened()

    assert await outcome(breaker, fails(WriteAnswerLost), Request.FALLBACK) is WriteAnswerLost


async def test_fallback_that_is_answered_does_not_close_an_open_breaker() -> None:
    breaker = await opened()
    await send_all(breaker, "A", Request.FALLBACK)

    assert breaker.is_open is True


async def test_fallback_that_fails_does_not_make_the_open_period_longer() -> None:
    timer = ManualTimer()
    breaker = await opened(timer)
    timer.advance(10)
    await send_all(breaker, "F", Request.FALLBACK)

    assert breaker.seconds_until_probe() == OPEN_SECONDS - 10


async def test_refused_request_does_not_make_the_open_period_longer() -> None:
    timer = ManualTimer()
    breaker = await opened(timer)
    timer.advance(10)
    await send_all(breaker, "AAAAA")

    assert breaker.seconds_until_probe() == OPEN_SECONDS - 10


async def test_fallback_counts_like_any_request_while_the_breaker_is_closed() -> None:
    breaker = make_breaker()
    await send_all(breaker, "FFFFF", Request.FALLBACK)

    assert breaker.is_open is True


async def test_read_just_before_the_open_period_ends_is_refused() -> None:
    timer = ManualTimer()
    breaker = await opened(timer)
    timer.advance(OPEN_SECONDS - 0.001)

    assert await outcome(breaker, answers()) is CircuitOpen


async def test_read_after_the_open_period_is_sent_as_the_probe() -> None:
    timer = ManualTimer()
    breaker = await opened(timer)
    timer.advance(OPEN_SECONDS)

    assert await outcome(breaker, answers("record")) == "record"


async def test_anything_but_a_read_is_refused_after_the_open_period() -> None:
    timer = ManualTimer()
    breaker = await opened(timer)
    timer.advance(OPEN_SECONDS)

    assert await outcome(breaker, answers(), Request.ORDINARY) is CircuitOpen


@pytest.mark.parametrize("work", [answers(), fails(NotFound), fails(NotAuthorized)])
async def test_probe_that_is_answered_closes_the_breaker(work: Work) -> None:
    timer = ManualTimer()
    breaker = await opened(timer)
    timer.advance(OPEN_SECONDS)
    await outcome(breaker, work)

    assert breaker.is_open is False


@pytest.mark.parametrize("error", [ServiceUnreachable, UnexpectedReply])
async def test_probe_that_fails_or_cannot_be_read_leaves_the_breaker_open(
    error: type[PortError],
) -> None:
    timer = ManualTimer()
    breaker = await opened(timer)
    timer.advance(OPEN_SECONDS)
    await outcome(breaker, fails(error))

    assert await outcome(breaker, answers()) is CircuitOpen


@pytest.mark.parametrize("error", [ServiceUnreachable, UnexpectedReply])
async def test_probe_that_did_not_close_the_breaker_starts_another_full_period(
    error: type[PortError],
) -> None:
    timer = ManualTimer()
    breaker = await opened(timer)
    timer.advance(OPEN_SECONDS + 7)
    await outcome(breaker, fails(error))

    assert breaker.seconds_until_probe() == OPEN_SECONDS


async def test_closed_breaker_starts_counting_afresh() -> None:
    timer = ManualTimer()
    breaker = await opened(timer)
    timer.advance(OPEN_SECONDS)
    await send_all(breaker, "A", Request.READ)
    await send_all(breaker, "FFFF")

    assert breaker.is_open is False


async def test_closed_breaker_can_open_again() -> None:
    timer = ManualTimer()
    breaker = await opened(timer)
    timer.advance(OPEN_SECONDS)
    await send_all(breaker, "A", Request.READ)
    await send_all(breaker, "FFFFF")

    assert breaker.is_open is True


async def test_second_read_is_refused_while_the_probe_is_out() -> None:
    timer = ManualTimer()
    breaker = await opened(timer)
    timer.advance(OPEN_SECONDS)
    probe = Slow()
    task = asyncio.create_task(outcome(breaker, probe))
    await probe.started.wait()

    refused = await outcome(breaker, answers())
    probe.finish()
    await task

    assert refused is CircuitOpen


async def test_probe_that_is_cancelled_leaves_the_breaker_open_for_another_period() -> None:
    timer = ManualTimer()
    breaker = await opened(timer)
    timer.advance(OPEN_SECONDS)
    probe = Slow()
    task = asyncio.create_task(outcome(breaker, probe))
    await probe.started.wait()

    task.cancel()
    await asyncio.gather(task, return_exceptions=True)

    assert (breaker.is_open, breaker.seconds_until_probe()) == (True, OPEN_SECONDS)


class StopsAtTheProbe(Heard):
    """Recording the probe never ends by itself, or fails, as a trace store could."""

    def __init__(self, error: Exception | None = None) -> None:
        super().__init__()
        self._error = error
        self.reached = asyncio.Event()

    async def report(
        self,
        dependency: str,
        event: ResilienceEvent,
        context: RequestContext,
        *,
        attempt: int | None = None,
    ) -> None:
        await super().report(dependency, event, context, attempt=attempt)
        if event is ResilienceEvent.PROBING:
            self.reached.set()
            if self._error is not None:
                raise self._error
            await asyncio.Event().wait()


async def probe_cancelled_while_it_is_recorded() -> tuple[Breaker, StopsAtTheProbe]:
    timer, heard = ManualTimer(), StopsAtTheProbe()
    breaker = await opened(timer, heard)
    timer.advance(OPEN_SECONDS)
    task = asyncio.create_task(outcome(breaker, answers()))
    await heard.reached.wait()
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    return breaker, heard


async def test_probe_cancelled_while_it_is_recorded_leaves_the_breaker_open_for_a_period() -> None:
    breaker, _ = await probe_cancelled_while_it_is_recorded()

    assert (breaker.is_open, breaker.seconds_until_probe()) == (True, OPEN_SECONDS)


async def test_probe_cancelled_while_it_is_recorded_holds_nobody_up() -> None:
    breaker, _ = await probe_cancelled_while_it_is_recorded()

    assert await asyncio.wait_for(breaker.probe_settled(), timeout=1) is None


async def test_probe_cancelled_while_it_is_recorded_is_reported_as_open_again() -> None:
    _, heard = await probe_cancelled_while_it_is_recorded()

    assert heard.events[1:] == [ResilienceEvent.PROBING, ResilienceEvent.OPENED]


async def test_probe_that_could_not_be_recorded_does_not_close_the_breaker() -> None:
    """The error is not the service's, so it says nothing about the service."""
    timer = ManualTimer()
    breaker = await opened(timer, StopsAtTheProbe(StoreUnavailable()))
    timer.advance(OPEN_SECONDS)
    await outcome(breaker, answers())

    assert (breaker.is_open, breaker.seconds_until_probe()) == (True, OPEN_SECONDS)


async def after_a_late(error: type[Exception] | None, then: str, request: Request) -> Breaker:
    """A request sent before the breaker closed again ends only after `then` has been sent.

    A fallback leaves while the breaker is open, and an ordinary request before it opened.
    """
    timer = ManualTimer()
    breaker = make_breaker(timer)
    late = Slow(error)
    if request is Request.FALLBACK:
        await send_all(breaker, "FFFFF")
    task = asyncio.create_task(outcome(breaker, late, request))
    await late.started.wait()
    if request is not Request.FALLBACK:
        await send_all(breaker, "FFFFF")
    timer.advance(OPEN_SECONDS)
    await send_all(breaker, "A", Request.READ)
    await send_all(breaker, then)

    late.finish()
    await task
    return breaker


@pytest.mark.parametrize("request_", [Request.FALLBACK, Request.ORDINARY])
async def test_failure_of_a_request_from_before_the_recovery_is_not_counted(
    request_: Request,
) -> None:
    breaker = await after_a_late(ServiceUnreachable, "FFFF", request_)

    assert breaker.is_open is False


@pytest.mark.parametrize("request_", [Request.FALLBACK, Request.ORDINARY])
async def test_answer_to_a_request_from_before_the_recovery_does_not_end_a_run_of_failures(
    request_: Request,
) -> None:
    breaker = await after_a_late(None, "FFFF", request_)
    await send_all(breaker, "F")

    assert breaker.is_open is True


async def test_request_that_fails_after_the_breaker_opened_changes_nothing() -> None:
    timer = ManualTimer()
    breaker = make_breaker(timer)
    late = Slow(ServiceUnreachable)
    task = asyncio.create_task(outcome(breaker, late, Request.ORDINARY))
    await late.started.wait()
    await send_all(breaker, "FFFFF")
    timer.advance(10)

    late.finish()
    await task

    assert breaker.seconds_until_probe() == OPEN_SECONDS - 10


async def test_request_answered_after_the_breaker_opened_does_not_close_it() -> None:
    breaker = make_breaker()
    late = Slow()
    task = asyncio.create_task(outcome(breaker, late, Request.ORDINARY))
    await late.started.wait()
    await send_all(breaker, "FFFFF")

    late.finish()
    await task

    assert breaker.is_open is True


async def test_closed_breaker_has_no_wait_until_a_probe() -> None:
    assert make_breaker().seconds_until_probe() == 0


async def test_open_breaker_says_how_long_until_a_probe() -> None:
    timer = ManualTimer()
    breaker = await opened(timer)
    timer.advance(12)

    assert breaker.seconds_until_probe() == OPEN_SECONDS - 12


async def test_open_breaker_has_no_wait_once_a_probe_is_due() -> None:
    timer = ManualTimer()
    breaker = await opened(timer)
    timer.advance(OPEN_SECONDS + 50)

    assert breaker.seconds_until_probe() == 0


async def test_closed_breaker_has_no_outage() -> None:
    assert make_breaker().outage_began is None


async def test_outage_began_when_the_breaker_opened() -> None:
    timer = ManualTimer()
    timer.advance(100)
    breaker = await opened(timer)
    timer.advance(40)

    assert breaker.outage_began == 100


async def test_outage_did_not_begin_again_when_a_probe_failed() -> None:
    timer = ManualTimer()
    timer.advance(100)
    breaker = await opened(timer)
    timer.advance(OPEN_SECONDS)
    await send_all(breaker, "F", Request.READ)

    assert breaker.outage_began == 100


async def test_outage_is_over_once_the_breaker_closes() -> None:
    timer = ManualTimer()
    breaker = await opened(timer)
    timer.advance(OPEN_SECONDS)
    await send_all(breaker, "A", Request.READ)

    assert breaker.outage_began is None


async def test_probe_settled_returns_at_once_when_no_probe_is_out() -> None:
    breaker = await opened()

    assert await asyncio.wait_for(breaker.probe_settled(), timeout=1) is None


async def test_probe_settled_waits_for_the_probe_that_is_out() -> None:
    timer = ManualTimer()
    breaker = await opened(timer)
    timer.advance(OPEN_SECONDS)
    probe = Slow()
    task = asyncio.create_task(outcome(breaker, probe))
    await probe.started.wait()
    waiting = asyncio.create_task(breaker.probe_settled())
    await asyncio.sleep(0)
    still_waiting = not waiting.done()

    probe.finish()
    await asyncio.gather(task, waiting)

    assert (still_waiting, breaker.is_open) == (True, False)


async def test_breaker_reports_when_it_opens() -> None:
    heard = Heard()
    await opened(heard=heard)

    assert heard.reports == [("service", ResilienceEvent.OPENED, CTX, None)]


async def test_breaker_reports_a_request_it_refuses() -> None:
    heard = Heard()
    breaker = await opened(heard=heard)
    await send_all(breaker, "A")

    assert heard.events == [ResilienceEvent.OPENED, ResilienceEvent.REFUSED]


async def test_breaker_reports_a_probe_and_closing() -> None:
    timer, heard = ManualTimer(), Heard()
    breaker = await opened(timer, heard)
    timer.advance(OPEN_SECONDS)
    await send_all(breaker, "A", Request.READ)

    assert heard.events[1:] == [ResilienceEvent.PROBING, ResilienceEvent.CLOSED]


async def test_breaker_reports_a_probe_that_left_it_open() -> None:
    timer, heard = ManualTimer(), Heard()
    breaker = await opened(timer, heard)
    timer.advance(OPEN_SECONDS)
    await send_all(breaker, "F", Request.READ)

    assert heard.events[1:] == [ResilienceEvent.PROBING, ResilienceEvent.OPENED]


async def test_breaker_reports_nothing_while_requests_are_answered() -> None:
    heard = Heard()
    await send_all(make_breaker(heard=heard), "AFAUFA")

    assert heard.events == []


async def test_breaker_reports_who_asked_for_the_request_that_changed_it() -> None:
    heard = Heard()
    breaker = make_breaker(heard=heard)
    await send_all(breaker, "FFFF")
    asker = RequestContext(client=Agent.ORCHESTRATOR)
    with pytest.raises(ServiceUnreachable):
        await breaker.send(asker, Request.READ, fails(ServiceUnreachable))

    assert heard.reports == [("service", ResilienceEvent.OPENED, asker, None)]
