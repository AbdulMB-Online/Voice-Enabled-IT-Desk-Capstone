from deskagent.adapters.mock_service.client import ServiceClient
from deskagent.adapters.mock_service.writes import send_write
from deskagent.contracts import (
    CallContext,
    Incident,
    IncidentAction,
    IncidentFilter,
    IncidentRef,
    IncidentSummary,
    Receipt,
    RedactedText,
    ReportAction,
)
from deskagent.contracts.service_records import Record


class _Incidents(Record):
    incidents: tuple[IncidentSummary, ...]


class ServiceIncidents:
    def __init__(self, client: ServiceClient) -> None:
        self._client = client

    async def incidents(
        self, context: CallContext, status: IncidentFilter = IncidentFilter.OPEN
    ) -> tuple[IncidentSummary, ...]:
        found = await self._client.get(
            context, _Incidents, "incidents", query={"status": status.value}
        )
        return found.incidents

    async def incident(self, context: CallContext, ref: IncidentRef) -> Incident:
        return await self._client.get(context, Incident, "incidents", ref)

    async def open_incident(
        self, context: CallContext, action: IncidentAction, summary: RedactedText
    ) -> Receipt:
        fields = action.model_dump(mode="json", exclude={"kind"})
        return await send_write(
            self._client, context, action, "incidents", body={**fields, "summary": summary}
        )

    async def add_report(
        self, context: CallContext, action: ReportAction, note: RedactedText
    ) -> Receipt:
        fields = action.model_dump(mode="json", exclude={"kind", "incident_ref"}, exclude_none=True)
        return await send_write(
            self._client,
            context,
            action,
            "incidents",
            action.incident_ref,
            "reports",
            body={**fields, "note": note},
        )
