"""Everything that guards one outside system, built from its settings in one place."""

from dataclasses import dataclass
from typing import Self

from deskagent.ports import Chance, Timer
from deskagent.resilience.breaker import Breaker
from deskagent.resilience.events import ResilienceListener
from deskagent.resilience.outage import OutageWait
from deskagent.resilience.resend import ResendWait
from deskagent.resilience.retry import ReadRetry
from deskagent.settings import ServiceSettings


@dataclass(frozen=True)
class ServiceResilience:
    """Who uses what: the adapter the breaker and the read retry, the queue runner the outage
    wait, and the guard gateway the wait before a resend."""

    breaker: Breaker
    reads: ReadRetry
    outage: OutageWait
    resend: ResendWait

    @classmethod
    def build(
        cls,
        dependency: str,
        settings: ServiceSettings,
        timer: Timer,
        chance: Chance,
        listener: ResilienceListener,
    ) -> Self:
        breaker = Breaker(dependency, settings.breaker, timer, listener)
        return cls(
            breaker=breaker,
            reads=ReadRetry(dependency, settings.reads, timer, chance, listener),
            outage=OutageWait(
                breaker,
                timer,
                settings.breaker.wait_for_recovery_seconds,
                settings.resend,
                chance,
            ),
            resend=ResendWait(settings.resend, timer, chance),
        )
