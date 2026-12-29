"""Call records, steps and incident signals, for one run."""

from datetime import datetime
from typing import Any

from deskagent.adapters.postgres.database import Connection, Database
from deskagent.contracts import (
    CallId,
    CallRecord,
    CallSteps,
    IncidentSignal,
    ResolutionStep,
    ServiceId,
    SiteId,
)
from deskagent.ports import MissedCall, MissedEntry, MissedSignal, MissedStep, StoreConflict

_SAVE_STEP = """
INSERT INTO resolution_step (run_id, call_id, seq, step) VALUES (%s, %s, %s, %s::jsonb)
ON CONFLICT DO NOTHING"""

_STEP = "SELECT step::text FROM resolution_step WHERE run_id = %s AND call_id = %s AND seq = %s"

_STEPS = "SELECT step::text FROM resolution_step WHERE run_id = %s AND call_id = %s ORDER BY seq"

_SAVE_CALL = """
INSERT INTO call_record
    (run_id, call_id, started_at, service_id, symptom_code, device_image, refs, record)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb)
ON CONFLICT (run_id, call_id) DO UPDATE SET
    started_at = excluded.started_at, service_id = excluded.service_id,
    symptom_code = excluded.symptom_code, device_image = excluded.device_image,
    refs = excluded.refs, record = excluded.record"""

_CALL = "SELECT record::text FROM call_record WHERE run_id = %s AND call_id = %s"

_STEPS_BY_REFERENCE = """
SELECT call.call_id, step.step::text
FROM call_record AS call
LEFT JOIN resolution_step AS step ON step.run_id = call.run_id AND step.call_id = call.call_id
WHERE call.run_id = %s AND %s = ANY (call.refs)
ORDER BY call.started_at, call.call_id, step.seq"""

_SIMILAR = """
SELECT record::text FROM call_record
WHERE run_id = %s AND service_id = %s AND symptom_code = %s AND device_image = %s
ORDER BY started_at DESC, call_id DESC LIMIT %s"""

_SAVE_SIGNAL = """
INSERT INTO incident_signal
    (run_id, call_id, service_id, site_id, symptom_code, started_at, signal)
VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb)
ON CONFLICT (run_id, service_id, site_id, symptom_code, call_id) DO UPDATE SET
    started_at = excluded.started_at, signal = excluded.signal"""

_SIGNALS = """
SELECT signal::text FROM incident_signal
WHERE run_id = %s AND service_id = %s AND site_id = %s AND symptom_code = %s
    AND started_at BETWEEN %s AND %s
ORDER BY started_at, call_id"""


class PostgresRecords:
    def __init__(self, database: Database, run_id: str) -> None:
        self._database = database
        self._run_id = run_id

    async def append_step(self, call_id: CallId, step: ResolutionStep) -> None:
        key = (self._run_id, call_id, step.seq)

        async def work(connection: Connection) -> None:
            saved = await connection.execute(_SAVE_STEP, (*key, step.model_dump_json()))
            if saved.rowcount:
                return
            held = await (await connection.execute(_STEP, key)).fetchone()
            if held is None or ResolutionStep.model_validate_json(held[0]) != step:
                raise StoreConflict

        await self._database.run("step", work, MissedStep(call_id=call_id, step=step))

    async def save_call(self, record: CallRecord) -> None:
        case = record.signature
        await self._save(
            "call_record",
            _SAVE_CALL,
            record.call_id,
            record.started_at,
            case.service_id,
            case.symptom_code,
            case.device_image,
            list(record.references),
            record.model_dump_json(),
            missed=MissedCall(record=record),
        )

    async def add_signal(self, signal: IncidentSignal) -> None:
        await self._save(
            "incident_signal",
            _SAVE_SIGNAL,
            signal.call_id,
            signal.service_id,
            signal.site_id,
            signal.symptom_code,
            signal.started_at,
            signal.model_dump_json(),
            missed=MissedSignal(signal=signal),
        )

    async def call(self, call_id: CallId) -> CallRecord | None:
        rows = await self._rows(_CALL, call_id)
        return CallRecord.model_validate_json(rows[0][0]) if rows else None

    async def steps_for(self, call_id: CallId) -> tuple[ResolutionStep, ...]:
        rows = await self._rows(_STEPS, call_id)
        return tuple(ResolutionStep.model_validate_json(step) for (step,) in rows)

    async def steps_for_reference(self, reference: str) -> tuple[CallSteps, ...]:
        steps: dict[CallId, list[ResolutionStep]] = {}
        for call_id, step in await self._rows(_STEPS_BY_REFERENCE, reference):
            of_the_call = steps.setdefault(CallId(call_id), [])
            if step is not None:
                of_the_call.append(ResolutionStep.model_validate_json(step))
        return tuple(CallSteps(call_id=call, steps=tuple(held)) for call, held in steps.items())

    async def similar_cases(
        self, service_id: ServiceId, symptom_code: str, device_image: str, limit: int
    ) -> tuple[CallRecord, ...]:
        rows = await self._rows(_SIMILAR, service_id, symptom_code, device_image, limit)
        return tuple(CallRecord.model_validate_json(record) for (record,) in rows)

    async def signals(
        self,
        service_id: ServiceId,
        site_id: SiteId,
        symptom_code: str,
        since: datetime,
        until: datetime,
    ) -> tuple[IncidentSignal, ...]:
        rows = await self._rows(_SIGNALS, service_id, site_id, symptom_code, since, until)
        return tuple(IncidentSignal.model_validate_json(signal) for (signal,) in rows)

    async def _save(
        self, keeps: str, statement: str, *values: object, missed: MissedEntry | None = None
    ) -> None:
        async def work(connection: Connection) -> None:
            await connection.execute(statement.encode(), (self._run_id, *values))

        await self._database.run(keeps, work, missed)

    async def _rows(self, query: str, *values: object) -> list[Any]:
        async def work(connection: Connection) -> list[Any]:
            found = await connection.execute(query.encode(), (self._run_id, *values))
            return await found.fetchall()

        return await self._database.run(None, work)
