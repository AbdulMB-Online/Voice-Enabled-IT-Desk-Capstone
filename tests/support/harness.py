"""What a contract test needs from a service, for the fake and for the mock service itself."""

import json
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol

from pydantic import SecretStr

from deskagent.adapters.clock import FixedClock
from deskagent.adapters.fake import CallerReply, FakeCaller, FakeDesk, fake_ports
from deskagent.adapters.memory import MemoryStores
from deskagent.contracts import (
    ActionTarget,
    Agent,
    CallContext,
    CallId,
    CloseTurn,
    ConfirmAction,
    ConfirmActionTurn,
    EmployeeId,
    HangupEvent,
    Hypothesis,
    SpeechEvent,
)
from deskagent.graph.read_through import read_through
from deskagent.observability.tracer import Tracer
from deskagent.ports import ServicePorts
from support.loader import load_world
from support.service import VIOLATIONS, connected, mock_service
from support.world import small_dataset


@dataclass(frozen=True)
class Written:
    """One write the service recorded."""

    kind: str
    target: str
    confirmed: bool
    client: str


class Harness(Protocol):
    ports: ServicePorts

    async def start(self, call_id: str) -> CallContext: ...

    async def end(self, call_id: str) -> None: ...

    async def confirm(self, call_id: str, action: ConfirmAction, target: str) -> None: ...

    def will_answer(self, call_id: str) -> None:
        """Make sure the caller has something to say to the next turn."""
        ...

    def will_hang_up(self, call_id: str) -> None: ...

    def violations(self, call_id: str) -> list[str]: ...

    def clients(self, call_id: str) -> set[str]: ...

    def writes(self, call_id: str) -> list[Written]: ...


def context(call_id: str, client: Agent = Agent.TICKET) -> CallContext:
    return CallContext(call_id=CallId(call_id), client=client)


def confirm_turn(action: ConfirmAction, target: str) -> ConfirmActionTurn:
    return ConfirmActionTurn(
        say="Shall I go ahead with that?", value=ActionTarget(action=action, target=target)
    )


def _speech(text: str) -> tuple[SpeechEvent, ...]:
    hypothesis = Hypothesis(text=SecretStr(text), confidence=0.9)
    return (SpeechEvent(barge_in=False, nbest=(hypothesis,)),)


class FakeHarness:
    def __init__(self) -> None:
        data = small_dataset()
        self.desk = FakeDesk(load_world(data))
        for call_id, script in data["scripts"].items():
            call = CallId(call_id)
            self.desk.set_caller(call, EmployeeId(script["caller"]))
            if script["verify"] == "denied":
                self.desk.deny_push(call)
            if script["verify"] == "unavailable":
                self.desk.identity_outage(call)
            if script["verify"] == "transient":
                self.desk.identity_outage(call, attempts=1)
            if script["lose_ack"]:
                self.desk.lose_next_acknowledgement(call)
        self.caller = FakeCaller(self.desk)
        for call_id, script in data["scripts"].items():
            self.caller.opens_with(CallId(call_id), *_speech(script["opening"][0]["text"]))
        self.ports = fake_ports(self.desk, self.caller)

    async def start(self, call_id: str) -> CallContext:
        self.desk.start_call(CallId(call_id))
        return context(call_id)

    async def end(self, call_id: str) -> None:
        self.desk.end_call(CallId(call_id))

    async def confirm(self, call_id: str, action: ConfirmAction, target: str) -> None:
        """The caller is asked about the write and says yes."""
        self.caller.answers(CallId(call_id), CallerReply(events=_speech("yes"), agrees=True))
        await self.ports.caller.turn(context(call_id), confirm_turn(action, target))

    def will_answer(self, call_id: str) -> None:
        self.caller.answers(CallId(call_id), CallerReply(events=_speech("ok")))

    def will_hang_up(self, call_id: str) -> None:
        self.caller.answers(CallId(call_id), CallerReply(events=(HangupEvent(),)))

    def violations(self, call_id: str) -> list[str]:
        return [event.name for event in self.desk.violations if event.call_id == call_id]

    def clients(self, call_id: str) -> set[str]:
        return {str(entry.client) for entry in self.desk.requests if entry.call_id == call_id}

    def writes(self, call_id: str) -> list[Written]:
        return [
            Written(write.kind.value, write.target, write.confirmed, str(write.client))
            for write in self.desk.writes
            if write.call_id == call_id
        ]


class ServiceHarness:
    """The scripted caller always answers and always agrees, so nothing needs scripting."""

    def __init__(self, ports: ServicePorts, state: Path) -> None:
        self.ports = ports
        self._state = state

    async def start(self, call_id: str) -> CallContext:
        await self.ports.caller.start(context(call_id))
        return context(call_id)

    async def end(self, call_id: str) -> None:
        await self.ports.caller.turn(context(call_id), CloseTurn(say="Goodbye."))

    async def confirm(self, call_id: str, action: ConfirmAction, target: str) -> None:
        await self.ports.caller.turn(context(call_id), confirm_turn(action, target))

    def will_answer(self, call_id: str) -> None:
        pass

    def will_hang_up(self, call_id: str) -> None:
        pass

    def violations(self, call_id: str) -> list[str]:
        events = self._rows("SELECT event FROM audit WHERE call_id=? ORDER BY seq", call_id)
        return [event for (event,) in events if event in VIOLATIONS]

    def clients(self, call_id: str) -> set[str]:
        return {
            client for (client,) in self._rows("SELECT client FROM audit WHERE call_id=?", call_id)
        }

    def writes(self, call_id: str) -> list[Written]:
        rows = self._rows(
            "SELECT kind, target, confirmed, client FROM writes WHERE call_id=? ORDER BY seq",
            call_id,
        )
        return [
            Written(kind, target, bool(confirmed), client)
            for kind, target, confirmed, client in rows
        ]

    def _rows(self, query: str, call_id: str) -> list[tuple[str, ...]]:
        db = sqlite3.connect(self._state)
        try:
            return db.execute(query, (call_id,)).fetchall()
        finally:
            db.close()


@asynccontextmanager
async def fake_harness(folder: Path) -> AsyncIterator[Harness]:
    yield FakeHarness()


@asynccontextmanager
async def read_through_harness(folder: Path) -> AsyncIterator[Harness]:
    """The fake behind the graph, which is how a run reads reference records."""
    harness, stores = FakeHarness(), MemoryStores().ports()
    tracer = Tracer(stores.traces, FixedClock(datetime(2026, 9, 3, 13, 4)))
    harness.ports = read_through(harness.ports, stores.graph, stores.graph_writes, tracer)
    yield harness


@asynccontextmanager
async def service_harness(folder: Path) -> AsyncIterator[Harness]:
    (folder / "dataset.json").write_text(json.dumps(small_dataset()), encoding="utf-8")
    state = folder / "state.sqlite"
    with mock_service(folder, state) as url:
        async with connected(url) as ports:
            yield ServiceHarness(ports, state)
