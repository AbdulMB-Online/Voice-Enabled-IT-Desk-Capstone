"""What one run could not keep, so that an incomplete history is never taken for a whole one."""

from collections import Counter
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict

Storage = Literal["memory", "postgres"]


class RunHistory(BaseModel):
    """What the run folder says about the run's history."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: str  # the run's records in the database belong to it
    storage: Storage
    finished: bool
    complete: bool
    lost: dict[str, int]
    notes: tuple[str, ...]
    to_finish: tuple[str, ...] = ()  # gaps that running it again with --recover can close


class PersistenceReport:
    """Told about every operation of a store. It satisfies Persistence and its listener."""

    def __init__(self, storage: Storage, held: RunHistory | None = None) -> None:
        """With what an interrupted run left behind, this goes on with that run."""
        self.storage = storage
        self.run_id = held.run_id if held is not None else uuid4().hex
        self._lost: Counter[str] = Counter(held.lost if held is not None else {})
        self._notes: list[str] = list(held.notes) if held is not None else []
        self._to_finish: list[str] = []  # found out again by each recovery, so not from `held`
        self._keeping = True
        if held is None:
            return
        if not held.finished:
            self.note("the run was cut short, so what it was doing then may be missing")
        if held.storage != storage:
            self.note(f"the records from before a recovery are in {held.storage}")

    @property
    def keeping(self) -> bool:
        return self._keeping

    def answered(self) -> None:
        self._keeping = True

    def failed(self, lost: str | None) -> None:
        self._keeping = False
        if lost is not None:
            self._lost[lost] += 1

    def note(self, reason: str) -> None:
        """Another reason why the history is incomplete."""
        if reason not in self._notes:
            self._notes.append(reason)

    def left_to_finish(self, reason: str) -> None:
        """A gap that is not a loss: a recovery can still close it."""
        self._to_finish.append(reason)

    def history(self, *, finished: bool) -> RunHistory:
        return RunHistory(
            run_id=self.run_id,
            storage=self.storage,
            finished=finished,
            complete=finished and not (self._lost or self._notes or self._to_finish),
            lost=dict(sorted(self._lost.items())),
            notes=tuple(self._notes),
            to_finish=tuple(self._to_finish),
        )
