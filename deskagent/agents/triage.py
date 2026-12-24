"""Triage for status follow-ups and access requests (VOI-20).

It reads in stages through its own guarded ports and hands what it read to the pure decision
functions in `deskagent.domain.triage`. A model proposes nothing here. Authority is checked on
the ticket's routing record before the ticket is read, and anything doubtful is a handoff.
"""

from dataclasses import dataclass

from deskagent.contracts import (
    CallContext,
    CallFacts,
    CaseType,
    Count,
    Decision,
    DetailStatus,
    DetailWanted,
    EmployeeId,
    EmployeeNumber,
    HandoffReason,
    Need,
    NeedMore,
    Slot,
    Ticket,
    TicketRef,
)
from deskagent.domain.authority import Authority, TicketRequester, for_ticket
from deskagent.domain.triage.authority_handoff import refuse_request_for_other, refuse_ticket
from deskagent.domain.triage.classify import NeedKind, classify_need
from deskagent.domain.triage.config import TriageConfig
from deskagent.domain.triage.decide_access import AccessCase, decide_access
from deskagent.domain.triage.decide_status import StatusCase, decide_status
from deskagent.domain.triage.rules import cannot_decide, hand_off
from deskagent.policy.book import PolicyBook
from deskagent.ports import (
    Blocked,
    CatalogReader,
    DirectoryReader,
    NotAuthorized,
    NotFound,
    PersonalRecordsReader,
    PortError,
    TicketReader,
    TransportFailure,
)


class UnknownNeed(LookupError):
    """The orchestrator asked about a need the facts do not hold."""


@dataclass(frozen=True)
class TriagePorts:
    directory: DirectoryReader
    catalog: CatalogReader
    tickets: TicketReader
    personal: PersonalRecordsReader


_CASE_OF = {
    NeedKind.STATUS: CaseType.STATUS_FOLLOWUP,
    NeedKind.ACCESS: CaseType.SERVICE_REQUEST,
    NeedKind.INCIDENT: CaseType.INCIDENT,
    NeedKind.UNCLEAR: CaseType.SERVICE_REQUEST,
}


