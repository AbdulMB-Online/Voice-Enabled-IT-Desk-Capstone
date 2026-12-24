"""What the resilience tests share: settings, a listener that remembers, and requests that fail."""

from collections.abc import Awaitable, Callable
from typing import Any

from deskagent.contracts import Agent, CallContext, CallId, RequestContext, ResilienceEvent
from deskagent.resilience.breaker import Breaker
from deskagent.resilience.resend import ResendWait
from deskagent.settings import BackoffSettings, BreakerSettings, ReadSettings
from support.timing import ManualTimer, ScriptedChance

CTX = CallContext(call_id=CallId("CALL-1"), client=Agent.TRIAGE)
OPEN_SECONDS = 30.0


def breaker_settings(**changes: Any) -> BreakerSettings:
    return BreakerSettings(
        **{
            "failures_in_a_row": 5,
            "window": 20,
            "failure_rate": 0.5,
            "open_seconds": OPEN_SECONDS,
            "wait_for_recovery_seconds": 300,
            **changes,
        }
    )


def read_settings(
    attempts: int = 3, deadline: float = 12, base: float = 0.1, cap: float = 1
) -> ReadSettings:
    return ReadSettings(
        attempts=attempts,
        deadline_seconds=deadline,
        backoff=BackoffSettings(base_seconds=base, cap_seconds=cap),
    )


class Heard:
    """A listener that keeps what it was told."""

    def __init__(self) -> None:
        self.events: list[ResilienceEvent] = []
        self.reports: list[tuple[str, ResilienceEvent, RequestContext, int | None]] = []

    async def report(
        self,
        dependency: str,
        event: ResilienceEvent,
        context: RequestContext,
        *,
        attempt: int | None = None,
    ) -> None:
        self.events.append(event)
        self.reports.append((dependency, event, context, attempt))


def answers(value: object = "answer") -> Callable[[], Awaitable[object]]:
    async def work() -> object:
        return value

    return work


def fails(error: type[Exception]) -> Callable[[], Awaitable[object]]:
    async def work() -> object:
        raise error

    return work


def make_breaker(
    timer: ManualTimer | None = None, heard: Heard | None = None, **changes: Any
) -> Breaker:
    return Breaker("service", breaker_settings(**changes), timer or ManualTimer(), heard or Heard())


def no_wait() -> ResendWait:
    """For a gateway in a test that is not about resends: the pause takes no time."""
    backoff = BackoffSettings(base_seconds=0.25, cap_seconds=2)
    return ResendWait(backoff, ManualTimer(), ScriptedChance())
