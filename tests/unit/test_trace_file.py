from pathlib import Path

import pytest
from support.gateway import STARTED

from deskagent.adapters.files import TraceFile, write_traces
from deskagent.adapters.memory import MemoryStores
from deskagent.contracts import Agent, CallId, GuardTrace, TraceEvent
from deskagent.observability.persistence_report import PersistenceReport
from deskagent.ports import StoreUnavailable


def event(call: str) -> TraceEvent:
    return TraceEvent(
        call_id=CallId(call),
        client=Agent.TRIAGE,
        at=STARTED,
        detail=GuardTrace(guard="speak", reason="unknown_number"),
    )


ONE, TWO = event("CALL-1"), event("CALL-2")


def trace_file(persistence: PersistenceReport | None = None) -> TraceFile:
    return TraceFile(MemoryStores().ports().traces, persistence or PersistenceReport("memory"))


def written(path: Path) -> list[TraceEvent]:
    lines = path.read_text("utf-8").splitlines()
    return [TraceEvent.model_validate_json(line) for line in lines]


async def test_trace_file_holds_an_event_as_soon_as_it_is_recorded(tmp_path: Path) -> None:
    with trace_file() as traces:
        traces.start(tmp_path / "traces.jsonl")
        await traces.record(ONE)

        assert written(tmp_path / "traces.jsonl") == [ONE]


async def test_trace_file_keeps_what_was_recorded_before_there_was_a_folder(
    tmp_path: Path,
) -> None:
    with trace_file() as traces:
        await traces.record(ONE)
        traces.start(tmp_path / "traces.jsonl")
        await traces.record(TWO)

    assert written(tmp_path / "traces.jsonl") == [ONE, TWO]


async def test_trace_file_also_keeps_each_event_in_the_store() -> None:
    stores = MemoryStores().ports()

    with TraceFile(stores.traces, PersistenceReport("memory")) as traces:
        await traces.record(ONE)

    assert await stores.trace_reads.all_events() == (ONE,)


async def test_trace_file_of_a_recovered_run_goes_on_after_the_last_whole_line(
    tmp_path: Path,
) -> None:
    path = tmp_path / "traces.jsonl"
    path.write_text(ONE.model_dump_json() + "\n" + TWO.model_dump_json()[:20], "utf-8")

    with trace_file() as traces:
        traces.start(path)
        await traces.record(TWO)

    assert written(path) == [ONE, TWO]


def test_trace_file_without_a_folder_cannot_start(tmp_path: Path) -> None:
    with trace_file() as traces, pytest.raises(StoreUnavailable):
        traces.start(tmp_path / "missing" / "traces.jsonl")


class FullDisk:
    def write(self, _: str) -> int:
        raise OSError("no space left on device")

    def close(self) -> None: ...


async def test_trace_file_that_cannot_be_written_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    persistence = PersistenceReport("memory")
    with trace_file(persistence) as traces:
        monkeypatch.setattr(Path, "open", lambda *_, **__: FullDisk())
        traces.start(tmp_path / "traces.jsonl")
        with pytest.raises(StoreUnavailable):
            await traces.record(ONE)

    history = persistence.history(finished=True)
    assert (persistence.keeping, history.lost) == (False, {"trace": 1})


async def test_trace_file_that_can_be_written_again_is_kept_again(tmp_path: Path) -> None:
    persistence = PersistenceReport("memory")
    persistence.failed("trace")
    with trace_file(persistence) as traces:
        traces.start(tmp_path / "traces.jsonl")
        await traces.record(ONE)

    assert persistence.keeping is True


def test_traces_are_exported_in_the_order_given(tmp_path: Path) -> None:
    write_traces(tmp_path / "traces.jsonl", [TWO, ONE])

    assert written(tmp_path / "traces.jsonl") == [TWO, ONE]


def test_traces_that_cannot_be_exported_are_reported(tmp_path: Path) -> None:
    with pytest.raises(StoreUnavailable):
        write_traces(tmp_path / "missing" / "traces.jsonl", [ONE])
