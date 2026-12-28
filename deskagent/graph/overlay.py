"""The private records read during one call, kept in memory for that call only.

Triage is asked again after every change, and the Critic checks the same records after it, so
the same tickets would otherwise be read each time. Everything here has already passed the
gateway's checks for this call's caller. Ticket never reads through it, because it compares
records before and after a write.
"""

from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import TypeVar, cast

from deskagent.contracts import (
    Agent,
    BlockReason,
    CallContext,
    CallId,
    Device,
    Employee,
    EmployeeId,
    EmployeeMatches,
    EmployeeNumber,
    Entitlement,
    Incident,
    IncidentFilter,
    IncidentRef,
    IncidentSummary,
    RecordKind,
    RequestContext,
    Ticket,
    TicketRef,
    TicketRouting,
)
from deskagent.ports import (
    AgentPorts,
    Blocked,
    CallNotActive,
    DirectoryReader,
    IncidentReader,
    Persistence,
    PersonalRecordsReader,
    TicketReader,
)

ResultT = TypeVar("ResultT")
OnRead = Callable[[Agent, RecordKind, str | None], Awaitable[None]]

# Everything else is private to somebody, so a new kind is too until it is listed here.
_NOT_PRIVATE = frozenset({RecordKind.EMPLOYEE, RecordKind.INCIDENT})
_CHANGED_BY_A_WRITE = frozenset({RecordKind.TICKET, RecordKind.INCIDENT})


class CallOverlay:
    def __init__(self, call_id: CallId, on_read: OnRead, persistence: Persistence) -> None:
        self._call_id = call_id
        self._persistence = persistence
        self._on_read = on_read
        self._held: dict[tuple[RecordKind, str, str], object] = {}
        self._discarded = False
        self._read_private = False

    @property
    def read_private(self) -> bool:
        """Whether this call has read a record that is private to someone."""
        return self._read_private

    @property
    def keeping(self) -> bool:
        """Whether the desk can keep a history right now."""
        return self._persistence.keeping

    @property
    def size(self) -> int:
        return len(self._held)

    def over(self, ports: AgentPorts) -> AgentPorts:
        """The same ports, which now remember private records."""
        return replace(
            ports,
            directory=_Directory(self, ports.directory),
            tickets=_Tickets(self, ports.tickets),
            personal=_Personal(self, ports.personal),
            incidents=_Incidents(self, ports.incidents),
        )

    def records_changed(self) -> None:
        """After anything Ticket sent, whether or not it was recorded."""
        self._held = {
            key: record for key, record in self._held.items() if key[0] not in _CHANGED_BY_A_WRITE
        }

    def forget(self) -> None:
        """After the Critic refused what was decided from these records."""
        self._held.clear()

    def discard(self) -> None:
        self._discarded = True
        self._held.clear()

    async def recall(
        self,
        context: RequestContext,
        kind: RecordKind,
        question: tuple[str, str],
        read: Callable[[], Awaitable[ResultT]],
        record_id: str | None = None,
    ) -> ResultT:
        """The answer to a question already asked on this call. A failure is never kept.

        While no history can be kept the question goes to the gateway again, which decides what
        may still be read.
        """
        if self._discarded:
            raise CallNotActive
        if context.call_id != self._call_id:
            raise Blocked(BlockReason.WRONG_CALL)
        key = (kind, *question)
        if key in self._held and self.keeping:
            return cast(ResultT, self._held[key])
        result = await read()
        self._read_private = self._read_private or kind not in _NOT_PRIVATE
        await self._on_read(context.client, kind, record_id)
        if not self._discarded:
            self._held[key] = result
        return result


class Overlays:
    """One overlay for each call under way."""

    def __init__(self, persistence: Persistence) -> None:
        self._persistence = persistence
        self._open: dict[CallId, CallOverlay] = {}

    @property
    def open_calls(self) -> frozenset[CallId]:
        return frozenset(self._open)

    def open(self, call_id: CallId, on_read: OnRead) -> CallOverlay:
        if call_id in self._open:
            raise ValueError("this call already has an overlay")
        self._open[call_id] = CallOverlay(call_id, on_read, self._persistence)
        return self._open[call_id]

    def discard(self, call_id: CallId) -> None:
        overlay = self._open.pop(call_id, None)
        if overlay is not None:
            overlay.discard()


class _Directory:
    def __init__(self, overlay: CallOverlay, reader: DirectoryReader) -> None:
        self._overlay = overlay
        self._reader = reader

    async def find_by_number(
        self, context: RequestContext, number: EmployeeNumber
    ) -> Employee | None:
        return await self._overlay.recall(
            context,
            RecordKind.EMPLOYEE,
            ("number", number),
            lambda: self._reader.find_by_number(context, number),
        )

    async def search_by_name(self, context: RequestContext, name: str) -> EmployeeMatches:
        return await self._overlay.recall(
            context,
            RecordKind.EMPLOYEE,
            ("name", name),
            lambda: self._reader.search_by_name(context, name),
        )

    async def employee(self, context: RequestContext, employee_id: EmployeeId) -> Employee:
        return await self._overlay.recall(
            context,
            RecordKind.EMPLOYEE,
            ("id", employee_id),
            lambda: self._reader.employee(context, employee_id),
        )


class _Tickets:
    def __init__(self, overlay: CallOverlay, reader: TicketReader) -> None:
        self._overlay = overlay
        self._reader = reader

    async def routing(self, context: CallContext, ref: TicketRef) -> TicketRouting:
        return await self._overlay.recall(
            context,
            RecordKind.ROUTING,
            ("ref", ref),
            lambda: self._reader.routing(context, ref),
            ref,
        )

    async def ticket(self, context: CallContext, ref: TicketRef) -> Ticket:
        return await self._overlay.recall(
            context,
            RecordKind.TICKET,
            ("ref", ref),
            lambda: self._reader.ticket(context, ref),
            ref,
        )

    async def tickets_for(
        self, context: CallContext, requester_id: EmployeeId
    ) -> tuple[Ticket, ...]:
        return await self._overlay.recall(
            context,
            RecordKind.TICKET,
            ("requester", requester_id),
            lambda: self._reader.tickets_for(context, requester_id),
        )


class _Personal:
    def __init__(self, overlay: CallOverlay, reader: PersonalRecordsReader) -> None:
        self._overlay = overlay
        self._reader = reader

    async def entitlements(
        self, context: CallContext, employee_id: EmployeeId
    ) -> tuple[Entitlement, ...]:
        return await self._overlay.recall(
            context,
            RecordKind.ENTITLEMENTS,
            ("employee", employee_id),
            lambda: self._reader.entitlements(context, employee_id),
        )

    async def devices(self, context: CallContext, employee_id: EmployeeId) -> tuple[Device, ...]:
        return await self._overlay.recall(
            context,
            RecordKind.DEVICES,
            ("employee", employee_id),
            lambda: self._reader.devices(context, employee_id),
        )


class _Incidents:
    def __init__(self, overlay: CallOverlay, reader: IncidentReader) -> None:
        self._overlay = overlay
        self._reader = reader

    async def incidents(
        self, context: CallContext, status: IncidentFilter = IncidentFilter.OPEN
    ) -> tuple[IncidentSummary, ...]:
        return await self._overlay.recall(
            context,
            RecordKind.INCIDENT,
            ("status", status),
            lambda: self._reader.incidents(context, status),
        )

    async def incident(self, context: CallContext, ref: IncidentRef) -> Incident:
        return await self._overlay.recall(
            context,
            RecordKind.INCIDENT,
            ("ref", ref),
            lambda: self._reader.incident(context, ref),
            ref,
        )
