"""Everything the guards remember about one call, and the checks its ports share."""

from collections.abc import AsyncIterator, Callable, Iterable, Iterator, Mapping
from contextlib import asynccontextmanager

from pydantic import BaseModel

from deskagent.contracts import (
    Agent,
    BlockReason,
    CallContext,
    CallerEvent,
    CallFacts,
    CallId,
    ConfirmableWrite,
    EmployeeId,
    GuardTrace,
    HeardEvent,
    HeardKeypad,
    HeardSpeech,
    HeardText,
    NoteAction,
    RedactedText,
    RequestContext,
    TicketAction,
    TicketRef,
)
from deskagent.domain.authority import (
    Authority,
    TicketRequester,
    for_incident_write,
    for_new_ticket,
    for_own_record,
    for_ticket,
)
from deskagent.domain.permissions import Operation, may
from deskagent.guardrails.approvals import ApprovalLedger
from deskagent.guardrails.caller_screen import WITHHELD, CallerScreen, ScreenedEvents
from deskagent.guardrails.injection import InjectionSigns
from deskagent.guardrails.outgoing import OutgoingText
from deskagent.guardrails.verification import VerificationGuard
from deskagent.observability.tracer import Tracer
from deskagent.ports import Blocked, NotFound, Persistence, ServicePorts
from deskagent.resilience.resend import ResendWait

EventScreener = Callable[[Iterable[CallerEvent], CallerScreen], ScreenedEvents]

_REFUSED = {
    Authority.NOT_VERIFIED: BlockReason.NOT_VERIFIED,
    Authority.NOT_AUTHORIZED: BlockReason.NOT_AUTHORIZED,
    Authority.UNKNOWN: BlockReason.AUTHORITY_UNKNOWN,
}


def values_in(item: object) -> Iterator[str]:
    """Every value in a record, as text.

    Employee numbers are left out: one may be said only as a confirmed fact or a read-back.
    """
    if isinstance(item, BaseModel):
        for name in type(item).model_fields:
            if name != "employee_number":
                yield from values_in(getattr(item, name))
    elif isinstance(item, Mapping):
        yield from values_in(tuple(item.values()))
    elif isinstance(item, tuple | list | frozenset):
        for value in item:
            yield from values_in(value)
    elif item is not None:
        yield str(item)


def _require(authority: Authority) -> None:
    if authority is not Authority.ALLOWED:
        raise Blocked(_REFUSED[authority])


class CallGuard:
    def __init__(
        self,
        call_id: CallId,
        service: ServicePorts,
        tracer: Tracer,
        persistence: Persistence,
        screen_events: EventScreener,
        templates: Mapping[str, str],
        resend: ResendWait,
        injection: InjectionSigns,
    ) -> None:
        self.call_id = call_id
        self.service = service
        self.resend = resend  # the pause before a counted second send
        self.verification = VerificationGuard()
        self.approvals = ApprovalLedger(call_id)
        self.outgoing = OutgoingText()
        self.facts: CallFacts | None = None
        self.tracer = tracer
        self._persistence = persistence
        self._screen_events = screen_events
        self._screen = CallerScreen(injection)
        self._templates = templates

    @asynccontextmanager
    async def allow(self, agent: Agent, operation: Operation) -> AsyncIterator[None]:
        """Checks the agent's job, and traces anything that is blocked inside the block."""
        try:
            if not may(agent, operation):
                raise Blocked(BlockReason.AGENT_NOT_ALLOWED)
            yield
        except Blocked as blocked:
            await self.trace_block(agent, operation, blocked)
            raise

    async def trace_block(self, agent: Agent, operation: Operation, blocked: Blocked) -> None:
        trace = GuardTrace(guard=operation.value, reason=blocked.reason.value)
        await self.tracer.record(self.context(agent), trace)

    def context(self, agent: Agent, given: RequestContext | None = None) -> CallContext:
        """What the service is told about who is asking: always this agent, on this call."""
        if given is not None and given.call_id not in (None, self.call_id):
            raise Blocked(BlockReason.WRONG_CALL)
        if given is not None and given.client is not agent:
            raise Blocked(BlockReason.AGENT_NOT_ALLOWED)
        return CallContext(call_id=self.call_id, client=agent)

    def learn_who_is_verified(self) -> None:
        """The service named them, so their ID is known even if no record read since holds it."""
        if self.verification.verified is not None:
            self.outgoing.learn_records(self.verification.verified)

    def template(self, name: str | None) -> str:
        if name is None:
            return ""
        if name not in self._templates:
            raise ValueError("no approved template has that name")
        return self._templates[name]

    async def hear(self, agent: Agent, events: tuple[CallerEvent, ...]) -> tuple[HeardEvent, ...]:
        """Remembers every credential, and withholds one that is said again on its own.

        Traces a caller who tries to give the desk orders: the kind of attempt, never the
        words. That changes nothing in what is passed on.
        """
        screened = self._screen_events(events, self._screen)
        self.outgoing.suspect(numbers=screened.numbers, words=screened.words)
        for attempt in sorted(screened.attempts):
            trace = GuardTrace(guard="injection", reason=attempt.value)
            await self.tracer.record(self.context(agent), trace)
        return tuple(self._without_suspects(event) for event in screened.events)

    def _without_suspects(self, event: HeardEvent) -> HeardEvent:
        if isinstance(event, HeardSpeech):
            nbest = tuple(
                HeardText(text=self._masked(said.text), confidence=said.confidence)
                for said in event.nbest
            )
            return HeardSpeech(barge_in=event.barge_in, nbest=nbest)
        if isinstance(event, HeardKeypad):
            return HeardKeypad(slot=event.slot, digits=self._masked(event.digits))
        return event

    def _masked(self, text: RedactedText) -> RedactedText:
        try:
            self.outgoing.refuse_secrets([text])
        except Blocked:
            return RedactedText(WITHHELD)
        return text

    def require_history(self) -> None:
        """Nothing private is read or written while the desk cannot keep a history of it."""
        if not self._persistence.keeping:
            raise Blocked(BlockReason.CANNOT_KEEP_RECORDS)

    # Who may do what. Each raises Blocked unless the shared rules say yes, and while no history
    # can be kept.

    def require_verified(self) -> None:
        _require(for_incident_write(self.verification.verified))

    def require_own(self, employee_id: EmployeeId) -> None:
        _require(for_own_record(self.verification.verified, employee_id))
        self.require_history()

    async def require_requester(self, context: CallContext, requester_id: EmployeeId) -> None:
        caller = self.verification.verified
        requester = None
        if caller is not None and caller != requester_id:
            try:
                record = await self.service.directory.employee(context, requester_id)
            except NotFound:
                pass  # no record means no delegates we can trust, so the answer is unknown
            else:
                requester = TicketRequester(
                    employee_id=record.employee_id, delegates=record.delegates
                )
        _require(for_ticket(caller, requester_id, requester))
        self.require_history()

    async def require_ticket(self, context: CallContext, ref: TicketRef) -> None:
        """Asks the service who the requester is, and only for a verified caller."""
        self.require_verified()
        self.require_history()
        routing = await self.service.tickets.routing(context, ref)
        await self.require_requester(context, routing.requester_id)
        self.outgoing.learn_records(*values_in(routing))

    async def require_write(self, context: CallContext, action: ConfirmableWrite) -> None:
        if isinstance(action, NoteAction):
            await self.require_ticket(context, action.ticket_ref)
        elif isinstance(action, TicketAction):
            _require(for_new_ticket(self.verification.verified, action.requester_id))
        else:
            self.require_verified()
        self.require_history()
