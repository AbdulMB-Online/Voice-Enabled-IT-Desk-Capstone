"""When a chaos run breaks something, and the models and database it breaks.

Luck is worked out from the seed, the request and how often that request has been made, so one
request never moves another's and a seed breaks the same things every time.
"""

import hashlib
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

import psycopg

from deskagent.adapters.postgres.database import Connect, Connection
from deskagent.contracts import CallContext, Contract, ModelRole
from deskagent.ports import LLMPort, ModelUnavailable
from deskagent.ports.llm import ReplyT

# Whether this one breaks, given what names it.
Breaks = Callable[[str], bool]


class Outage:
    """Broken every time."""

    def __call__(self, key: str) -> bool:
        return True


class Sometimes:
    def __init__(self, seed: int, rate: float) -> None:
        self._seed = seed
        self._rate = rate
        self._asked: dict[str, int] = {}

    def __call__(self, key: str) -> bool:
        return self.luck(key) < self._rate

    def luck(self, key: str) -> float:
        """A number from 0 up to 1, new each time the same key is asked."""
        times = self._asked[key] = self._asked.get(key, 0) + 1
        digest = hashlib.sha256(f"{self._seed}|{key}|{times}".encode()).digest()
        return int.from_bytes(digest[:8], "big") / 2**64


class FaultyModels:
    """Every model of one role is unreachable when the chance says so."""

    def __init__(self, models: LLMPort, role: ModelRole, breaks: Breaks) -> None:
        self._models = models
        self._role = role
        self._breaks = breaks
        self.injected = 0

    async def complete(
        self,
        context: CallContext,
        role: ModelRole,
        prompt: str,
        data: Contract,
        reply: type[ReplyT],
    ) -> ReplyT:
        if role is self._role and self._breaks(f"{context.call_id} {reply.__name__}"):
            self.injected += 1
            raise ModelUnavailable
        return await self._models.complete(context, role, prompt, data, reply)


class FaultyDatabase:
    """Stands between the stores and PostgreSQL. Nothing breaks until `begin`: a run that
    cannot open its database never starts."""

    def __init__(self, breaks: Breaks) -> None:
        self._breaks = breaks
        self._on = False
        self.injected = 0

    def begin(self) -> None:
        self._on = True

    def between(self, connect: Connect) -> Connect:
        @asynccontextmanager
        async def through() -> AsyncIterator[Connection]:
            if self._on and self._breaks("database"):
                self.injected += 1
                raise psycopg.OperationalError
            async with connect() as connection:
                yield connection

        return through
