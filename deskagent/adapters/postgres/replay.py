"""Adds to the database what it missed. Decisions: docs/adr/VOI-11-degraded-paths.md."""

import logging

from deskagent.adapters.postgres.database import StatementRefused
from deskagent.adapters.postgres.records import PostgresRecords
from deskagent.adapters.postgres.traces import PostgresTraceSink
from deskagent.ports import (
    MissedCall,
    MissedEntry,
    MissedHistory,
    MissedSignal,
    MissedStep,
    StoreConflict,
)

_logger = logging.getLogger(__name__)


class Replay:
    """Every entry is safe to add again, so one that stopped halfway simply starts over."""

    def __init__(
        self, missed: MissedHistory, records: PostgresRecords, traces: PostgresTraceSink
    ) -> None:
        self._missed = missed
        self._records = records
        self._traces = traces

    async def run(self) -> int:
        """How many could not be added. Unless that is none, all of them are still saved.

        Raises StoreUnavailable, with all of them still saved, when the database is down.
        """
        entries, left = self._missed.entries()
        for entry in entries:
            try:
                await self._add(entry)
            except (StoreConflict, StatementRefused):
                _logger.error("the database refused a missed %s", entry.kind)
                left += 1
        if not left:
            self._missed.clear()
        return left

    async def _add(self, entry: MissedEntry) -> None:
        if isinstance(entry, MissedStep):
            await self._records.append_step(entry.call_id, entry.step)
        elif isinstance(entry, MissedCall):
            await self._records.save_call(entry.record)
        elif isinstance(entry, MissedSignal):
            await self._records.add_signal(entry.signal)
        else:
            await self._traces.add(entry.event_id, entry.event)
