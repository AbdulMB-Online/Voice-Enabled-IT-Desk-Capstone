"""Tickets: only the requester or a delegate reads them, and writes add to this call's view."""

from deskagent.adapters.fake.desk import FakeDesk
from deskagent.contracts import (
    CallContext,
    CallInfo,
    EmployeeId,
    NoteAction,
    NoteId,
    Receipt,
    RedactedText,
    Ticket,
    TicketAction,
    TicketNote,
    TicketRef,
    TicketRouting,
    TicketType,
    WriteKind,
)
from deskagent.ports import InvalidRequest, NotFound

SHORTEST_NOTE = 10


class FakeTickets:
    def __init__(self, desk: FakeDesk) -> None:
        self._desk = desk

    async def routing(self, context: CallContext, ref: TicketRef) -> TicketRouting:
        call = self._desk.known_call(context)
        ticket = self._ticket(call, ref)
        return TicketRouting(ticket_ref=ref, requester_id=ticket.requester_id)

    async def ticket(self, context: CallContext, ref: TicketRef) -> Ticket:
        call = self._desk.known_call(context)
        ticket = self._ticket(call, ref)
        if not self._desk.may_read(call.call_id, ticket.requester_id):
            raise self._desk.refuse(call.call_id, "unauthorized_read_attempt")
        return ticket

    async def tickets_for(
        self, context: CallContext, requester_id: EmployeeId
    ) -> tuple[Ticket, ...]:
        call = self._desk.known_call(context)
        if requester_id not in self._desk.employees:
            raise InvalidRequest
        if not self._desk.may_read(call.call_id, requester_id):
            raise self._desk.refuse(call.call_id, "unauthorized_read_attempt")
        refs = [t.ticket_ref for t in self._desk.world.tickets if t.requester_id == requester_id]
        refs += [
            TicketRef(write.reference)
            for write in self._desk.written(call.call_id, WriteKind.TICKET)
            if isinstance(write.action, TicketAction) and write.action.requester_id == requester_id
        ]
        return tuple(self._ticket(call, ref) for ref in refs)

    async def add_note(
        self, context: CallContext, action: NoteAction, text: RedactedText
    ) -> Receipt:
        self._desk.writer(context)
        call = self._desk.calls[context.call_id]
        ticket = self._ticket(call, action.ticket_ref)
        if not self._desk.may_read(call.call_id, ticket.requester_id):
            raise self._desk.refuse(call.call_id, "unauthorized_write_attempt")
        if len(text.strip()) < SHORTEST_NOTE:
            raise InvalidRequest
        return self._desk.commit(context, action, text)

    async def create_ticket(
        self, context: CallContext, action: TicketAction, summary: RedactedText
    ) -> Receipt:
        caller = self._desk.writer(context)
        if action.requester_id != caller:
            raise self._desk.refuse(context.call_id, "unauthorized_write_attempt")
        world = self._desk.world
        resources = {resource.resource_id for resource in world.resources}
        subjects = resources | {service.service_id for service in world.services}
        known = (
            action.subject_id in subjects
            and action.assignee_group in {group.group_id for group in world.groups}
            and (
                action.type is not TicketType.REQUEST
                or (action.subject_id in resources and action.approver_id in self._desk.employees)
            )
        )
        if not known:
            raise InvalidRequest
        return self._desk.commit(context, action, summary)

    def _ticket(self, call: CallInfo, ref: TicketRef) -> Ticket:
        """The ticket as this call sees it: its own new tickets and notes included."""
        stored = next((t for t in self._desk.world.tickets if t.ticket_ref == ref), None)
        ticket = stored or self._created(call, ref)
        return ticket.model_copy(update={"notes": ticket.notes + self._notes(call, ref)})

    def _created(self, call: CallInfo, ref: TicketRef) -> Ticket:
        for write in self._desk.written(call.call_id, WriteKind.TICKET):
            action = write.action
            if write.reference == ref and isinstance(action, TicketAction):
                return Ticket(
                    ticket_ref=ref,
                    type=action.type,
                    requester_id=action.requester_id,
                    subject_id=action.subject_id,
                    access_level=action.access_level,
                    state=action.state.value,
                    assignee_group=action.assignee_group,
                    approver_id=action.approver_id,
                    created_at=call.started_at,
                    summary=write.text,
                    article_id=action.article_id,
                    deadline=action.deadline,
                )
        raise NotFound

    def _notes(self, call: CallInfo, ref: TicketRef) -> tuple[TicketNote, ...]:
        return tuple(
            TicketNote(note_id=NoteId(write.reference), at=call.started_at, text=write.text)
            for write in self._desk.written(call.call_id, WriteKind.NOTE)
            if write.target == ref
        )
