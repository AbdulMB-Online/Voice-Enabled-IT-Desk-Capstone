"""An in-memory service that refuses what the mock service refuses, for tests and offline runs."""

from deskagent.adapters.fake.caller import CallerReply, FakeCaller, FakeCallQueue, UnexpectedTurn
from deskagent.adapters.fake.desk import FakeDesk, Violation, Write
from deskagent.adapters.fake.llm import ExpectedCall, ModelCall, ScriptedLLM, UnexpectedModelCall
from deskagent.adapters.fake.ports import fake_ports
from deskagent.adapters.fake.world import FakeWorld, StoredIncident

__all__ = [
    "CallerReply",
    "ExpectedCall",
    "FakeCallQueue",
    "FakeCaller",
    "FakeDesk",
    "FakeWorld",
    "ModelCall",
    "ScriptedLLM",
    "StoredIncident",
    "UnexpectedModelCall",
    "UnexpectedTurn",
    "Violation",
    "Write",
    "fake_ports",
]
