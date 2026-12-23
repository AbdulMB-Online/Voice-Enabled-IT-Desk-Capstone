from datetime import datetime

from deskagent.adapters.memory.outage import Outage
from deskagent.contracts import (
    CallId,
    CallRecord,
    CallSteps,
    IncidentSignal,
    ResolutionStep,
    ServiceId,
    SiteId,
)
from deskagent.ports import StoreConflict


class MemoryRecords:
    def __init__(self, outage: Outage) -> None:
        self._outage = outage
        self._calls: dict[CallId, CallRecord] = {}
        self._steps: dict[CallId, dict[int, ResolutionStep]] = {}
        self._signals: dict[tuple[CallId, ServiceId, SiteId, str], IncidentSignal] = {}

    async def append_step(self, call_id: CallId, step: ResolutionStep) -> None:
        self._outage.check()
        if self._steps.setdefault(call_id, {}).setdefault(step.seq, step) != step:
            raise StoreConflict

    async def save_call(self, record: CallRecord) -> None:
        self._outage.check()
        self._calls[record.call_id] = record

    async def add_signal(self, signal: IncidentSignal) -> None:
        self._outage.check()
        key = (signal.call_id, signal.service_id, signal.site_id, signal.symptom_code)
        self._signals[key] = signal

    async def call(self, call_id: CallId) -> CallRecord | None:
        self._outage.check()
        return self._calls.get(call_id)

    async def steps_for(self, call_id: CallId) -> tuple[ResolutionStep, ...]:
        self._outage.check()
        return self._steps_of(call_id)

    async def steps_for_reference(self, reference: str) -> tuple[CallSteps, ...]:
        self._outage.check()
        return tuple(
            CallSteps(call_id=record.call_id, steps=self._steps_of(record.call_id))
            for record in self._oldest_first()
            if reference in record.references
        )

    async def similar_cases(
        self, service_id: ServiceId, symptom_code: str, device_image: str, limit: int
    ) -> tuple[CallRecord, ...]:
        self._outage.check()
        wanted = (service_id, symptom_code, device_image)
        found = [
            record
            for record in reversed(self._oldest_first())
            if (
                record.signature.service_id,
                record.signature.symptom_code,
                record.signature.device_image,
            )
            == wanted
        ]
        return tuple(found[:limit])

    async def signals(
        self,
        service_id: ServiceId,
        site_id: SiteId,
        symptom_code: str,
        since: datetime,
        until: datetime,
    ) -> tuple[IncidentSignal, ...]:
        self._outage.check()
        wanted = (service_id, site_id, symptom_code)
        return tuple(
            signal
            for signal in self._signals.values()
            if (signal.service_id, signal.site_id, signal.symptom_code) == wanted
            and since <= signal.started_at <= until
        )

    def _steps_of(self, call_id: CallId) -> tuple[ResolutionStep, ...]:
        steps = self._steps.get(call_id, {})
        return tuple(steps[seq] for seq in sorted(steps))

    def _oldest_first(self) -> list[CallRecord]:
        return sorted(self._calls.values(), key=lambda record: record.started_at)
