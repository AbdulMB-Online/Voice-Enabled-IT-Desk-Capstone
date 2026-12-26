"""What a contract test needs from the stores. The one for PostgreSQL is in support/postgres.py."""

import shutil
from dataclasses import replace
from pathlib import Path
from typing import Protocol

from deskagent.adapters.files import create_run
from deskagent.adapters.memory import MemoryCheckpoints, MemoryStores
from deskagent.contracts import RunInfo
from deskagent.ports import Checkpoints, StorePorts

INFO = RunInfo(service_url="http://127.0.0.1:8770/", mode="offline", stand_ins=())


class StoreHarness(Protocol):
    ports: StorePorts

    def go_down(self) -> None: ...


class MemoryHarness:
    def __init__(self) -> None:
        self._stores = MemoryStores()
        self.ports = self._stores.ports()

    def go_down(self) -> None:
        self._stores.go_down()


class FileJournalHarness:
    """The journal of a run folder, with the other stores in memory."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder / "run"
        journal = create_run(self._folder, INFO).journal
        self.ports = replace(MemoryStores().ports(), journal=journal)

    def go_down(self) -> None:
        shutil.rmtree(self._folder)


class CheckpointHarness(Protocol):
    port: Checkpoints

    def go_down(self) -> None: ...


class MemoryCheckpointHarness:
    def __init__(self, _: Path) -> None:
        self._kept = MemoryCheckpoints()
        self.port = self._kept

    def go_down(self) -> None:
        self._kept.outage.down = True


class FileCheckpointHarness:
    def __init__(self, folder: Path) -> None:
        self._folder = folder / "run"
        self.port = create_run(self._folder, INFO).checkpoints

    def go_down(self) -> None:
        shutil.rmtree(self._folder)
