"""The run's traces as JSON Lines, one event to a line."""

from collections.abc import Iterable
from pathlib import Path
from types import TracebackType
from typing import Self, TextIO

from deskagent.adapters.files.atomic import replace_text
from deskagent.contracts import TraceEvent
from deskagent.ports import PersistenceListener, StoreUnavailable, TraceSink


class TraceFile:
    """Writes each event as it happens, so a crash keeps what came before it.

    Requests are made before a new run has its folder. Those events wait until `start`.
    """

    def __init__(self, kept: TraceSink, persistence: PersistenceListener) -> None:
        self._kept = kept
        self._persistence = persistence
        self._waiting: list[TraceEvent] = []
        self._file: TextIO | None = None

    async def record(self, event: TraceEvent) -> None:
        await self._kept.record(event)
        if self._file is None:
            self._waiting.append(event)
        else:
            self._append(event)

    def start(self, path: Path) -> None:
        """Goes on after the last whole line of a run that was cut short."""
        try:
            _drop_half_a_line(path)
            self._file = path.open("a", encoding="utf-8")
        except OSError:
            raise StoreUnavailable from None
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


def _drop_half_a_line(path: Path) -> None:
    if not path.exists():
        return
    with path.open("rb+") as file:
        file.truncate(file.read().rfind(b"\n") + 1)
