"""Builds the in-memory stores together."""

from deskagent.adapters.memory.graph import MemoryGraph
from deskagent.adapters.memory.journal import MemoryJournal
from deskagent.adapters.memory.outage import Outage
from deskagent.adapters.memory.records import MemoryRecords
from deskagent.adapters.memory.traces import MemoryTraces
from deskagent.ports import StorePorts


class MemoryStores:
    def __init__(self) -> None:
        self._outage = Outage()
        self._graph = MemoryGraph(self._outage)
        self._records = MemoryRecords(self._outage)
        self._journal = MemoryJournal(self._outage)
        self._traces = MemoryTraces(self._outage)

    def ports(self) -> StorePorts:
        return StorePorts(
            graph=self._graph,
            graph_writes=self._graph,
            records=self._records,
            record_writes=self._records,
            journal=self._journal,
            traces=self._traces,
            trace_reads=self._traces,
        )

    def go_down(self) -> None:
        self._outage.down = True

    def come_back(self) -> None:
        self._outage.down = False
