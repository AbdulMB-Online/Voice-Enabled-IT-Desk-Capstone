"""What a contract test needs from a model adapter. VOI-7 adds harnesses for the real ones."""

from typing import Protocol

from deskagent.adapters.fake import ScriptedLLM
from deskagent.contracts import Contract, ModelRole
from deskagent.ports import LLMPort, PortError


class Judgement(Contract):
    """A reply shape made up for the tests."""

    approved: bool


class LLMHarness(Protocol):
    port: LLMPort

    def will_reply(self, role: ModelRole, prompt: str, reply: Contract) -> None: ...

    def will_fail(
        self, role: ModelRole, prompt: str, schema: type[Contract], error: PortError
    ) -> None: ...


class ScriptedHarness:
    def __init__(self) -> None:
        self.port = ScriptedLLM()

    def will_reply(self, role: ModelRole, prompt: str, reply: Contract) -> None:
        self.port.expect(role, prompt, reply)

    def will_fail(
        self, role: ModelRole, prompt: str, schema: type[Contract], error: PortError
    ) -> None:
        self.port.expect_failure(role, prompt, schema, error)
