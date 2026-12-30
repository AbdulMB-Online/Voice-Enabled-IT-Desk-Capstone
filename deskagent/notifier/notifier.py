"""Sends the emails about new incidents in the background, so no call ever waits for one.

Decisions: docs/adr/VOI-17-notifier.md.
"""

import asyncio
import logging
from collections.abc import Awaitable, Iterable
from contextlib import suppress

from deskagent.notifier.delivery import Delivery, DeliveryTools, NamesOf
from deskagent.notifier.rules import email_for
from deskagent.notifier.wording import IncidentWording
from deskagent.ports import (
    Banner,
    Chance,
    Clock,
    EmailState,
    IncidentEmail,
    MessageSender,
    OpenedIncident,
    Outbox,
    StoreUnavailable,
    Timer,
)
from deskagent.resilience.breaker import Breaker
from deskagent.resilience.deadline import DeadlinePassed, before
from deskagent.settings import NotifierSettings

_logger = logging.getLogger(__name__)


class Notifier:
    """One per run. It satisfies IncidentListener."""

    def __init__(
        self,
        *,
        settings: NotifierSettings,
        sender: MessageSender,
        names_of: NamesOf,
        wording: IncidentWording,
        breaker: Breaker,
        timer: Timer,
        chance: Chance,
        clock: Clock,
        run_id: str,
    ) -> None:
        self._tools = DeliveryTools(
            settings, sender, names_of, wording, breaker, timer, chance, clock, run_id
        )
        self._kept: tuple[Outbox, Banner] | None = None
        self._deliveries: list[Delivery] = []
        self._tasks: list[asyncio.Task[None]] = []

    @property
    def real(self) -> bool:
        """Whether messages reach anyone, or only the stand-in."""
        return self._tools.settings.real_messages

    async def start(self, outbox: Outbox, banner: Banner) -> None:
        """Where this run keeps its emails, once it has a folder."""
        self._kept = outbox, banner
        for email in await outbox.all():
            self._begin(email, outbox, banner)

    async def opened(self, incident: OpenedIncident) -> None:
        if self._kept is None:
            raise StoreUnavailable
        outbox, banner = self._kept
        settings = self._tools.settings
        if incident.reference in {email.incident.reference for email in await outbox.all()}:
            return
        email = email_for(incident, settings.fewest_affected).model_copy(update={"real": self.real})
        try:
            await outbox.add(email)
        finally:
            self._begin(email, outbox, banner)  # this process still knows of it

    def _begin(self, email: IncidentEmail, outbox: Outbox, banner: Banner) -> None:
        settled = email.state in (EmailState.SENT, EmailState.NOT_NEEDED)
        if settled or email.real is not self.real:
            return
        delivery = Delivery(email, self._tools, outbox, banner)
        self._deliveries.append(delivery)
        self._tasks.append(asyncio.create_task(delivery.run()))

    async def finish(self) -> None:
        """Gives what is left a little longer. After that the fallback speaks for it, and the
        email stays in the outbox for a recovery to send."""
        seconds = self._tools.settings.finish_seconds
        with suppress(DeadlinePassed):
            _log_bugs(await before(self._tools.timer, seconds, self._all(self._tasks)))
        _log_bugs(await self._all(delivery.fall_back() for delivery in self._deliveries))

    async def stop(self) -> None:
        """What is not settled is in the outbox, for a recovery."""
        for task in self._tasks:
            task.cancel()
        await self._all(self._tasks)
        _log_bugs(await self._all(delivery.text_settled() for delivery in self._deliveries))

    @staticmethod
    async def _all(work: Iterable[Awaitable[None]]) -> list[BaseException | None]:
        return await asyncio.gather(*work, return_exceptions=True)


def _log_bugs(results: Iterable[BaseException | None]) -> None:
    """A run keeps its result whatever goes wrong here."""
    for result in results:
        if result is not None:
            _logger.error("an incident email failed: %s", type(result).__name__)
