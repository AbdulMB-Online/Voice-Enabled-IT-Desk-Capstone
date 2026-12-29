"""Stores that live in memory and are gone when the process ends."""

from deskagent.adapters.memory.checkpoints import MemoryCheckpoints
from deskagent.adapters.memory.outbox import MemoryOutbox
from deskagent.adapters.memory.possible_incidents import MemoryPossibleIncidents
from deskagent.adapters.memory.stores import MemoryStores
from deskagent.adapters.memory.unconfirmed import MemoryUnconfirmed

__all__ = [
    "MemoryCheckpoints",
    "MemoryOutbox",
    "MemoryPossibleIncidents",
    "MemoryStores",
    "MemoryUnconfirmed",
]
