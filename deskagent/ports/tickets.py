"""Tickets. Reading and writing are separate, so only a writer is handed a way to write."""

from typing import Protocol

from deskagent.contracts import (
    CallContext,
    EmployeeId,
    NoteAction,
    Receipt,
    RedactedText,
    Ticket,
    TicketAction,
    TicketRef,
    TicketRouting,
)


class TicketReader(Protocol):
    async def routing(self, context: CallContext, ref: TicketRef) -> TicketRouting:
        """Only the requester, so authority can be checked before the ticket is read."""
        ...

    async def ticket(self, context: CallContext, ref: TicketRef) -> Ticket: ...

    async def tickets_for(
        self, context: CallContext, requester_id: EmployeeId
    ) -> tuple[Ticket, ...]: ...


class TicketWriter(Protocol):
    async def add_note(
        self, context: CallContext, action: NoteAction, text: RedactedText
    ) -> Receipt: ...

    async def create_ticket(
        self, context: CallContext, action: TicketAction, summary: RedactedText
    ) -> Receipt: ...
