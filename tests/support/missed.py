"""Missed history that is only kept in memory."""

from deskagent.ports import MissedEntry


class MissedInMemory:
    def __init__(self) -> None:
        self.full = False
        self._entries: list[MissedEntry] = []

    def save(self, entry: MissedEntry) -> bool:
        if self.full:
            return False
        self._entries.append(entry)
        return True

    def entries(self) -> tuple[tuple[MissedEntry, ...], int]:
        return tuple(self._entries), 0

    def clear(self) -> None:
        self._entries.clear()
