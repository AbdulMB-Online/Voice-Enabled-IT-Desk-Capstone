"""Incidents as of the call's start, plus the ones and the reports added during the call."""

from deskagent.adapters.fake.desk import FakeDesk, Write
from deskagent.adapters.fake.world import StoredIncident
from deskagent.contracts import (
    CallContext,
    CallInfo,
    Incident,
    IncidentAction,
    IncidentFilter,
    IncidentRef,
    IncidentReport,
    IncidentStatus,
    IncidentSummary,
    Receipt,
    RedactedText,
    ReportAction,
    ReportId,
    WriteKind,
)
from deskagent.ports import InvalidRequest, NotFound


class FakeIncidents:
    def __init__(self, desk: FakeDesk) -> None:
        self._desk = desk

    async def incidents(
        self, context: CallContext, status: IncidentFilter = IncidentFilter.OPEN
    ) -> tuple[IncidentSummary, ...]:
        call = self._desk.known_call(context)
        visible = self._visible(call)
        return tuple(
            IncidentSummary.model_validate(incident.model_dump(), extra="ignore")
            for incident in visible
            if status is IncidentFilter.ALL or incident.status.value == status.value
        )

    async def incident(self, context: CallContext, ref: IncidentRef) -> Incident:
        call = self._desk.known_call(context)
        incident = self._find(call, ref)
        reports = tuple(
            IncidentReport(
                report_id=ReportId(write.reference),
                affected_count=write.action.affected_count,
                site_id=write.action.site_id,
                note=write.text,
            )
            for write in self._desk.written(call.call_id, WriteKind.REPORT)
            if isinstance(write.action, ReportAction) and write.target == ref
        )
        return incident.model_copy(update={"reports": reports})

    async def open_incident(
        self, context: CallContext, action: IncidentAction, summary: RedactedText
    ) -> Receipt:
        self._desk.writer(context)
        services = {service.service_id for service in self._desk.world.services}
        sites = {site.site_id for site in self._desk.world.sites}
        if action.service_id not in services or action.site_id not in sites:
            raise InvalidRequest
        return self._desk.commit(context, action, summary)

    async def add_report(
        self, context: CallContext, action: ReportAction, note: RedactedText
    ) -> Receipt:
        self._desk.writer(context)
        self._find(self._desk.calls[context.call_id], action.incident_ref)
        return self._desk.commit(context, action, note)

    def _find(self, call: CallInfo, ref: IncidentRef) -> Incident:
        for incident in self._visible(call):
            if incident.incident_ref == ref:
                return incident
        raise NotFound

    def _visible(self, call: CallInfo) -> list[Incident]:
        stored = [*self._desk.world.incidents, *self._opened(call)]
        return [
            self._as_of(call, incident)
            for incident in stored
            if incident.opened_at <= call.started_at
        ]

    def _as_of(self, call: CallInfo, incident: StoredIncident) -> Incident:
        resolved = incident.resolved_at
        if resolved is not None and resolved > call.started_at:
            resolved = None
        return Incident.model_validate(
            {
                **incident.model_dump(),
                "resolved_at": resolved,
                "status": IncidentStatus.OPEN if resolved is None else IncidentStatus.RESOLVED,
            }
        )

    def _opened(self, call: CallInfo) -> list[StoredIncident]:
        return [
            self._stored(call, write, write.action)
            for write in self._desk.written(call.call_id, WriteKind.INCIDENT)
            if isinstance(write.action, IncidentAction)
        ]

    def _stored(self, call: CallInfo, write: Write, action: IncidentAction) -> StoredIncident:
        world = self._desk.world
        service = next(s for s in world.services if s.service_id == action.service_id)
        site = next(s for s in world.sites if s.site_id == action.site_id)
        return StoredIncident(
            incident_ref=IncidentRef(write.reference),
            title=f"{service.name} reported at {site.name}",
            sites=(action.site_id,),
            opened_at=call.started_at,
            owner_group=service.owner_group,
            summary=write.text,
            service_id=action.service_id,
            affected_count=action.affected_count,
        )
