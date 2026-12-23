"""Every store, so the composition root can swap them together."""

from dataclasses import dataclass

from deskagent.ports.graph import GraphReader, GraphWriter
from deskagent.ports.journal import WriteJournal
from deskagent.ports.records import RecordsReader, RecordsWriter
from deskagent.ports.traces import TraceReader, TraceSink


@dataclass(frozen=True)
class StorePorts:
    graph: GraphReader
    graph_writes: GraphWriter
    records: RecordsReader
    record_writes: RecordsWriter
    journal: WriteJournal
    traces: TraceSink
    trace_reads: TraceReader
