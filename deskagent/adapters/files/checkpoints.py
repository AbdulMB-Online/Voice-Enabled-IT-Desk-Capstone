from pydantic import TypeAdapter

from deskagent.adapters.files.atomic import CallFiles
from deskagent.adapters.memory.checkpoints import begun, closed, redrafted, settled
from deskagent.contracts import CallCheckpoint, CallId, SubmissionEntry

_SHAPE = TypeAdapter(CallCheckpoint)


class FileCheckpoints:
    def __init__(self, files: CallFiles) -> None:
        self._files = files

    async def begin(self, call_id: CallId) -> None:
        self._keep(begun(self._held(call_id), call_id))

    async def settle(self, call_id: CallId, entry: SubmissionEntry) -> None:
        self._keep(settled(self._held(call_id), entry))

    async def redraft(self, call_id: CallId, note: str) -> None:
        self._keep(redrafted(self._held(call_id), note))

    async def close(self, call_id: CallId) -> None:
        self._keep(closed(self._held(call_id)))

    async def all(self) -> tuple[CallCheckpoint, ...]:
        return tuple(self._files.read_all(_SHAPE))

    def _held(self, call_id: CallId) -> CallCheckpoint | None:
        return self._files.read(call_id, _SHAPE)

    def _keep(self, checkpoint: CallCheckpoint) -> None:
        self._files.write(checkpoint.call_id, _SHAPE, checkpoint)
