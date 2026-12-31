from pathlib import Path

import pytest
from support.gateway import STARTED

from deskagent.adapters.files import TraceFile, placed_events, write_traces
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


class Shown:
    """A mirror that keeps what it was shown."""

    def __init__(self) -> None:
        self.placed_at: list[tuple[int, TraceEvent]] = []

    def placed(self, position: int, event: TraceEvent) -> None:
        self.placed_at.append((position, event))


def mirrored(shown: Shown) -> TraceFile:
    return TraceFile(MemoryStores().ports().traces, PersistenceReport("memory"), shown)


async def test_trace_file_shows_its_mirror_each_event_with_its_place_in_the_file(
    tmp_path: Path,
) -> None:
    shown = Shown()
    with mirrored(shown) as traces:
        traces.start(tmp_path / "traces.jsonl")
        await traces.record(ONE)
        await traces.record(ONE)
        await traces.record(TWO)

    assert shown.placed_at == [(0, ONE), (1, ONE), (2, TWO)]


async def test_trace_file_shows_its_mirror_nothing_before_the_file_holds_it(
    tmp_path: Path,
) -> None:
    shown = Shown()
    with mirrored(shown) as traces:
        await traces.record(ONE)

        assert shown.placed_at == []


async def test_trace_file_shows_its_mirror_what_was_recorded_before_there_was_a_folder(
    tmp_path: Path,
) -> None:
    shown = Shown()
    with mirrored(shown) as traces:
        await traces.record(ONE)
        traces.start(tmp_path / "traces.jsonl")
        await traces.record(TWO)

    assert shown.placed_at == [(0, ONE), (1, TWO)]


async def test_trace_file_of_a_recovered_run_shows_its_mirror_what_the_file_already_held(
    tmp_path: Path,
) -> None:
    path = tmp_path / "traces.jsonl"
    path.write_text(ONE.model_dump_json() + "\n" + TWO.model_dump_json() + "\n", "utf-8")
    shown = Shown()

    with mirrored(shown) as traces:
        traces.start(path)

    assert shown.placed_at == [(0, ONE), (1, TWO)]


async def test_trace_file_of_a_recovered_run_places_new_events_after_the_old(
    tmp_path: Path,
) -> None:
    path = tmp_path / "traces.jsonl"
    path.write_text(ONE.model_dump_json() + "\n" + TWO.model_dump_json()[:20], "utf-8")
    shown = Shown()

    with mirrored(shown) as traces:
        await traces.record(TWO)
        traces.start(path)
        await traces.record(ONE)

    assert shown.placed_at == [(0, ONE), (1, TWO), (2, ONE)]


async def test_trace_file_does_not_show_its_mirror_an_event_it_could_not_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    shown = Shown()
    with mirrored(shown) as traces:
        monkeypatch.setattr(Path, "open", lambda *_, **__: FullDisk())
        traces.start(tmp_path / "traces.jsonl")
        with pytest.raises(StoreUnavailable):
            await traces.record(ONE)

    assert shown.placed_at == []


def test_placed_events_gives_each_event_of_a_trace_file_with_its_place(tmp_path: Path) -> None:
    write_traces(tmp_path / "traces.jsonl", [ONE, TWO, ONE])

    assert list(placed_events(tmp_path / "traces.jsonl")) == [(0, ONE), (1, TWO), (2, ONE)]


def test_placed_events_keeps_the_place_of_what_follows_a_line_it_cannot_read(
    tmp_path: Path,
) -> None:
    path = tmp_path / "traces.jsonl"
    path.write_text(f"{ONE.model_dump_json()}\nnot an event\n{TWO.model_dump_json()}\n", "utf-8")

    assert list(placed_events(path)) == [(0, ONE), (2, TWO)]


def test_placed_events_leaves_out_a_last_line_that_was_cut_short(tmp_path: Path) -> None:
    path = tmp_path / "traces.jsonl"
    path.write_text(ONE.model_dump_json() + "\n" + TWO.model_dump_json(), "utf-8")

    assert list(placed_events(path)) == [(0, ONE)]


def test_placed_events_of_a_run_without_a_trace_file_are_none(tmp_path: Path) -> None:
    assert list(placed_events(tmp_path / "traces.jsonl")) == []
