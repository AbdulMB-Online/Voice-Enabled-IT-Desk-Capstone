"""What a contract test needs from a service under test, and the harness for the fake.

VOI-27 adds a second harness over the mock service, and the same tests must pass with it.
"""

from dataclasses import dataclass
from typing import Protocol

from deskagent.adapters.fake import FakeDesk, fake_ports
from deskagent.contracts import Agent, CallContext, CallId, ConfirmAction, EmployeeId
from deskagent.ports import ServicePorts
from support.loader import load_world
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

    def violations(self, call_id: str) -> list[str]: ...

    def clients(self, call_id: str) -> set[str]: ...

    def writes(self, call_id: str) -> list[Written]: ...


def context(call_id: str, client: Agent = Agent.TICKET) -> CallContext:
    return CallContext(call_id=CallId(call_id), client=client)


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
        self.ports = fake_ports(self.desk)

    async def start(self, call_id: str) -> CallContext:
        self.desk.start_call(CallId(call_id))
        return context(call_id)

    async def end(self, call_id: str) -> None:
        self.desk.end_call(CallId(call_id))

    async def confirm(self, call_id: str, action: ConfirmAction, target: str) -> None:
        self.desk.record_consent(CallId(call_id), action, target)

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
