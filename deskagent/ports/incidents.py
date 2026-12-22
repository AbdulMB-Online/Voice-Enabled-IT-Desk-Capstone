"""Incidents, as they stood when the call started."""

from typing import Protocol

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


class IncidentReader(Protocol):
    async def incidents(
        self, context: CallContext, status: IncidentFilter = IncidentFilter.OPEN
    ) -> tuple[IncidentSummary, ...]: ...

    async def incident(self, context: CallContext, ref: IncidentRef) -> Incident: ...


class IncidentWriter(Protocol):
    async def open_incident(
        self, context: CallContext, action: IncidentAction, summary: RedactedText
    ) -> Receipt: ...

    async def add_report(
        self, context: CallContext, action: ReportAction, note: RedactedText
    ) -> Receipt: ...
