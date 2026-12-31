"""The run's traces as JSON Lines, one event to a line."""

from collections.abc import Iterable, Iterator
from pathlib import Path
from types import TracebackType
from typing import Self, TextIO

from pydantic import ValidationError

from deskagent.adapters.files.atomic import replace_text
from deskagent.contracts import TraceEvent
from deskagent.ports import PersistenceListener, StoreUnavailable, TraceMirror, TraceSink


class TraceFile:
    """Writes each event as it happens, so a crash keeps what came before it.

    Requests are made before a new run has its folder. Those events wait until `start`.

    A mirror is shown each event once the file holds it, with its place in the file counted
    from 0. A recovered run's mirror is first shown what the file already held.
    """

    def __init__(
        self,
        kept: TraceSink,
        persistence: PersistenceListener,
        mirror: TraceMirror | None = None,
    ) -> None:
        self._kept = kept
        self._persistence = persistence
        self._mirror = mirror
        self._waiting: list[TraceEvent] = []
        self._file: TextIO | None = None
        self._lines = 0  # in the file, so also the place of the next event

    async def record(self, event: TraceEvent) -> None:
        await self._kept.record(event)
        if self._file is None:
            self._waiting.append(event)
        else:
            self._append(event)

    def start(self, path: Path) -> None:
        """Goes on after the last whole line of a run that was cut short."""
        try:
            drop_half_a_line(path)
            held = _whole_lines(path)
            self._file = path.open("a", encoding="utf-8")
        except OSError:
            raise StoreUnavailable from None
        self._lines = len(held)
        if self._mirror is not None:
            for position, event in _readable(held):
                self._mirror.placed(position, event)
        waiting, self._waiting = self._waiting, []
        for event in waiting:
            self._append(event)

    def _append(self, event: TraceEvent) -> None:
        assert self._file is not None
        try:
            self._file.write(event.model_dump_json() + "\n")
            self._file.flush()
        except OSError:
            self._persistence.failed("trace")
            raise StoreUnavailable from None
        self._persistence.answered()
        position, self._lines = self._lines, self._lines + 1
        if self._mirror is not None:
            self._mirror.placed(position, event)

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        if self._file is not None:
            self._file.close()


def write_traces(path: Path, events: Iterable[TraceEvent]) -> None:
    """All of them at once, from a store that holds them. Raises StoreUnavailable."""
    try:
        replace_text(path, "".join(event.model_dump_json() + "\n" for event in events))
    except OSError:
        raise StoreUnavailable from None


def placed_events(path: Path) -> Iterator[tuple[int, TraceEvent]]:
    """Each event of a trace file with its place, counted from 0. Raises StoreUnavailable.

    A line that cannot be read keeps its place, so what follows it keeps its own. A last line
    that was cut short has no place yet.
    """
    try:
        held = _whole_lines(path)
    except OSError:
        raise StoreUnavailable from None
    yield from _readable(held)


def _whole_lines(path: Path) -> list[bytes]:
    if not path.exists():
        return []
    with path.open("rb") as file:
        return file.read().split(b"\n")[:-1]


def _readable(lines: list[bytes]) -> Iterator[tuple[int, TraceEvent]]:
    for position, line in enumerate(lines):
        try:
            yield position, TraceEvent.model_validate_json(line)
        except ValidationError:
            continue


def drop_half_a_line(path: Path) -> None:
    if not path.exists():
        return
    with path.open("rb+") as file:
        file.truncate(file.read().rfind(b"\n") + 1)
