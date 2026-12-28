"""One small JSON file per call. A reader sees the old text or the new one, never half of it."""

import hashlib
import os
from collections.abc import Iterator
from pathlib import Path
from typing import TypeVar
from urllib.parse import quote

from pydantic import TypeAdapter, ValidationError

from deskagent.ports import StoreUnavailable

ValueT = TypeVar("ValueT")
_NAME_LENGTH = 60


def replace_text(path: Path, text: str) -> None:
    """Raises OSError. The folder is never made here, so one that is gone is noticed."""
    unfinished = path.with_name(f"{path.name}.tmp")
    with unfinished.open("w", encoding="utf-8") as file:
        file.write(text)
        file.flush()
        os.fsync(file.fileno())
    os.replace(unfinished, path)
    keep_names(path.parent)


def keep_names(folder: Path) -> None:
    """Without this a crash of the machine could lose a new file's name, and so the file."""
    opened = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(opened)
    finally:
        os.close(opened)


class CallFiles:
    """The files block for a few milliseconds, so two changes to one call cannot interleave."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder

    def read(self, call_id: str, shape: TypeAdapter[ValueT]) -> ValueT | None:
        path = self._path(call_id)
        if not self._folder.is_dir():
            raise StoreUnavailable
        return self._load(path, shape) if path.exists() else None

    def read_all(self, shape: TypeAdapter[ValueT]) -> Iterator[ValueT]:
        if not self._folder.is_dir():
            raise StoreUnavailable
        for path in sorted(self._folder.glob("*.json")):
            yield self._load(path, shape)

    def write(self, call_id: str, shape: TypeAdapter[ValueT], value: ValueT) -> None:
        try:
            replace_text(self._path(call_id), shape.dump_json(value, indent=1).decode())
        except OSError:
            raise StoreUnavailable from None

    def _path(self, call_id: str) -> Path:
        """The hash keeps apart IDs that differ only in case, or after they are cut short."""
        name = quote(call_id, safe="").replace(".", "%2E")[:_NAME_LENGTH]
        return self._folder / f"{name}-{hashlib.sha256(call_id.encode()).hexdigest()[:12]}.json"

    def _load(self, path: Path, shape: TypeAdapter[ValueT]) -> ValueT:
        try:
            return shape.validate_json(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValidationError):
            raise StoreUnavailable from None
