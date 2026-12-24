"""Stores that live in memory and are gone when the process ends."""

from deskagent.adapters.memory.checkpoints import MemoryCheckpoints
from deskagent.adapters.memory.stores import MemoryStores

__all__ = ["MemoryCheckpoints", "MemoryStores"]
