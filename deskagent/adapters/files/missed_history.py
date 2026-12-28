"""What the database missed, as JSON Lines in the run folder, one entry to a line."""

import os
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from deskagent.adapters.files.atomic import keep_names
from deskagent.adapters.files.trace_file import drop_half_a_line
from deskagent.ports import MissedEntry, StoreUnavailable

_SHAPE: TypeAdapter[MissedEntry] = TypeAdapter(MissedEntry)


class MissedHistoryFile:
    """There is a file only while something is missing from the database.

    Requests are made before a new run has its folder. What was missed then waits until `start`.
    """

    def __init__(self) -> None:
        self._path: Path | None = None
        self._waiting: list[MissedEntry] = []
        self._may_end_in_half_a_line = True
        self._name_kept = False

    def start(self, path: Path) -> None:
        """Goes on after the last whole line of a run that was cut short."""
        self._path = path
        waiting, self._waiting = self._waiting, []
        for entry in waiting:
            if not self.save(entry):
                raise StoreUnavailable

    def save(self, entry: MissedEntry) -> bool:
        """True only once it is on the disk. history.json is too, and would count on it."""
        if self._path is None:
            self._waiting.append(entry)
            return True
        try:
            if self._may_end_in_half_a_line:
                drop_half_a_line(self._path)
            self._may_end_in_half_a_line = True
            with self._path.open("a", encoding="utf-8") as file:
                file.write(_SHAPE.dump_json(entry).decode() + "\n")
                file.flush()
                os.fsync(file.fileno())
            if not self._name_kept:
                keep_names(self._path.parent)
                self._name_kept = True
        except OSError:
            return False
        self._may_end_in_half_a_line = False
        return True

    def entries(self) -> tuple[tuple[MissedEntry, ...], int]:
        if self._path is None or not self._path.exists():
            return (), 0
        try:
            if self._may_end_in_half_a_line:
                drop_half_a_line(self._path)
            lines = self._path.read_bytes().splitlines()
        except OSError:
            raise StoreUnavailable from None
        read = [_read(line) for line in lines]
        entries = tuple(entry for entry in read if entry is not None)
        return entries, len(read) - len(entries)

    def clear(self) -> None:
        if self._path is None:
            return
        try:
            self._path.unlink(missing_ok=True)
            self._name_kept = False
        except OSError:
            raise StoreUnavailable from None


def _read(line: bytes) -> MissedEntry | None:
    try:
        return _SHAPE.validate_json(line)
    except ValidationError:
        return None
