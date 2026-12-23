"""What the desk remembers about its own calls. Reading and writing are separate."""

from datetime import datetime
from typing import Protocol

from deskagent.contracts import (
    CallId,
    CallRecord,
    CallSteps,
    IncidentSignal,
    ResolutionStep,
    ServiceId,
    SiteId,
)


class RecordsReader(Protocol):
    async def call(self, call_id: CallId) -> CallRecord | None: ...

    async def steps_for(self, call_id: CallId) -> tuple[ResolutionStep, ...]: ...

    async def steps_for_reference(self, reference: str) -> tuple[CallSteps, ...]:
        """The steps of every saved call that has this reference, oldest call first."""
        ...

    async def similar_cases(
        self, service_id: ServiceId, symptom_code: str, device_image: str, limit: int
    ) -> tuple[CallRecord, ...]:
        """The latest first."""
        ...

    async def signals(
        self,
        service_id: ServiceId,
        site_id: SiteId,
        symptom_code: str,
        since: datetime,
        until: datetime,
    ) -> tuple[IncidentSignal, ...]:
        """Signals between the two times, both included. Measure them from the call's start."""
        ...


class RecordsWriter(Protocol):
    async def append_step(self, call_id: CallId, step: ResolutionStep) -> None:
        """Raises StoreConflict when a different step already has this number."""
        ...

    async def save_call(self, record: CallRecord) -> None: ...

    async def add_signal(self, signal: IncidentSignal) -> None:
        """A call counts once for each service, site and symptom."""
        ...
