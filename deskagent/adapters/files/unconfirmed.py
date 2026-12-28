"""The handoffs a person has to check, in one file of the run folder."""

from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from deskagent.adapters.files.atomic import replace_text
from deskagent.adapters.memory.unconfirmed import MemoryUnconfirmed
from deskagent.contracts import CallId, QueueId
from deskagent.ports import RunFolderError, StoreUnavailable, UnconfirmedHandoff

_SHAPE = TypeAdapter(tuple[UnconfirmedHandoff, ...])


class FileUnconfirmed:
    """Written whole at each change, so one that could not be written is in the next."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._known = MemoryUnconfirmed(_read(path))

    async def add(self, handoff: UnconfirmedHandoff) -> None:
        await self._known.add(handoff)
        await self._write()

    async def clear(self, call_id: CallId, queue: QueueId) -> None:
        before = await self._known.all()
        await self._known.clear(call_id, queue)
        if await self._known.all() != before:
            await self._write()

    async def all(self) -> tuple[UnconfirmedHandoff, ...]:
        return await self._known.all()

    async def _write(self) -> None:
        try:
            replace_text(self._path, _SHAPE.dump_json(await self.all(), indent=1).decode() + "\n")
        except OSError:
            raise StoreUnavailable from None


def _read(path: Path) -> tuple[UnconfirmedHandoff, ...]:
    if not path.exists():
        return ()
    try:
        return _SHAPE.validate_json(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValidationError):
        raise RunFolderError("the list of unconfirmed handoffs cannot be read") from None
