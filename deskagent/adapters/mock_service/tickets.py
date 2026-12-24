from deskagent.adapters.mock_service.client import ServiceClient
from deskagent.adapters.mock_service.writes import send_write
from deskagent.contracts import (
    CallContext,
    EmployeeId,
    HandoffAction,
    NoteAction,
    Receipt,
    RedactedText,
    Ticket,
    TicketAction,
    TicketRef,
    TicketRouting,
)
from deskagent.contracts.service_records import Record


class _Tickets(Record):
    tickets: tuple[Ticket, ...]


class ServiceTickets:
    def __init__(self, client: ServiceClient) -> None:
        self._client = client

    async def routing(self, context: CallContext, ref: TicketRef) -> TicketRouting:
        return await self._client.get(context, TicketRouting, "tickets", ref, "routing")

    async def ticket(self, context: CallContext, ref: TicketRef) -> Ticket:
        return await self._client.get(context, Ticket, "tickets", ref)

    async def tickets_for(
        self, context: CallContext, requester_id: EmployeeId
    ) -> tuple[Ticket, ...]:
        found = await self._client.get(
            context, _Tickets, "tickets", query={"requester": requester_id}
        )
        return found.tickets

    async def add_note(
        self, context: CallContext, action: NoteAction, text: RedactedText
    ) -> Receipt:
        return await send_write(
            self._client,
            context,
            action,
            "tickets",
            action.ticket_ref,
            "notes",
            body={"text": text},
        )

    async def create_ticket(
        self, context: CallContext, action: TicketAction, summary: RedactedText
    ) -> Receipt:
        fields = action.model_dump(mode="json", exclude={"kind"}, exclude_none=True)
        return await send_write(
            self._client, context, action, "tickets", body={**fields, "summary": summary}
        )


class ServiceHandoffs:
    def __init__(self, client: ServiceClient) -> None:
        self._client = client

    async def hand_off(
        self, context: CallContext, action: HandoffAction, summary: RedactedText
    ) -> Receipt:
        return await send_write(
            self._client,
            context,
            action,
            "handoffs",
            body={"queue": action.queue, "summary": summary},
            fallback=True,  # the breaker never holds a handoff back
        )