class Triage:
    def __init__(self, ports: TriagePorts, config: TriageConfig) -> None:
        self._ports = ports
        self._config = config

    async def decide(
        self,
        context: CallContext,
        facts: CallFacts,
        need_number: Count,
        book: PolicyBook,
        caller: EmployeeId | None,
        *,
        declined: bool = False,
    ) -> Decision:
        """`declined` is the caller's no to the note a decision proposed."""
        need = _need(facts, need_number)
        kind = classify_need(need, self._config.status_words, self._config.access_words)
        case_type = _CASE_OF[kind]
        marks = (need_number, facts.revision)
        if caller is None:
            return hand_off(book, case_type, HandoffReason.NOT_AUTHORIZED, *marks)
        unconfirmed = _unconfirmed(need, kind)
        if unconfirmed is not None:  # a detail the caller has not agreed to is not acted on
            return _ask(*marks, unconfirmed)
        try:
            if kind is NeedKind.STATUS:
                return await self._status(context, facts, need, book, caller, declined)
            if kind is NeedKind.ACCESS:
                return await self._access(context, facts, need, book, caller, declined)
        except (Blocked, NotAuthorized):
            if kind is NeedKind.STATUS:  # a guard may stop the read before our own check does
                return refuse_ticket(Authority.NOT_AUTHORIZED, book, case_type, *marks)
            return hand_off(book, case_type, HandoffReason.NOT_AUTHORIZED, *marks)
        except NotFound:
            return hand_off(book, case_type, HandoffReason.RECORD_NOT_FOUND, *marks)
        except TransportFailure:
            return hand_off(book, case_type, HandoffReason.DEPENDENCY_DOWN, *marks)
        except PortError:  # a rejected reference or a reply we do not understand: fail closed
            return cannot_decide(book, case_type, *marks)
        if kind is NeedKind.UNCLEAR:
            return NeedMore(
                need_number=need_number,
                facts_revision=facts.revision,
                wanted=DetailWanted(slot=Slot.RESOURCE),
            )
        return cannot_decide(book, case_type, *marks)  # incidents are decided by later tickets

    async def _status(
        self,
        context: CallContext,
        facts: CallFacts,
        need: Need,
        book: PolicyBook,
        caller: EmployeeId,
        declined: bool,
    ) -> Decision:
        marks = (need.number, facts.revision)
        owner = caller
        if need.principal is not None:
            found = await self._ports.directory.find_by_number(
                context, EmployeeNumber(need.principal.value)
            )
            if found is None:  # refused like a real person, so numbers are not probed
                return refuse_ticket(Authority.UNKNOWN, book, CaseType.STATUS_FOLLOWUP, *marks)
            owner = found.employee_id
        ticket = await self._ticket(context, need, caller, owner)
        if isinstance(ticket, Authority):
            return refuse_ticket(ticket, book, CaseType.STATUS_FOLLOWUP, *marks)
        if ticket is None:
            return _ask(*marks, Slot.TICKET_REF)
        case = StatusCase(
            need_number=need.number,
            facts_revision=facts.revision,
            ticket=ticket,
            by_delegate=caller != ticket.requester_id,
            declined=declined,
        )
        return decide_status(case, book, self._config)

    async def _ticket(
        self, context: CallContext, need: Need, caller: EmployeeId, owner: EmployeeId
    ) -> Ticket | Authority | None:
        """The ticket to report on, an answer that is not ALLOWED, or None when several fit."""
        if need.ticket_ref is not None:
            ref = TicketRef(need.ticket_ref.value)
            try:
                requester = (await self._ports.tickets.routing(context, ref)).requester_id
            except NotFound:
                # A missing ticket and someone else's must look the same (DESK-AUTH-2026 section 6).
                return Authority.NOT_AUTHORIZED
            allowed = await self._authority(context, caller, requester)
            if allowed is not Authority.ALLOWED:
                return allowed
            return await self._ports.tickets.ticket(context, ref)
        allowed = await self._authority(context, caller, owner)
        if allowed is not Authority.ALLOWED:
            return allowed
        listed = await self._ports.tickets.tickets_for(context, owner)
        wanted = need.resource.value if need.resource is not None else None
        fits = [t for t in listed if wanted is None or t.subject_id == wanted]
        if not fits:
            raise NotFound
        waiting = [t for t in fits if t.state in self._config.open_states]
        chosen = waiting or fits  # an open ticket is the one the caller means over a finished one
        return chosen[0] if len(chosen) == 1 else None

    async def _authority(
        self, context: CallContext, caller: EmployeeId, requester_id: EmployeeId
    ) -> Authority:
        """The requester's own tickets need no lookup. Anyone else needs their delegate list."""
        if caller == requester_id:
            return for_ticket(caller, requester_id, None)
        try:
            person = await self._ports.directory.employee(context, requester_id)
        except NotFound:
            return Authority.UNKNOWN
        return for_ticket(
            caller,
            requester_id,
            TicketRequester(employee_id=person.employee_id, delegates=person.delegates),
        )

    async def _access(
        self,
        context: CallContext,
        facts: CallFacts,
        need: Need,
        book: PolicyBook,
        caller: EmployeeId,
        declined: bool,
    ) -> Decision:
        if need.resource is None:
            return _ask(need.number, facts.revision, Slot.RESOURCE)
        if need.principal is not None:
            target = await self._ports.directory.find_by_number(
                context, EmployeeNumber(need.principal.value)
            )
            if target is None or target.employee_id != caller:  # never a request for someone else
                return refuse_request_for_other(caller, target, book, need.number, facts.revision)
        resource = await self._ports.catalog.resource(context, need.resource.value)
        case = AccessCase(
            need_number=need.number,
            facts_revision=facts.revision,
            caller=caller,
            resource=resource,
            owner=await self._ports.directory.employee(context, resource.owner_id),
            entitlements=await self._ports.personal.entitlements(context, caller),
            tickets=await self._ports.tickets.tickets_for(context, caller),
            level=need.access_level.value if need.access_level else None,
            deadline=need.deadline.value if need.deadline else None,
            call_date=facts.started_at.date(),
            declined=declined,
        )
        return decide_access(case, book, self._config)


def _need(facts: CallFacts, number: Count) -> Need:
    found = next((need for need in facts.needs if need.number == number), None)
    if found is None:
        raise UnknownNeed
    return found


_USABLE = frozenset({DetailStatus.CONFIRMED, DetailStatus.KEYED})


def _unconfirmed(need: Need, kind: NeedKind) -> Slot | None:
    """The first detail Triage would use that the caller has only been heard to say."""
    used: tuple[tuple[Slot, DetailStatus | None], ...] = ()
    if kind is NeedKind.STATUS:
        used = (
            (Slot.TICKET_REF, need.ticket_ref.status if need.ticket_ref else None),
            (Slot.PRINCIPAL, need.principal.status if need.principal else None),
            (Slot.RESOURCE, need.resource.status if need.resource else None),
        )
    if kind is NeedKind.ACCESS:
        used = (
            (Slot.RESOURCE, need.resource.status if need.resource else None),
            (Slot.ACCESS_LEVEL, need.access_level.status if need.access_level else None),
            (Slot.PRINCIPAL, need.principal.status if need.principal else None),
            (Slot.DEADLINE, need.deadline.status if need.deadline else None),
        )
    return next(
        (slot for slot, status in used if status is not None and status not in _USABLE), None
    )


def _ask(need_number: Count, facts_revision: Count, slot: Slot) -> NeedMore:
    return NeedMore(
        need_number=need_number, facts_revision=facts_revision, wanted=DetailWanted(slot=slot)
    )
