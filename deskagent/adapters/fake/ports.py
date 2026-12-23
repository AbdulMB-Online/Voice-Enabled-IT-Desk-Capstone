"""Wires the fake behind the ports. The type checker confirms that each one matches."""

from deskagent.adapters.fake.caller import FakeCaller, FakeCallQueue
from deskagent.adapters.fake.desk import FakeDesk
from deskagent.adapters.fake.handoffs import FakeHandoffs
from deskagent.adapters.fake.identity import FakeIdentity
from deskagent.adapters.fake.incidents import FakeIncidents
from deskagent.adapters.fake.personal import FakePersonalRecords
from deskagent.adapters.fake.reference import FakeCatalog, FakeDirectory, FakeKnowledge, FakePolicy
from deskagent.adapters.fake.tickets import FakeTickets
from deskagent.ports import ServicePorts


def fake_ports(desk: FakeDesk, caller: FakeCaller | None = None) -> ServicePorts:
    """Pass the caller in to script what it says."""
    tickets = FakeTickets(desk)
    incidents = FakeIncidents(desk)
    return ServicePorts(
        directory=FakeDirectory(desk),
        catalog=FakeCatalog(desk),
        knowledge=FakeKnowledge(desk),
        policy=FakePolicy(desk),
        identity=FakeIdentity(desk),
        tickets=tickets,
        ticket_writes=tickets,
        personal=FakePersonalRecords(desk),
        incidents=incidents,
        incident_writes=incidents,
        handoffs=FakeHandoffs(desk),
        caller=caller or FakeCaller(desk),
        queue=FakeCallQueue(desk),
    )
