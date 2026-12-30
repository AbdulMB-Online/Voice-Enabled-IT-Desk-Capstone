"""The incident emails, in one file of the run folder."""

from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from deskagent.adapters.files.atomic import replace_text
from deskagent.adapters.memory.outbox import MemoryOutbox
from deskagent.ports import IncidentEmail, RunFolderError, StoreUnavailable

_SHAPE = TypeAdapter(tuple[IncidentEmail, ...])


class FileOutbox:
    """Written whole at each change, so one that could not be written is in the next."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._known = MemoryOutbox(_read(path))

    async def add(self, email: IncidentEmail) -> None:
        await self._known.add(email)
        await self._write()

    async def update(self, email: IncidentEmail) -> None:
        await self._known.update(email)
        await self._write()

    async def all(self) -> tuple[IncidentEmail, ...]:
        return await self._known.all()

    async def _write(self) -> None:
        try:
            replace_text(self._path, _SHAPE.dump_json(await self.all(), indent=1).decode() + "\n")
        except OSError:
            raise StoreUnavailable from None


def _read(path: Path) -> tuple[IncidentEmail, ...]:
    if not path.exists():
        return ()
    try:
        return _SHAPE.validate_json(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValidationError):
        raise RunFolderError("the list of incident emails cannot be read") from None
