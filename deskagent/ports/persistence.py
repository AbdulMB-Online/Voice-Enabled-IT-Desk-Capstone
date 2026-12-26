"""Whether the desk can keep a history of what it does right now.

Private records are read and written only while it can (VOI-9).
"""

from typing import Protocol


class Persistence(Protocol):
    @property
    def keeping(self) -> bool: ...


class PersistenceListener(Protocol):
    """What a store tells about each operation."""

    def answered(self) -> None: ...

    def failed(self, lost: str | None) -> None:
        """What could not be kept, such as a step, or None for a read."""
        ...
