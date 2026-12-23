"""What a contract test needs from the stores. VOI-9 adds a harness for PostgreSQL."""

from typing import Protocol

from deskagent.adapters.memory import MemoryStores
from deskagent.ports import StorePorts


class StoreHarness(Protocol):
    ports: StorePorts

    def go_down(self) -> None: ...


class MemoryHarness:
    def __init__(self) -> None:
        self._stores = MemoryStores()
        self.ports = self._stores.ports()

    def go_down(self) -> None:
        self._stores.go_down()
