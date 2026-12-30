"""One incident's email, from waiting to settled."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from deskagent.contracts import Agent, RequestContext
from deskagent.notifier.wording import IncidentNames, IncidentWording
from deskagent.ports import (
    Banner,
    Chance,
    Clock,
    EmailState,
    IncidentEmail,
    IncidentMessage,
    MessageRefused,
    MessageSender,
    OpenedIncident,
    Outbox,
    PortError,
    SenderBusy,
    ServiceUnreachable,
    StoreUnavailable,
    Timer,
    TransportFailure,
    UnexpectedReply,
)
from deskagent.resilience.backoff import full_jitter
from deskagent.resilience.breaker import Breaker, Request
from deskagent.settings import NotifierSettings

_RUN_DIGITS = 8
# Outside any call, so that an email sent after a call does not count as part of it.
_CONTEXT = RequestContext(client=Agent.ORCHESTRATOR)
_logger = logging.getLogger(__name__)

NamesOf = Callable[[OpenedIncident], Awaitable[IncidentNames]]


@dataclass(frozen=True)
class DeliveryTools:
    """What every delivery of a run shares."""

    settings: NotifierSettings
    sender: MessageSender
    names_of: NamesOf
    wording: IncidentWording
    breaker: Breaker
    timer: Timer
    chance: Chance
    clock: Clock
    run_id: str


class _CannotTell(Exception):
    """An email may have left, and the vendor will never say whether it did."""


class Delivery:
    def __init__(
        self, email: IncidentEmail, tools: DeliveryTools, outbox: Outbox, banner: Banner
    ) -> None:
        self._email = email
        self._tools = tools
        self._outbox = outbox
        self._banner = banner
        self._worded: IncidentMessage | None = None
        self._texting: asyncio.Task[None] | None = None

    async def run(self) -> None:
        if self._email.state in (EmailState.REFUSED, EmailState.UNSURE):
            await self.fall_back()  # a crash may have come before it
            return
        if self._email.state is EmailState.SENDING:  # left just before a crash, for all we know
            await self._tools.timer.sleep(self._tools.settings.look_after_seconds)
        failures = 0
        while not await self._tried():
            failures += 1
            enough = failures >= self._tools.settings.tries_before_fallback
            if enough or self._tools.breaker.is_open:
                await self.fall_back()
            await self._tools.timer.sleep(self._pause(failures - 1))

    def _pause(self, failures: int) -> float:
        tools = self._tools
        pause = full_jitter(tools.settings.backoff, failures, tools.chance)
        if self._email.state is EmailState.SENDING:
            return max(pause, tools.settings.look_after_seconds)
        return pause

    async def _tried(self) -> bool:
        """Whether the email is settled."""
        try:
            # An open breaker lets only a look through, so that is also how to find out that the
            # vendor is back.
            may_have_left = self._email.state is EmailState.SENDING
            if not ((may_have_left or self._tools.breaker.is_open) and await self._found()):
                await self._send()
        except (SenderBusy, StoreUnavailable, TransportFailure):
            return False
        except MessageRefused:
            return await self._give_up(EmailState.REFUSED)
        except _CannotTell:
            return await self._give_up(EmailState.UNSURE)
        await self._note(state=EmailState.SENT)
        return True

    async def _found(self) -> bool:
        """Whether the email whose answer was lost did leave."""
        message, tools = await self._message(), self._tools
        since = self._email.tried_at or tools.clock.now()

        async def look() -> bool:
            try:
                return await tools.sender.was_sent(message.marker, since)
            except (MessageRefused, UnexpectedReply):
                if self._email.state is EmailState.WAITING:
                    return False  # nothing to find, and an answer of any kind closes the breaker
                raise

        try:
            return await tools.breaker.send(_CONTEXT, Request.READ, look)
        except (MessageRefused, UnexpectedReply):
            raise _CannotTell from None

    async def _give_up(self, state: EmailState) -> bool:
        await self._note(state=state)
        await self.fall_back()
        return True

    async def _send(self) -> None:
        message, tools, before = await self._message(), self._tools, self._email.state
        await self._change(
            state=EmailState.SENDING, tried_at=self._email.tried_at or tools.clock.now()
        )
        try:
            await tools.breaker.send(_CONTEXT, Request.ORDINARY, lambda: tools.sender.send(message))
        except (SenderBusy, ServiceUnreachable):
            await self._note(state=before)  # this one never left, but an earlier one may have
            raise

    async def fall_back(self) -> None:
        """Tells people without email. Each way is used once for an incident."""
        if self._email.state is EmailState.SENT:
            return
        incident, text = self._email.incident, (await self._message()).short
        if not self._email.banner_shown:
            try:
                await self._banner.show(incident.reference, text)
            except StoreUnavailable as error:
                self._warn("the banner was not shown", error)
            else:
                await self._note(banner_shown=True)
        if self._texting is None and not self._email.texted:
            self._texting = asyncio.create_task(self._text(text))
        if self._texting is not None:
            # A text cut off halfway may or may not have left, so the end of the run waits for it.
            await asyncio.shield(self._texting)

    async def text_settled(self) -> None:
        if self._texting is not None:
            await self._texting

    async def _text(self, text: str) -> None:
        await self._note(texted=True)
        try:
            await self._tools.sender.send_text(text)
        except PortError as error:
            self._warn("the text message was not sent", error)

    async def _message(self) -> IncidentMessage:
        if self._worded is not None:
            return self._worded
        incident, tools = self._email.incident, self._tools
        # Incident numbers can come back in another run, so the run is part of the marker.
        marker = f"{incident.reference}/{tools.run_id[:_RUN_DIGITS]}"
        self._worded = tools.wording.about(incident, await tools.names_of(incident), marker)
        return self._worded

    def _warn(self, what: str, error: Exception) -> None:
        """The name of the error only. Its text could one day hold more."""
        incident = self._email.incident
        _logger.warning(
            "%s: %s, %s",
            incident.reference,
            what,
            type(error).__name__,
            extra={"call_id": incident.call_id},
        )

    async def _note(self, **changes: object) -> None:
        """For what has happened already, whether or not it can be written down."""
        try:
            await self._change(**changes)
        except StoreUnavailable as error:
            self._warn("the outbox was not updated", error)

    async def _change(self, **changes: object) -> None:
        self._email = self._email.model_copy(update=changes)
        await self._outbox.update(self._email)
