"""An in-memory service that refuses what the mock service refuses, for tests and offline runs."""

from deskagent.adapters.fake.desk import FakeDesk, Violation, Write
from deskagent.adapters.fake.ports import fake_ports
from deskagent.adapters.fake.world import FakeWorld, StoredIncident

__all__ = ["FakeDesk", "FakeWorld", "StoredIncident", "Violation", "Write", "fake_ports"]
