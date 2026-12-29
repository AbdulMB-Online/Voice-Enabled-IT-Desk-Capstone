"""Records each call's fault and compares it with other calls' (VOI-25).

It only advises the desk lead. It runs once a call is closed, reads and writes nothing in the
service, and nothing a call decides reads what it keeps.
"""

import asyncio
import logging
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Protocol

from deskagent.contracts import (
    CallFacts,
    CallId,
    CallInfo,
    IncidentSignal,
    RedactedText,
    ServiceId,
    SiteId,
)
from deskagent.domain.call.report import NeedResult
from deskagent.domain.signals.possible import as_one, possible_incidents, signals_of
from deskagent.domain.signals.reports import FaultReport, fault_reports
from deskagent.ports import PortError, PossibleIncidentList, RecordsReader, RecordsWriter

_logger = logging.getLogger(__name__)

Fault = tuple[ServiceId, SiteId, str]


class SymptomCodes(Protocol):
    async def code(self, call_id: CallId, symptom: RedactedText) -> str | None:
        """None when the symptom cannot be compared with another."""
        ...


class CallSignals:
    def __init__(
        self,
        *,
        sorter: SymptomCodes,
        reader: RecordsReader,
        writer: RecordsWriter,
        found: PossibleIncidentList,
        window: timedelta,
        minimum: int,
    ) -> None:
        self._sorter = sorter
        self._reader = reader
        self._writer = writer
        self._found = found
        self._window = window
        self._minimum = minimum
        self._seen: set[Fault] = set()
        # Two calls about one fault must not compare at once, or the older answer could be kept.
        self._comparing = asyncio.Lock()

    async def note(
        self,
        info: CallInfo,
        facts: CallFacts | None,
        results: Sequence[tuple[int | None, NeedResult]],
    ) -> None:
        """Raises nothing: the call already has its result, and this is only advice."""
        if facts is None:
            return
        for fault, signals in (await self._sorted(info, facts, results)).items():
            try:
                self._seen.add(fault)
                await self._writer.add_signal(as_one(signals))
                await self._compare(fault)
            except Exception as error:  # noqa: BLE001
                _log_failure(error, info.call_id)

    async def _sorted(
        self,
        info: CallInfo,
        facts: CallFacts,
        results: Sequence[tuple[int | None, NeedResult]],
    ) -> dict[Fault, list[IncidentSignal]]:
        """The call's signals by fault, leaving out what could not be sorted."""
        found: dict[Fault, list[IncidentSignal]] = {}
        for report in fault_reports(facts, results):
            try:
                code = await self._sorter.code(info.call_id, report.symptom)
            except Exception as error:  # noqa: BLE001
                _log_failure(error, info.call_id)
                continue
            if code is not None:
                fault = (report.service_id, report.site_id, code)
                found.setdefault(fault, []).append(_signal(info, report, code))
        return found

    async def refresh(self) -> None:
        """For signals a database took only later."""
        for fault in sorted(self._seen):
            try:
                await self._compare(fault)
            except PortError as error:
                _log_failure(error, None)

    async def _compare(self, fault: Fault) -> None:
        async with self._comparing:
            stored = await self._reader.signals(*fault, datetime.min, datetime.max)
            # Without a database a restart empties the store, but not the list on the disk.
            known = {each.call_id: each for each in (*self._listed(fault), *stored)}
            groups = possible_incidents(tuple(known.values()), self._window, self._minimum)
            self._found.replace(*fault, groups)

    def _listed(self, fault: Fault) -> tuple[IncidentSignal, ...]:
        return tuple(
            signal
            for group in self._found.all()
            if (group.service_id, group.site_id, group.symptom_code) == fault
            for signal in signals_of(group)
        )


def _signal(info: CallInfo, report: FaultReport, code: str) -> IncidentSignal:
    return IncidentSignal(
        call_id=info.call_id,
        started_at=info.started_at,
        service_id=report.service_id,
        site_id=report.site_id,
        symptom_code=code,
        affected_count=report.affected_count,
        reference=report.reference,
    )


def _log_failure(error: Exception, call_id: CallId | None) -> None:
    """Only the kind of error, because its message could hold what the caller said."""
    _logger.warning(
        "could not compare a fault across calls: %s",
        type(error).__name__,
        extra={"call_id": call_id},
    )
