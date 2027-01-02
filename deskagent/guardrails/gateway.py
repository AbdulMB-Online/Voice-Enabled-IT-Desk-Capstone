"""The one way to the service. Agents get their ports here and nowhere else."""

from collections.abc import Mapping
from types import MappingProxyType

from deskagent.contracts import Agent, CallId, UnreadTrace
from deskagent.guardrails.call_guard import CallGuard, EventScreener
from deskagent.guardrails.injection import InjectionSigns
from deskagent.guardrails.line import AgentLine, CallLine
from deskagent.guardrails.reads import (
    GuardedIncidents,
    GuardedPersonal,
    GuardedReference,
    GuardedTickets,
)
from deskagent.guardrails.unread import AgentUnread
from deskagent.guardrails.writes import AgentWrites, CallWrites
from deskagent.observability.tracer import Tracer
from deskagent.ports import AgentPorts, IncidentListener, Persistence, ServicePorts, WriteJournal
from deskagent.resilience.resend import ResendWait


class GuardedCall:
    """One call's guards. Give each agent only the ports made for it."""

    def __init__(
        self, guard: CallGuard, journal: WriteJournal, incidents: IncidentListener | None
    ) -> None:
        self._guard = guard
        self._line = CallLine(guard)
        self._writes = CallWrites(guard, journal, incidents)
        self._unread: set[UnreadTrace] = set()

    def ports_for(self, agent: Agent) -> AgentPorts:
        reference = GuardedReference(self._guard, agent)
        line = AgentLine(self._guard, agent, self._line)
        return AgentPorts(
            directory=reference,
            catalog=reference,
            knowledge=reference,
            policy=reference,
            identity=line,
            tickets=GuardedTickets(self._guard, agent),
            personal=GuardedPersonal(self._guard, agent),
            incidents=GuardedIncidents(self._guard, agent),
            line=line,
            status=line,
            lookup=line,
            approvals=line,
            writes=AgentWrites(self._writes, agent),
            unread=AgentUnread(self._guard, agent, self._unread),
        )


class GuardGateway:
    def __init__(
        self,
        service: ServicePorts,
        *,
        journal: WriteJournal,
        tracer: Tracer,
        persistence: Persistence,
        screen_events: EventScreener,
        resend: ResendWait,
        injection: InjectionSigns,
        templates: Mapping[str, str] = MappingProxyType({}),
        incidents: IncidentListener | None = None,
    ) -> None:
        self._service = service
        self._journal = journal
        self._tracer = tracer
        self._persistence = persistence
        self._screen_events = screen_events
        self._templates = templates
        self._resend = resend
        self._injection = injection
        self._incidents = incidents
        self._opened: set[CallId] = set()

    def open(self, call_id: CallId) -> GuardedCall:
        """Once per call, because a second set of guards would forget what the first one saw."""
        if call_id in self._opened:
            raise ValueError("this call is already open")
        self._opened.add(call_id)
        guard = CallGuard(
            call_id,
            self._service,
            self._tracer,
            self._persistence,
            self._screen_events,
            self._templates,
            self._resend,
            self._injection,
        )
        return GuardedCall(guard, self._journal, self._incidents)
