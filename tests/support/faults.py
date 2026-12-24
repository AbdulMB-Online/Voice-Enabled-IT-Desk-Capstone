"""A port that fails on chosen calls, and otherwise passes them on."""

from collections.abc import Awaitable, Callable
from typing import Any

PASS = None


class Faulty:
    """Each call to a named method takes the next fault. A fault is raised, and nothing is done."""

    def __init__(self, port: object, **faults: list[Exception | None]) -> None:
        self._port = port
        self._faults = faults
        self.calls: list[str] = []

    def __getattr__(self, name: str) -> Callable[..., Awaitable[Any]]:
        inner = getattr(self._port, name)

        async def call(*args: Any, **kwargs: Any) -> Any:
            self.calls.append(name)
            queued = self._faults.get(name)
            fault = queued.pop(0) if queued else PASS
            if fault is not None:
                raise fault
            return await inner(*args, **kwargs)

        return call
