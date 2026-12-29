"""Lets a record write leave only if the mock service recorded a yes to it.

The guard gateway has already asked for the person's yes. Without the service's, the write would
be kept as unconfirmed. The refusal is one the desk hands off after, and never sends again.
"""

from deskagent.adapters.live.agreements import Agreements
from deskagent.contracts import (
    CallContext,
    ConfirmableWrite,
    IncidentAction,
    NoteAction,
    Receipt,
    RedactedText,
    ReportAction,
    TicketAction,
)
from deskagent.ports import ActionNotPermitted, IncidentWriter, TicketWriter


class AgreedTickets:
    def __init__(self, tickets: TicketWriter, agreements: Agreements) -> None:
        self._tickets = tickets
        self._agreements = agreements

    async def add_note(
        self, context: CallContext, action: NoteAction, text: RedactedText
    ) -> Receipt:
        _require(self._agreements, action)
        return await self._tickets.add_note(context, action, text)

    async def create_ticket(
        self, context: CallContext, action: TicketAction, summary: RedactedText
    ) -> Receipt:
        _require(self._agreements, action)
        return await self._tickets.create_ticket(context, action, summary)


class AgreedIncidents:
    def __init__(self, incidents: IncidentWriter, agreements: Agreements) -> None:
        self._incidents = incidents
        self._agreements = agreements

    async def open_incident(
        self, context: CallContext, action: IncidentAction, summary: RedactedText
    ) -> Receipt:
        _require(self._agreements, action)
        return await self._incidents.open_incident(context, action, summary)

    async def add_report(
        self, context: CallContext, action: ReportAction, note: RedactedText
    ) -> Receipt:
        _require(self._agreements, action)
        return await self._incidents.add_report(context, action, note)


def _require(agreements: Agreements, action: ConfirmableWrite) -> None:
    if not agreements.hold(action.confirm_action, action.target):
        raise ActionNotPermitted
