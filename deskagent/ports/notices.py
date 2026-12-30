"""Telling a site about a new incident: what is due, what became of it, and the ways to say it.

Nothing here names a caller or repeats a word of theirs (VOI-17).
"""

from enum import StrEnum
from typing import Protocol

from pydantic import NaiveDatetime

from deskagent.contracts import CallId, Count, IncidentRef, ServiceId, SiteId
from deskagent.contracts.base import Contract, Token


class OpenedIncident(Contract):
    """An incident the service is known to have recorded for this desk."""

    call_id: CallId
    reference: IncidentRef
    service_id: ServiceId
    site_id: SiteId
    affected_count: Count
    reported_at: NaiveDatetime  # when the call that reported it began


class EmailState(StrEnum):
    WAITING = "waiting"  # nothing has left yet
    SENDING = "sending"  # one may have left, so look before sending again
    SENT = "sent"
    REFUSED = "refused"  # the vendor said no, which trying again would not change
    UNSURE = "unsure"  # one may have left and nobody can say, so a person has to look
    NOT_NEEDED = "not_needed"  # too few people are affected


class IncidentEmail(Contract):
    """One line of the outbox."""

    incident: OpenedIncident
    state: EmailState
    real: bool = False  # so that a recovery with the other setting leaves it alone
    tried_at: NaiveDatetime | None = None  # by the machine's clock, when the first one left
    banner_shown: bool = False
    texted: bool = False  # set before the text message leaves, which is tried only once


class IncidentMessage(Contract):
    """One incident, worded for each way of telling people."""

    site_id: SiteId  # who gets it. The adapter knows the address, and nothing else does
    marker: Token  # in the subject, so that this very email can be looked for later
    subject: str
    body: str
    short: str  # for a text message and the banner


class Outbox(Protocol):
    """One email for each incident. A change that could not be kept raises StoreUnavailable, and
    is still known until the process ends."""

    async def add(self, email: IncidentEmail) -> None:
        """Nothing happens when that incident already has one, whatever became of it."""
        ...

    async def update(self, email: IncidentEmail) -> None: ...

    async def all(self) -> tuple[IncidentEmail, ...]: ...


class IncidentListener(Protocol):
    async def opened(self, incident: OpenedIncident) -> None:
        """Quick, because a call waits for it. A PortError never reaches the call."""
        ...


class MessageSender(Protocol):
    """Emails to a site's list, and text messages to the person on call.

    A message that never left raises ServiceUnreachable, one that may have left
    MessageOutcomeUnknown, and one that was turned down SenderBusy or MessageRefused.
    """

    async def send(self, message: IncidentMessage) -> None: ...

    async def was_sent(self, marker: str, since: NaiveDatetime) -> bool:
        """Whether an email with this marker left at or after that time, which is in UTC.

        Raises MessageRefused or UnexpectedReply when that can never be told.
        """
        ...

    async def send_text(self, text: str) -> None: ...


class Banner(Protocol):
    """A notice that is shown without any outside service."""

    async def show(self, reference: IncidentRef, text: str) -> None:
        """Showing the same incident again changes nothing. Raises StoreUnavailable."""
        ...
